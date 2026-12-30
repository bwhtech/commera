import traceback

import frappe
from frappe.model.sync import sync_for
from frappe.utils.nestedset import get_root_of
from frappe.website.utils import delete_page_cache

from commera.automation.reference_flows import ensure_abandoned_checkout_flow
from commera.catalog.collection_products import add_store_collections_parent
from commera.catalog.store_options import add_install_store_options
from commera.checkout.cod import COD_PAYMENT_MODE
from commera.commera.doctype.commera_menu.legacy_menus import (
	add_default_menus,
	seed_footer_when_empty,
)
from commera.commera.doctype.commera_settings.navbar.navbar_manager import (
	seed_menu_when_empty,
)
from commera.commera_payment_gateways.connectors import get_available_payment_modes, validate_connectors
from commera.emails.notifications import seed_customer_emails
from commera.gift_cards.accounting import ensure_gift_card_accounting_if_enabled
from commera.importers.webshop import release_payment_gateways_module
from commera.localization import StorefrontLanguages
from commera.orders.naming import add_naming_series
from commera.orders.print_views import set_default_invoice_print_format
from commera.platform.compat import get_company_account
from commera.platform.roles import add_commera_roles
from commera.plugins.registry import get_registry
from commera.plugins.user import add_plugin_user
from commera.plugins.validation import validate_plugins
from commera.search.build import ensure_index_built
from commera.search.record_builder import DEFAULT_CONTENT_FIELDS
from commera.search.result_card import DEFAULT_RESULT_FIELDS, RESULT_CARD_CATALOG
from commera.setup.customizations import create_customizations
from commera.setup.indexes import ensure_performance_indexes
from commera.setup.mobile import ensure_oauth_client
from commera.shipping.providers import get_offline_profile, validate_providers
from commera.shop_themes.doctype.shop_theme_settings.shop_theme_settings import seed_default_routes
from commera.storefront.plugins import sync_storefront_apps

# Sentinel marking the robots.txt value as ours; absent from a non-blank value, an admin owns it.
ROBOTS_MARKER = "# managed by commera"

# Crawlers that collect text to train AI models.
AI_TRAINING_CRAWLERS = (
	"GPTBot",
	"ClaudeBot",
	"Google-Extended",
	"Applebot-Extended",
	"CCBot",
	"meta-externalagent",
	"Bytespider",
)
# Crawlers and fetchers that AI assistants use to answer a question and cite the page.
AI_SEARCH_CRAWLERS = (
	"OAI-SearchBot",
	"ChatGPT-User",
	"Claude-SearchBot",
	"Claude-User",
	"PerplexityBot",
	"Perplexity-User",
)
AI_CRAWLER_RULES = {
	"Allow all": (),
	"Block AI training": AI_TRAINING_CRAWLERS,
	"Block all AI crawlers": AI_TRAINING_CRAWLERS + AI_SEARCH_CRAWLERS,
}

DEFAULT_THEME = "Commera Standard"


def after_install():
	# install_app syncs before commera is in installed_apps, so our importable_doctypes hook is skipped.
	sync_for("commera")
	release_payment_gateways_module()
	create_customizations()
	ensure_performance_indexes()
	create_payment_modes()
	ensure_gift_card_accounting_if_enabled()
	add_commera_roles()
	add_naming_series()
	seed_customer_emails()
	ensure_abandoned_checkout_flow()
	set_default_invoice_print_format()
	populate_search_settings()
	ensure_storefront_search_index()
	seed_default_storefront_language()
	setup_robots_txt()
	ensure_oauth_client()
	seed_default_routes()
	set_live_theme(DEFAULT_THEME)
	seed_menu_when_empty()
	add_default_menus()
	seed_footer_when_empty()
	add_install_store_options()
	# A fresh site has no Item Group root until ERPNext's setup wizard creates it.
	if get_root_of("Item Group"):
		add_store_collections_parent()
	add_plugin_user()
	set_default_app()
	enable_commera_flow_skill()
	get_offline_profile()


def set_default_app():
	"""On a fresh site only, land the owner on /commera. On a site in use, a site-wide default would
	send every ERPNext user to a dashboard they cannot open; onboarding sets the owner's own instead."""
	if frappe.is_setup_complete() or frappe.db.get_single_value("System Settings", "default_app"):
		return
	frappe.db.set_single_value("System Settings", "default_app", "commera")


def set_live_theme(theme: str):
	settings = frappe.get_doc("Shop Theme Settings")
	settings.active_theme = theme
	settings.dynamic_pages_enabled = 1
	settings.save(ignore_permissions=True)


def after_migrate():
	create_customizations()
	ensure_performance_indexes()
	sync_storefront_apps()
	create_payment_modes()
	ensure_gift_card_accounting_if_enabled()
	add_commera_roles()
	seed_customer_emails()
	ensure_abandoned_checkout_flow()
	add_plugin_user()
	populate_search_settings()
	ensure_storefront_search_index()
	setup_robots_txt()
	ensure_oauth_client()
	seed_default_routes()
	validate_plugins()
	print_plugin_problems()
	validate_providers()
	validate_connectors()


def print_plugin_problems():
	for problem in get_registry()["problems"]:
		print(f"{problem['app']} plugin skipped: {problem['message']}")


def populate_search_settings():
	"""Seed the search content/result field tables when they have never been configured (idempotent)."""
	if not frappe.db.exists("DocType", "Commera Settings"):
		return

	settings = frappe.get_single("Commera Settings")
	if settings.search_content_fields and settings.search_result_fields:
		return

	if not settings.search_content_fields:
		for search_doctype, field in DEFAULT_CONTENT_FIELDS:
			settings.append("search_content_fields", {"search_doctype": search_doctype, "field": field})

	if not settings.search_result_fields:
		for field in RESULT_CARD_CATALOG:
			settings.append(
				"search_result_fields",
				{"field": field, "show": 1 if field in DEFAULT_RESULT_FIELDS else 0},
			)

	# Fresh site: company/price lists are unset, so ignore_mandatory stops save() raising MandatoryError.
	settings.flags.ignore_mandatory = True
	settings.save(ignore_permissions=True)


def ensure_storefront_search_index():
	"""Backstop the storefront search index on install/migrate; never fail migrate over it."""
	try:
		ensure_index_built()
	except Exception:
		frappe.log_error(traceback.format_exc(), "Storefront Search Index - ensure_index_built")


def create_payment_modes():
	"""Every gateway needs a Mode of Payment of the same name for its Payment Entries to post."""
	payment_modes = dict.fromkeys(get_available_payment_modes(), "Bank")
	payment_modes[COD_PAYMENT_MODE] = "Cash"
	account = get_payment_mode_account()
	for mode_of_payment, payment_type in payment_modes.items():
		add_payment_mode(mode_of_payment, payment_type, account=account)


def get_payment_mode_account() -> tuple[str | None, str | None]:
	company = get_shop_company()
	default_cash_account = company and get_company_account(company, "default_cash_account")
	return company, default_cash_account or None


def add_payment_mode(
	mode_of_payment: str,
	payment_type: str,
	*,
	account: tuple[str | None, str | None] | None = None,
):
	# ERPNext refuses a Payment Entry for a Mode of Payment with no account for the company.
	company, default_cash_account = get_payment_mode_account() if account is None else account

	if not frappe.db.exists("Mode of Payment", mode_of_payment):
		accounts = (
			[{"company": company, "default_account": default_cash_account}]
			if company and default_cash_account
			else []
		)
		savepoint = "commera_add_payment_mode"
		frappe.db.savepoint(savepoint)
		try:
			# Setup and gateway-enable paths run for System Managers who may lack Accounting create rights.
			frappe.get_doc(
				{
					"doctype": "Mode of Payment",
					"mode_of_payment": mode_of_payment,
					"enabled": True,
					"type": payment_type,
					"accounts": accounts,
				}
			).insert(ignore_permissions=True)
			return
		except frappe.DuplicateEntryError:
			frappe.db.rollback(save_point=savepoint)
			frappe.clear_last_message()

	if not company or not default_cash_account:
		return

	if frappe.db.exists(
		"Mode of Payment Account",
		{"parent": mode_of_payment, "parenttype": "Mode of Payment", "company": company},
	):
		return

	payment_mode = frappe.get_doc("Mode of Payment", mode_of_payment, for_update=True)
	if any(row.company == company for row in payment_mode.accounts):
		return
	payment_mode.append("accounts", {"company": company, "default_account": default_cash_account})
	payment_mode.save(ignore_permissions=True)


def get_shop_company() -> str | None:
	return frappe.db.get_single_value("Commera Settings", "company") or frappe.get_cached_value(
		"Global Defaults", "Global Defaults", "default_company"
	)


def setup_robots_txt(languages=None):
	"""`languages` is a StorefrontLanguages; Commera Settings passes its own before the cache clears."""
	# Core's frappe/www/robots.py serves this value, so we only write it.
	if not is_robots_txt_managed():
		return

	site_url = frappe.utils.get_url().rstrip("/")
	robots_txt = (
		f"{ROBOTS_MARKER}\n"
		"User-agent: *\n"
		"Allow: /\n"
		"Disallow: /app\n"
		"Disallow: /api\n"
		"Disallow: /private\n"
		# Faceted/sorted/paged listings are duplicate surfaces: they burn crawl budget and dilute signals.
		"Disallow: /*?search=\n"
		"Disallow: /*?sort=\n"
		"Disallow: /*?page=\n"
		"Disallow: /*?filter=\n"
		"Disallow: /gift-cards/\n"
		"Disallow: /*/gift-cards/\n"
		f"{get_private_path_rules(languages)}\n"
		f"{get_ai_crawler_rules()}"
		f"Sitemap: {site_url}/sitemap.xml\n"
		f"# llms.txt: {site_url}/llms.txt\n"
	)
	frappe.db.set_single_value("Website Settings", "robots_txt", robots_txt)
	clear_robots_page_cache()


def is_robots_txt_managed() -> bool:
	"""Commera writes robots.txt unless an admin wrote their own in Website Settings."""
	current = frappe.db.get_single_value("Website Settings", "robots_txt") or ""
	return not current.strip() or ROBOTS_MARKER in current


def clear_robots_page_cache():
	"""Frappe keeps the rendered page for 30 minutes; a reader before the commit can store the old one."""
	delete_page_cache("robots.txt")
	frappe.db.after_commit.add(lambda: delete_page_cache("robots.txt"))


def get_private_path_rules(languages=None) -> str:
	"""Cart and account rules under every locale root that alternates() lists, the root included."""
	from commera.localization.markets import StorefrontMarkets, get_market_rows
	from commera.localization.urls import get_locale_roots

	languages = languages or StorefrontLanguages.load()
	roots = get_locale_roots(StorefrontMarkets(languages, get_market_rows()))
	# Disallow is a prefix match: the explicit checkout line is redundant but kept deliberately.
	return "".join(
		f"Disallow: {root.prefix}/cart\nDisallow: {root.prefix}/cart/checkout\nDisallow: {root.prefix}/account\n"
		for root in roots
	)


def get_ai_crawler_rules() -> str:
	"""One group that blocks the AI crawlers the store opted out of. The rest follow the `*` group."""
	policy = frappe.db.get_single_value("Commera Settings", "ai_crawlers") or "Allow all"
	blocked = AI_CRAWLER_RULES.get(policy, ())
	if not blocked:
		return ""
	return "".join(f"User-agent: {crawler}\n" for crawler in blocked) + "Disallow: /\n\n"


def seed_default_storefront_language():
	from commera.localization.languages import FALLBACK_LANGUAGE, seed_storefront_languages

	default = frappe.get_system_settings("language") or FALLBACK_LANGUAGE
	seed_storefront_languages(default, (default,))


COMMERA_FLOW_SKILLS = (
	"commera/commera",
	"commera/commera-themes",
	"commera/custom-plugins",
	"commera/customers-and-reports",
	"commera/discounts",
	"commera/gift-cards",
	"commera/marketing",
	"commera/markets-languages",
	"commera/orders",
	"commera/products",
	"commera/store-setup",
	"commera/storefront-content",
	"commera/wholesale",
)


def enable_commera_flow_skill(*names: str):
	"""Mark shipped Flow Skills, or all of them, as user-invocable so they appear in Flow's skill picker."""
	if not frappe.db.exists("DocType", "Flow Skill"):
		return
	try:
		from frappe.flow.doctype.flow_skill.flow_skill import sync_skills
	except ImportError:
		return

	names = names or COMMERA_FLOW_SKILLS
	filters = {"name": ("in", names)}
	if frappe.db.count("Flow Skill", filters) < len(names):
		sync_skills()
	frappe.db.set_value("Flow Skill", {**filters, "user_invocable": 0}, "user_invocable", 1)
