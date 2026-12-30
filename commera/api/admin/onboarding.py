import frappe
from erpnext.accounts.doctype.account.chart_of_accounts.chart_of_accounts import get_charts_for_country
from frappe import _
from frappe.core.doctype.user.user import get_timezones
from frappe.utils.data import cint, cstr

from commera.api.admin.settings import read_branding_fields, write_branding_fields
from commera.importers.webshop import get_webshop_store_defaults
from commera.platform import telemetry
from commera.platform.db import retry_on_deadlock
from commera.platform.store_config import get_store_company
from commera.setup import onboarding
from commera.taxes.regional import india

SETTINGS_DOCTYPE = "Commera Settings"
ONBOARDING_ROLE = "System Manager"


def get_charts_of_accounts(country: str | None) -> list[str]:
	return get_charts_for_country(country or "", with_standard=True)


def get_options(country: str | None) -> dict:
	return {
		"countries": frappe.get_all("Country", pluck="name", order_by="name"),
		"currencies": frappe.get_all("Currency", pluck="name", order_by="name"),
		"time_zones": get_timezones()["timezones"],
		"charts_of_accounts": get_charts_of_accounts(country),
	}


def get_suggested_abbr(settings) -> str | None:
	"""The store company's own abbreviation once setup made it, else a free one for the store name."""
	if settings.company:
		return frappe.get_cached_value("Company", settings.company, "abbr")
	return onboarding.get_company_abbr(settings.store_name) if settings.store_name else None


def get_existing_store(settings) -> dict:
	webshop_defaults = get_webshop_store_defaults()
	company = settings.company or webshop_defaults.get("company") or onboarding.get_default_company()
	return {
		"companies": frappe.get_all(
			"Company",
			fields=[
				"name",
				"abbr",
				"chart_of_accounts",
				"default_currency",
				"default_warehouse",
				"country",
				*(["gstin"] if india.is_installed() else []),
			],
			order_by="name",
		),
		"company": company,
		"price_lists": onboarding.get_selling_price_lists(
			settings.store_name, sale_price_list=settings.sale_price_list
		),
		"price_list": settings.default_price_list
		or webshop_defaults.get("price_list")
		or frappe.db.get_single_value("Selling Settings", "selling_price_list"),
		"warehouses": onboarding.get_store_warehouses(),
		"warehouse": company and onboarding.get_default_warehouse(company, settings.ecommerce_warehouse),
	}


def is_existing_store() -> bool:
	return frappe.is_setup_complete() and (
		frappe.db.get_single_value(SETTINGS_DOCTYPE, "store_setup_status") != "done"
	)


@frappe.whitelist(methods=["GET"])
@retry_on_deadlock
def get_onboarding(time_zone: str | None = None):
	"""Everything the onboarding screens prefill, defaulted from what Frappe Cloud stored at signup."""
	frappe.only_for(ONBOARDING_ROLE)

	telemetry.capture("onboarding_started", interval="1d", on_commit=False)
	system_settings = frappe.get_single("System Settings")
	settings = frappe.get_single(SETTINGS_DOCTYPE)
	user = frappe.get_cached_doc("User", frappe.session.user)
	existing_store = get_existing_store(settings) if is_existing_store() else None
	company = existing_store and existing_store["company"]
	setup = onboarding.get_setup_status()
	country, currency, time_zone = get_store_locale(
		system_settings, time_zone if not existing_store and setup["status"] == "idle" else None
	)
	return {
		"full_name": user.full_name,
		"email": user.email,
		"needs_password": onboarding.needs_password_setup(),
		"store_name": settings.store_name,
		"store_category": settings.store_category,
		"country": country,
		"currency": currency,
		"time_zone": time_zone,
		"chart_of_accounts": (company and frappe.get_cached_value("Company", company, "chart_of_accounts"))
		or onboarding.DEFAULT_CHART_OF_ACCOUNTS,
		"fiscal_year_start_month": onboarding.get_fiscal_year_start_month(country),
		"company_abbr": (company and frappe.get_cached_value("Company", company, "abbr"))
		or get_suggested_abbr(settings),
		"gst_states": sorted(india.get_state_numbers()),
		"is_frappe_setup_complete": frappe.is_setup_complete(),
		"setup": setup,
		"brand_logo": read_branding_fields()["brand_logo"],
		"options": get_options(country),
		"existing_store": existing_store,
		"enable_telemetry": bool(system_settings.enable_telemetry)
		or (not existing_store and setup["status"] == "idle"),
	}


def capture_step_completed(step: str):
	telemetry.capture("onboarding_step_completed", {"step": step, "had_erpnext": is_existing_store()})


def get_store_locale(system_settings, browser_time_zone: str | None) -> tuple:
	country = onboarding.get_country_for_time_zone(browser_time_zone)
	if not country:
		return system_settings.country, system_settings.currency, system_settings.time_zone
	from frappe.geo.country_info import get_country_info

	currency = get_country_info(country).get("currency") or system_settings.currency
	return country, currency, onboarding.get_canonical_time_zone(browser_time_zone)


@frappe.whitelist(methods=["GET"])
def get_country_defaults(country: str):
	"""What picking a country changes on the store step, so the screen never reads Frappe's geo data itself."""
	frappe.only_for(ONBOARDING_ROLE)
	from frappe.geo.country_info import get_country_info

	info = get_country_info(country) or {}
	return {
		"currency": info.get("currency"),
		"time_zone": (info.get("timezones") or [None])[0],
		"fiscal_year_start_month": onboarding.get_fiscal_year_start_month(country),
		"charts_of_accounts": get_charts_of_accounts(country),
	}


@frappe.whitelist(methods=["POST"])
def save_profile(full_name: str, password: str | None = None):
	"""The session user's own name, and a password only when one is given."""
	frappe.only_for(ONBOARDING_ROLE)

	full_name = cstr(full_name).strip()
	if not full_name:
		frappe.throw(_("Full name is required"), frappe.MandatoryError)

	user = frappe.get_doc("User", frappe.session.user)
	first_name, _space, last_name = full_name.partition(" ")
	user.first_name, user.last_name = first_name, last_name.strip()
	if password:
		# User.validate runs the site's password policy on new_password and hashes it on save.
		user.new_password = password
	user.save(ignore_permissions=True)
	capture_step_completed("you")
	return {"full_name": user.full_name, "needs_password": onboarding.needs_password_setup()}


def validate_store_setup(store_name, country, currency, time_zone, chart_of_accounts, start_month):
	if not store_name:
		frappe.throw(_("Store name is required"), frappe.MandatoryError)
	if not frappe.db.exists("Country", country):
		frappe.throw(_("Unknown country {0}").format(country))
	if not frappe.db.exists("Currency", currency):
		frappe.throw(_("Unknown currency {0}").format(currency))
	if time_zone not in get_timezones()["timezones"]:
		frappe.throw(_("Unknown time zone {0}").format(time_zone))
	if chart_of_accounts not in get_charts_of_accounts(country):
		frappe.throw(_("Chart of accounts {0} is not available for {1}").format(chart_of_accounts, country))
	if not 1 <= start_month <= 12:
		frappe.throw(_("Fiscal year start month must be between 1 and 12"))


@frappe.whitelist(methods=["POST"])
@retry_on_deadlock
def start_store_setup(
	store_name: str,
	country: str,
	currency: str,
	time_zone: str,
	chart_of_accounts: str = onboarding.DEFAULT_CHART_OF_ACCOUNTS,
	fiscal_year_start_month: int | None = None,
	company_abbr: str | None = None,
	company: str | None = None,
	price_list: str | None = None,
	warehouse: str | None = None,
	store_category: str | None = None,
	enable_telemetry: int | str | None = None,
	gstin: str | None = None,
	gst_address: dict | str | None = None,
):
	"""Save the store basics and queue the Frappe/ERPNext setup, once. A failed setup can be retried."""
	frappe.only_for(ONBOARDING_ROLE)

	# A running job is left alone: rewriting the settings under it would make its own save stale.
	status = onboarding.get_setup_status()
	if status["status"] == "running":
		return status

	store_name = cstr(store_name).strip()
	if status["status"] == "done":
		if not store_name:
			frappe.throw(_("Store name is required"), frappe.MandatoryError)
		save_store_basics(store_name, store_category)
		onboarding.adopt_existing_company(store_name, company, price_list, warehouse)
		if gstin:
			onboarding.register_for_gst(
				get_store_company(), {"gstin": gstin, "gst_address": frappe.parse_json(gst_address)}
			)
		capture_step_completed("store")
		return status

	chart_of_accounts = chart_of_accounts or onboarding.DEFAULT_CHART_OF_ACCOUNTS
	start_month = cint(fiscal_year_start_month) or onboarding.get_fiscal_year_start_month(country)
	validate_store_setup(store_name, country, currency, time_zone, chart_of_accounts, start_month)
	company_abbr = cstr(company_abbr).strip().upper() or None
	if company_abbr and frappe.db.exists("Company", {"abbr": company_abbr}):
		frappe.throw(_("Abbreviation {0} is already used by another company").format(company_abbr))
	gst_registration = (
		india.validate_new_registration(country, gstin, frappe.parse_json(gst_address)) if gstin else None
	)

	save_store_basics(store_name, store_category)
	args = onboarding.build_setup_args(
		store_name,
		country,
		currency,
		time_zone,
		chart_of_accounts,
		start_month,
		company_abbr,
		enable_telemetry,
	)
	status = onboarding.queue_store_setup(args, gst_registration)
	capture_step_completed("store")
	return status


def save_store_basics(store_name: str, store_category: str | None):
	# set_single_value: the settings cannot save() until setup has made the company it requires.
	frappe.db.set_single_value(
		SETTINGS_DOCTYPE, {"store_name": store_name, "store_category": cstr(store_category).strip()}
	)


@frappe.whitelist(methods=["GET"])
@retry_on_deadlock
def get_setup_status():
	frappe.only_for(ONBOARDING_ROLE)
	status = onboarding.get_setup_status()
	if status["status"] == "running":
		status["stage"] = onboarding.get_setup_stage()
	return status


@frappe.whitelist(methods=["POST"])
def save_brand(brand_logo: str | None = None):
	frappe.only_for(ONBOARDING_ROLE)

	branding = write_branding_fields({"brand_logo": brand_logo} if brand_logo is not None else {})
	return {"brand_logo": branding["brand_logo"]}


@frappe.whitelist(methods=["POST"])
def complete_onboarding():
	frappe.only_for(ONBOARDING_ROLE)

	frappe.db.set_single_value(SETTINGS_DOCTYPE, "onboarding_completed", 1)
	onboarding.set_owner_default_app(frappe.session.user)
	capture_step_completed("done")
	return {"onboarding_completed": True}
