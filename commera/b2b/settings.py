"""Wholesale access belongs to a customer account. Billing, credit and public price lists stay independent."""

import frappe
from frappe import _
from frappe.utils import cint, cstr

from commera.platform.roles import has_app_permission

B2B_SETTINGS_FIELDS = (
	"b2b_enabled",
	"b2b_default_price_list",
	"b2b_require_po_number",
	"b2b_allow_quotes",
)
# What decides the prices a customer buys at.
WHOLESALE_PRICING_FIELDS = ("commera_b2b_status", "commera_b2b_price_list")


def is_b2b_enabled() -> bool:
	return bool(cint(frappe.get_cached_doc("Commera Settings").get("b2b_enabled")))


def is_b2b_quotes_enabled() -> bool:
	settings = frappe.get_cached_doc("Commera Settings")
	return bool(cint(settings.get("b2b_enabled")) and cint(settings.get("b2b_allow_quotes")))


def validate_wholesale_list(name: str | None):
	if name and not frappe.db.exists("Price List", {"name": name, "selling": 1, "enabled": 1}):
		frappe.throw(_("Choose an active selling price list."))


def validate_wholesale_change(customer, method: str | None = None):
	"""Read Only stops only the form, so any save that changes wholesale pricing checks the user."""
	if customer.flags.ignore_permissions or has_app_permission():
		return
	before = customer.get_doc_before_save() or {}
	if any(cstr(customer.get(field)) != cstr(before.get(field)) for field in WHOLESALE_PRICING_FIELDS):
		frappe.throw(
			_("Only someone with access to the store dashboard can change wholesale status or price list."),
			frappe.PermissionError,
		)


def get_wholesale_customer():
	"""Read only the current buyer's linked customer. Catalog reads must never create a portal link."""
	if frappe.session.user == "Guest" or not is_b2b_enabled():
		return None
	from commera.customers.party import get_existing_party_ref

	party = get_existing_party_ref(frappe.session.user)
	if not party or party[0] != "Customer" or party[2]:
		return None
	customer = frappe.get_cached_doc("Customer", party[1])
	if not customer.disabled and any(row.user == frappe.session.user for row in customer.portal_users):
		return customer
	return None


def get_wholesale_list(currency: str, customer) -> str | None:
	if not customer or customer.get("commera_b2b_status") != "Approved":
		return None
	name = customer.get("commera_b2b_price_list") or frappe.get_cached_doc("Commera Settings").get(
		"b2b_default_price_list"
	)
	if not name:
		return None
	prices = frappe.get_cached_value("Price List", name, ["enabled", "selling", "currency"], as_dict=True)
	if prices and prices.enabled and prices.selling and prices.currency == currency:
		return name
	return None


def get_b2b_context() -> dict:
	from commera.localization.market_prices import MarketPrices
	from commera.localization.resolver import get_localization

	settings = frappe.get_cached_doc("Commera Settings")
	customer = get_wholesale_customer()
	status = customer.get("commera_b2b_status") if customer else ""
	approved = status == "Approved"
	price_list = (
		get_wholesale_list(MarketPrices.of(get_localization().market).currency, customer)
		if approved
		else None
	)
	allow_quotes = bool(is_b2b_quotes_enabled())
	return {
		"enabled": is_b2b_enabled(),
		"is_approved_buyer": approved,
		"b2b_status": status or "",
		"company_name": (customer.get("commera_b2b_company_name") or customer.customer_name)
		if status
		else "",
		"require_po_number": bool(price_list and cint(settings.get("b2b_require_po_number"))),
		"price_list": price_list,
		"wholesale_available": bool(price_list),
		"allow_quotes": allow_quotes,
		"quotes_enabled": bool(approved and allow_quotes),
	}
