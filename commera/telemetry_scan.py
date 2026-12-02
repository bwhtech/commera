import frappe
from frappe.query_builder import Case, DocType
from frappe.query_builder.functions import Count, IfNull, Max, Min, Sum
from frappe.utils import add_to_date, date_diff, getdate, now_datetime, today
from frappe.utils.telemetry.pulse.client import is_enabled
from pypika.terms import ExistsCriterion

from commera import telemetry
from commera.api.admin.integrations import is_available, is_profile_enabled
from commera.api.admin.markets import MARKET_DOCTYPE
from commera.api.admin.orders import is_webshop_order
from commera.api.admin.payments import get_payment_registry
from commera.api.admin.sample_products import SAMPLE_FLAG
from commera.api.admin.shipping import get_shipping_registry
from commera.plugin_events import get_plugin_apps
from commera.plugins.registry import get_core_plugin_apps, get_registry
from commera.shop_themes.doctype.shop_theme.shop_theme import resolve_active_theme
from commera.storefront_access import SETTINGS_DOCTYPE

EMPTY_BUCKET = telemetry.count_bucket(0)


def send_site_profile():
	if not is_enabled():
		return

	telemetry.capture("site_profile", get_site_profile(), on_commit=False)


def get_site_profile() -> dict:
	return {
		**get_or_default(
			get_order_profile,
			{
				"orders_last_1d": EMPTY_BUCKET,
				"orders_last_30d": EMPTY_BUCKET,
				"first_order_days_ago": None,
				"last_order_days_ago": None,
			},
		),
		**get_or_default(
			get_catalog_profile,
			{"products": EMPTY_BUCKET, "products_published": EMPTY_BUCKET, "first_product_days_ago": None},
		),
		**get_or_default(get_plugin_profile, {"core_plugins": [], "other_plugins": 0}),
		**get_or_default(get_theme_profile, {"active_theme": None, "custom_themes": EMPTY_BUCKET}),
		**get_or_default(
			get_provider_profile, {"payment_providers_enabled": [], "shipping_providers_enabled": []}
		),
		**get_or_default(
			get_store_profile,
			{"days_since_setup": None, "storefront_published": False, "markets": 0, "languages": 0},
		),
	}


def get_or_default(get_profile, default: dict) -> dict:
	try:
		return get_profile()
	except Exception:
		return default


def count_where(condition):
	return Sum(Case().when(condition, 1).else_(0))


def days_since(timestamp) -> int | None:
	return date_diff(today(), getdate(timestamp)) if timestamp else None


def get_order_profile() -> dict:
	sales_order = DocType("Sales Order")
	last_day, last_month, first_order, last_order = (
		frappe.qb.from_(sales_order)
		.select(
			count_where(sales_order.creation >= add_to_date(now_datetime(), days=-1)),
			count_where(sales_order.creation >= add_to_date(now_datetime(), days=-30)),
			Min(sales_order.creation),
			Max(sales_order.creation),
		)
		.where(is_webshop_order(sales_order))
		.run()[0]
	)
	return {
		"orders_last_1d": telemetry.count_bucket(int(last_day or 0)),
		"orders_last_30d": telemetry.count_bucket(int(last_month or 0)),
		"first_order_days_ago": days_since(first_order),
		"last_order_days_ago": days_since(last_order),
	}


def get_catalog_profile() -> dict:
	item = DocType("Item")
	configurator = DocType("Style Attribute Configurator")
	variant = DocType("Style Attribute Variant")
	is_published = ExistsCriterion(
		frappe.qb.from_(variant)
		.join(configurator)
		.on(configurator.name == variant.configurator)
		.select(1)
		.where((configurator.item_template == item.name) & (variant.is_published == 1))
	)
	query = (
		frappe.qb.from_(item)
		.select(Count(item.name), count_where(is_published), Min(item.creation))
		.where(
			ExistsCriterion(
				frappe.qb.from_(configurator).select(1).where(configurator.item_template == item.name)
			)
		)
	)
	if frappe.db.has_column("Item", SAMPLE_FLAG):
		query = query.where(IfNull(item[SAMPLE_FLAG], 0) == 0)

	products, published, first_product = query.run()[0]
	return {
		"products": telemetry.count_bucket(int(products or 0)),
		"products_published": telemetry.count_bucket(int(published or 0)),
		"first_product_days_ago": days_since(first_product),
	}


def get_plugin_profile() -> dict:
	core_apps = set(get_core_plugin_apps())
	apps = dict.fromkeys([*get_plugin_apps(), *get_registry()["apps"]])
	return {
		"core_plugins": sorted(app for app in apps if app in core_apps),
		"other_plugins": sum(1 for app in apps if app not in core_apps),
	}


def get_theme_profile() -> dict:
	active_theme = resolve_active_theme()
	return {
		"active_theme": telemetry.get_theme(active_theme) if active_theme else None,
		"custom_themes": telemetry.count_bucket(frappe.db.count("Shop Theme", {"is_standard": 0})),
	}


def get_provider_profile() -> dict:
	return {
		"payment_providers_enabled": get_enabled_providers(get_payment_registry()),
		"shipping_providers_enabled": get_enabled_providers(get_shipping_registry()),
	}


def get_enabled_providers(registry: list[dict]) -> list[str]:
	return sorted(
		{
			telemetry.get_provider(integration["settings_doctype"])
			for integration in registry
			if is_available(integration) and is_profile_enabled(integration)
		}
	)


def get_store_profile() -> dict:
	settings = frappe.get_cached_doc(SETTINGS_DOCTYPE)
	return {
		"days_since_setup": days_since(frappe.db.get_value("Company", settings.company, "creation"))
		if settings.company
		else None,
		"storefront_published": bool(settings.storefront_published),
		"markets": 1 + frappe.db.count(MARKET_DOCTYPE),
		"languages": len(settings.storefront_languages),
	}
