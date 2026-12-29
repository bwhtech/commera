"""Public demo sandbox APIs for the floating control bar and /demo launchpad."""

from __future__ import annotations

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit
from frappe.utils import cint, cstr

from commera.b2b.settings import get_wholesale_customer, is_b2b_enabled
from commera.builder_themes.pages import HOME, get_editor_url, get_theme_pages
from commera.core import system_user_session
from commera.demo import (
	DEMO_BUYER_GSTIN_MH,
	DEMO_COMPANY_GSTIN,
	DEMO_COUPONS,
	DEMO_MERCHANT_USER,
	DEMO_SHOPPER_USER,
	DEMO_THEME_COOKIE,
	DEMO_THEMES_META,
	DEMO_WHOLESALE_PRICE_LIST,
	DEMO_WHOLESALE_USER,
	get_reset_schedule,
	is_demo_mode,
)
from commera.demo.guards import get_requested_demo_theme
from commera.shop_themes.doctype.shop_theme.shop_theme import resolve_active_theme
from commera.taxes import service as tax_service
from commera.taxes.regional import india
from commera.utils import get_store_company

VALID_PERSONAS = frozenset({"merchant", "wholesale", "shopper", "guest"})
VALID_TAX_MODES = frozenset({"gst_exclusive", "gst_inclusive", "off"})


def _require_demo_mode():
	if not is_demo_mode():
		raise frappe.PermissionError


def _safe_redirect(path: str | None, fallback: str) -> str:
	candidate = cstr(path).strip()
	if candidate.startswith("/") and not candidate.startswith("//") and "\\" not in candidate:
		return candidate
	return fallback


def _get_current_persona() -> tuple[str, str]:
	user = frappe.session.user
	if user == DEMO_MERCHANT_USER or user == "Administrator":
		return "merchant", "Merchant Admin"
	if user == DEMO_WHOLESALE_USER:
		return "wholesale", "Wholesale Buyer"
	if user == DEMO_SHOPPER_USER:
		return "shopper", "Retail Shopper"
	if user == "Guest":
		return "guest", "Guest Shopper"
	return "shopper", frappe.utils.get_fullname(user) or user


def _get_tax_mode() -> tuple[str, str]:
	company = get_store_company()
	status = tax_service.get_tax_status(company)
	if status == "off":
		return "off", "Taxes Off"
	if status == "regional":
		if tax_service.are_prices_tax_inclusive(company):
			return "gst_inclusive", "India GST · Inclusive"
		return "gst_exclusive", "India GST · Exclusive"
	return "gst_exclusive", "Store Tax · Enabled"


def _builder_url(theme: str) -> str | None:
	home = get_theme_pages(theme).get(HOME)
	return get_editor_url(home) if home else None


def _get_available_themes(active_theme: str) -> list[dict]:
	existing = set(frappe.get_all("Shop Theme", pluck="name"))
	items = []
	for meta in DEMO_THEMES_META:
		if meta["name"] not in existing:
			continue
		builder_url = _builder_url(meta["name"]) if meta["is_builder"] else None
		items.append(
			{
				**meta,
				"is_active": meta["name"] == active_theme,
				"builder_url": builder_url,
			}
		)
	return items


def _ensure_company_gst_address(company: str) -> str | None:
	address = india.get_company_gst_address(company)
	if address:
		if address.get("gstin") != DEMO_COMPANY_GSTIN:
			frappe.db.set_value(
				"Address",
				address["name"],
				{"gstin": DEMO_COMPANY_GSTIN, "gst_category": "Registered Regular"},
			)
		return address["name"]
	candidates = frappe.get_all(
		"Dynamic Link",
		filters={"link_doctype": "Company", "link_name": company, "parenttype": "Address"},
		pluck="parent",
		limit=1,
	)
	if not candidates:
		return None
	frappe.db.set_value(
		"Address",
		candidates[0],
		{"gstin": DEMO_COMPANY_GSTIN, "gst_category": "Registered Regular"},
	)
	return candidates[0]


def _refresh_visitor_cart():
	"""Recompute any open draft cart quotation so tax/wholesale changes appear immediately."""
	try:
		from commera.cart_prices import get_document_market
		from commera.cart_taxes import apply_market_taxes, clear_address_taxes
		from commera.checkout.addresses import set_gst_details
		from commera.checkout_state import save_cart_quotation
		from commera.sdk.cart import get_open_cart_quotation

		quotation = get_open_cart_quotation()
		if quotation and quotation.docstatus == 0:
			clear_address_taxes(quotation)
			if tax_service.get_tax_status(quotation.company) == "off":
				quotation.company_gstin = None
				quotation.tax_category = None
			elif quotation.customer_address or quotation.custom_is_store_pickup:
				set_gst_details(
					quotation,
					pickup_warehouse=quotation.custom_store if quotation.custom_is_store_pickup else None,
				)
			apply_market_taxes(quotation, get_document_market(quotation), switched=False)
			with system_user_session():
				quotation.flags.ignore_permissions = True
				quotation.calculate_taxes_and_totals()
			save_cart_quotation(quotation)
	except Exception:
		frappe.clear_last_message()


def _is_approved_wholesale_buyer() -> bool:
	customer = get_wholesale_customer()
	return bool(customer and customer.get("commera_b2b_status") == "Approved")


@frappe.whitelist(allow_guest=True, methods=["GET"])
@rate_limit(limit=120, seconds=60)
def get_demo_state() -> dict:
	_require_demo_mode()
	persona, persona_label = _get_current_persona()
	site_live_theme = resolve_active_theme() or "Commera Standard"
	active_theme = get_requested_demo_theme() or site_live_theme
	themes = _get_available_themes(active_theme)
	tax_mode, tax_label = _get_tax_mode()
	wholesale_enabled = is_b2b_enabled()
	is_wholesale_buyer = _is_approved_wholesale_buyer()
	default_builder_url = next((t["builder_url"] for t in themes if t["is_active"] and t["builder_url"]), None)
	if not default_builder_url:
		default_builder_url = next((t["builder_url"] for t in themes if t["builder_url"]), "/builder")
	return {
		"enabled": True,
		"csrf_token": (getattr(frappe.local, "session", None) and frappe.session.data.get("csrf_token")) or "",
		"user": frappe.session.user,
		"persona": persona,
		"persona_label": persona_label,
		"active_theme": active_theme,
		"site_live_theme": site_live_theme,
		"themes": themes,
		"tax_mode": tax_mode,
		"tax_label": tax_label,
		"company_gstin": DEMO_COMPANY_GSTIN,
		"sample_buyer_gstin": DEMO_BUYER_GSTIN_MH,
		"wholesale_enabled": wholesale_enabled,
		"is_wholesale_buyer": is_wholesale_buyer,
		"dashboard_url": "/commera",
		"builder_url": default_builder_url,
		"demo_page_url": "/demo",
		"storefront_url": "/",
		"quotes_url": "/account/quotes",
		"b2b_apply_url": "/b2b/apply",
		"reset_schedule": get_reset_schedule(),
		"coupons": list(DEMO_COUPONS),
	}


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=60, seconds=60)
def switch_persona(persona: str, redirect_to: str | None = None) -> dict:
	_require_demo_mode()
	persona = cstr(persona).strip().lower()
	if persona not in VALID_PERSONAS:
		frappe.throw(_("Unknown demo persona."), frappe.ValidationError)

	if persona == "guest":
		if frappe.session.user != "Guest":
			frappe.local.login_manager.logout()
		target = _safe_redirect(redirect_to, "/")
	else:
		user_map = {
			"merchant": (DEMO_MERCHANT_USER, "/commera"),
			"wholesale": (DEMO_WHOLESALE_USER, "/products"),
			"shopper": (DEMO_SHOPPER_USER, "/"),
		}
		target_user, default_dest = user_map[persona]
		if not frappe.db.exists("User", target_user):
			frappe.throw(_("Demo user {0} is not provisioned yet.").format(target_user))
		if persona == "wholesale" and not is_b2b_enabled():
			with system_user_session():
				frappe.flags.demo_seed_bypass = True
				try:
					settings = frappe.get_doc("Commera Settings")
					settings.b2b_enabled = 1
					settings.b2b_allow_quotes = 1
					settings.b2b_default_price_list = DEMO_WHOLESALE_PRICE_LIST
					settings.save(ignore_permissions=True)
				finally:
					frappe.flags.demo_seed_bypass = False
		frappe.local.login_manager.login_as(target_user)
		target = _safe_redirect(redirect_to, default_dest)

	return {"persona": persona, "user": frappe.session.user, "redirect_to": target}


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=60, seconds=60)
def set_demo_theme(theme: str, persist_site: int | bool = 0) -> dict:
	_require_demo_mode()
	theme = cstr(theme).strip()
	if not theme or theme == "Shop Base Theme" or not frappe.db.exists("Shop Theme", theme):
		frappe.throw(_("Choose a valid storefront theme."), frappe.ValidationError)

	frappe.local.cookie_manager.set_cookie(
		DEMO_THEME_COOKIE,
		theme,
		max_age=86400,
		samesite="Lax",
		httponly=False,
	)
	if cint(persist_site) and frappe.session.user in (DEMO_MERCHANT_USER, "Administrator"):
		frappe.has_permission("Shop Theme Settings", ptype="write", throw=True)
		settings = frappe.get_doc("Shop Theme Settings")
		settings.active_theme = theme
		settings.save()

	return {
		"active_theme": theme,
		"builder_url": _builder_url(theme),
	}


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=30, seconds=60)
def set_tax_mode(mode: str) -> dict:
	_require_demo_mode()
	mode = cstr(mode).strip().lower()
	if mode not in VALID_TAX_MODES:
		frappe.throw(_("Choose a valid tax mode: gst_exclusive, gst_inclusive, or off."), frappe.ValidationError)

	company = get_store_company()
	if not company:
		frappe.throw(_("Demo company is not configured."))

	with system_user_session():
		frappe.flags.demo_seed_bypass = True
		try:
			company_doc = frappe.get_doc("Company", company)
			settings = frappe.get_doc("Commera Settings")
			if mode == "off":
				company_doc.gst_category = "Unregistered"
				company_doc.gstin = None
				company_doc.save(ignore_permissions=True)
				settings.taxes_enabled = 0
				settings.default_tax_template = None
				settings.prices_include_tax = ""
				settings.print_format = "Commera Invoice"
				settings.save(ignore_permissions=True)
			else:
				_ensure_company_gst_address(company)
				company_doc.gst_category = "Registered Regular"
				company_doc.gstin = DEMO_COMPANY_GSTIN
				company_doc.save(ignore_permissions=True)
				settings.taxes_enabled = 1
				settings.default_tax_template = None
				settings.prices_include_tax = "Yes" if mode == "gst_inclusive" else "No"
				if frappe.db.exists("Print Format", {"name": "GST Tax Invoice", "doc_type": "Sales Invoice"}):
					settings.print_format = "GST Tax Invoice"
				settings.save(ignore_permissions=True)
			tax_service.bump_tax_caches()
			frappe.clear_document_cache("Company", company)
			frappe.clear_document_cache("Commera Settings", "Commera Settings")
		finally:
			frappe.flags.demo_seed_bypass = False

	_refresh_visitor_cart()
	tax_mode, tax_label = _get_tax_mode()
	return {"tax_mode": tax_mode, "tax_label": tax_label}


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=30, seconds=60)
def toggle_wholesale_mode(enabled: int | bool = 1, login_buyer: int | bool = 1) -> dict:
	_require_demo_mode()
	turn_on = bool(cint(enabled))
	want_buyer_session = bool(cint(login_buyer))

	with system_user_session():
		frappe.flags.demo_seed_bypass = True
		try:
			settings = frappe.get_doc("Commera Settings")
			if turn_on:
				settings.b2b_enabled = 1
				settings.b2b_allow_quotes = 1
				settings.b2b_default_price_list = DEMO_WHOLESALE_PRICE_LIST
				settings.save(ignore_permissions=True)
			elif not want_buyer_session:
				settings.b2b_enabled = 0
				settings.save(ignore_permissions=True)
			from commera.storefront_cache import bump_prices_and_shop

			bump_prices_and_shop()
			frappe.clear_document_cache("Commera Settings", "Commera Settings")
		finally:
			frappe.flags.demo_seed_bypass = False

	if turn_on and want_buyer_session:
		if frappe.db.exists("User", DEMO_WHOLESALE_USER):
			frappe.local.login_manager.login_as(DEMO_WHOLESALE_USER)
	elif not turn_on and frappe.session.user == DEMO_WHOLESALE_USER:
		frappe.local.login_manager.logout()

	_refresh_visitor_cart()
	persona, persona_label = _get_current_persona()
	return {
		"wholesale_enabled": is_b2b_enabled(),
		"is_wholesale_buyer": _is_approved_wholesale_buyer(),
		"persona": persona,
		"persona_label": persona_label,
	}
