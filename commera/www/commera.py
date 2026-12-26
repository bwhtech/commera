# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils import get_assets_json

import commera
from commera import telemetry
from commera.api.admin.ai_agents import is_mcp_settings_available
from commera.api.admin.language import get_dashboard_language
from commera.api.admin.orders import get_reporting_currency_symbol
from commera.api.permission import has_app_permission
from commera.b2b.settings import is_b2b_enabled, is_b2b_quotes_enabled
from commera.data.product_taxonomy import get_category_slice_urls, get_taxonomy
from commera.hosting import can_publish_storefront, get_dashboard_boot, is_isolated
from commera.localization import StorefrontLanguages
from commera.localization.boot_translations import get_translation_version
from commera.localization.formatter import Formatter
from commera.localization.languages import Language, is_rtl_language
from commera.onboarding import is_onboarding_pending
from commera.plugins.custom import can_build_custom_plugins, get_visible_custom_plugins
from commera.plugins.registry import get_visible_plugins
from commera.roles import is_commera_admin
from commera.storefront_access import is_storefront_published
from commera.swatches import COLOUR_ATTRIBUTE, DEFAULT_SWATCHES
from commera.utils import get_selling_currencies, get_store_currency

no_cache = 1


def get_context(context):
	host_boot = get_host_boot()
	if frappe.session.user == "Guest":
		frappe.local.flags.redirect_location = host_boot.get("login_url") or "/login?redirect-to=/commera"
		raise frappe.Redirect

	context.host_boot = host_boot
	context.boot = get_boot(host_boot=host_boot)
	context.no_cache = 1
	telemetry.capture("active_site", interval="1d", on_commit=False)


def get_host_boot() -> dict:
	host_boot = get_dashboard_boot()
	if host_boot:
		host_boot.setdefault("site_name", frappe.local.site)
		host_boot.setdefault("user", frappe.session.user)
	return host_boot


@frappe.whitelist(methods=["GET"])
def get_context_for_dev():
	if not frappe.conf.developer_mode:
		frappe.throw(_("This method is only meant for developer mode"))
	return get_boot()


def get_boot(host_boot: dict | None = None):
	if not has_app_permission():
		frappe.throw(_("You do not have access to the store dashboard."), frappe.PermissionError)

	host_boot = get_host_boot() if host_boot is None else host_boot

	currency = get_store_currency()
	store_category = frappe.get_cached_doc("Commera Settings").store_category or ""
	# A website request takes its language from the browser; the dashboard follows the admin instead.
	frappe.local.lang = get_dashboard_language()

	# get_csrf_token issues the token into the session, so it must be committed to outlive this request.
	boot = frappe._dict(
		{
			"csrf_token": frappe.sessions.get_csrf_token(),
			"socketio_port": frappe.conf.socketio_port,
			"site_name": frappe.local.site,
			# The SPA has no /api/method/frappe.boot call of its own, so the site's date and time
			# formats ride along on the shell instead of costing every screen an extra round trip.
			"date_format": frappe.db.get_default("date_format") or "yyyy-mm-dd",
			"time_format": frappe.db.get_default("time_format") or "HH:mm:ss",
			# The language decides which way the whole shell reads, so the direction is
			# resolved by the framework here rather than guessed from a hardcoded default client-side.
			"lang": frappe.local.lang,
			"is_rtl": is_rtl_language(frappe.local.lang),
			# The shell fetches every app's strings from Frappe's browser-cached endpoint, keyed by this.
			"translations_version": get_translation_version(),
			# The reporting currency is a site setting, not a per-request one, so it rides the shell
			# instead of every money surface having to carry the symbol down from its own endpoint.
			"currency": currency,
			"currency_symbol": get_reporting_currency_symbol(currency),
			# The dashboard formats money with the storefront's formatter, never the browser's locale.
			**Formatter(Language.from_code(frappe.local.lang)).as_config(),
			"currency_symbols": get_text_currency_symbols(),
			"plugins": get_dashboard_plugins(frappe.session.user),
			"is_admin": is_commera_admin(),
			"is_system_manager": "System Manager" in frappe.get_roles(),
			"can_use_flow": can_use_flow(),
			"can_build_custom_plugins": can_build_custom_plugins(),
			"insights_installed": has_insights_dashboards(),
			"onboarding_pending": is_onboarding_pending(),
			"cloud_settings": get_cloud_settings(),
			"mcp_settings_available": is_mcp_settings_available(),
			"storefront_published": is_storefront_published(),
			"b2b_enabled": is_b2b_enabled(),
			"b2b_quotes_enabled": is_b2b_quotes_enabled(),
			"system_time_zone": frappe.utils.get_system_timezone(),
			"user": frappe.session.user,
			"user_full_name": frappe.utils.get_fullname(frappe.session.user),
			"app_version": commera.__version__,
			"store_category": store_category,
			"category_slices": get_category_slice_urls(store_category),
			"american_words": get_taxonomy().american_words,
			"default_swatches": {"attribute": COLOUR_ATTRIBUTE, "colors": DEFAULT_SWATCHES},
			# The sidebar header draws it on first paint; fetched after mount, it pushed the title up 8px.
			"store_name": frappe.get_cached_doc("Commera Settings").store_name or "",
			# Home draws its publish button before its own read lands, so who may publish rides along.
			"can_publish": can_publish_storefront(),
			"is_isolated": is_isolated(),
			"host": host_boot,
			# The theme editors preview every configured language, unpublished ones included.
			"storefront_languages": [
				language.as_dict() for language in StorefrontLanguages.load().configured
			],
		}
	)
	frappe.db.commit()  # nosemgrep
	return boot


def get_dashboard_plugins(user: str) -> dict:
	"""App plugins and custom plugins as one list, so the sidebar and search treat both alike."""
	app_plugins, custom_plugins = get_visible_plugins(user), get_visible_custom_plugins(user)
	return {
		"apps": app_plugins["apps"] | custom_plugins["apps"],
		"entries": app_plugins["entries"] + custom_plugins["entries"],
	}


def get_text_currency_symbols() -> dict[str, str]:
	"""Plain-text symbols: the dashboard draws no storefront icon fonts."""
	symbols = {currency: get_reporting_currency_symbol(currency) for currency in get_selling_currencies()}
	return {currency: symbol for currency, symbol in symbols.items() if symbol}


def can_use_flow() -> bool:
	return bool(frappe.db.exists("DocType", "Flow Session")) and frappe.has_permission("Flow Session", "read")


def has_insights_dashboards() -> bool:
	"""Insights before 3.50 has no embeddable dashboard, so look for the island a newer one builds."""
	return "insights" in frappe.get_installed_apps() and "insights.dashboard.island.js" in get_assets_json()


def get_cloud_settings() -> dict:
	try:
		from frappe.integrations.frappe_providers.cloud_settings import get_boot_context
	except ImportError:  # Cloud Settings shipped with frappe v16
		return {"enabled": False}
	return get_boot_context()
