import frappe
from frappe.utils.data import add_days, cint, cstr, flt, nowdate

from commera.api.permission import has_app_permission
from commera.core import get_party

SETTINGS_DOCTYPE = "Commera Settings"
INVOICE_PAYMENT_MODE = "Invoice"
HYBRID_MODE = "Hybrid (D2C + B2B)"
B2B_ONLY_MODE = "B2B Only"
B2B_STATUSES = ("Pending", "Approved", "Rejected")
QUOTE_STATUSES = ("Requested", "Quoted", "Accepted", "Declined", "Expired")

B2B_SETTINGS_FIELDS = (
	"b2b_enabled",
	"b2b_store_mode",
	"b2b_hide_prices_from_guests",
	"b2b_require_account_approval",
	"b2b_allow_quote_requests",
	"b2b_allow_invoice_checkout",
	"b2b_require_po_number",
	"b2b_min_order_amount",
	"b2b_default_price_list",
	"b2b_default_payment_terms",
)


def is_invoice_payment(payment_mode: str | None) -> bool:
	return (payment_mode or "").strip().casefold() == INVOICE_PAYMENT_MODE.casefold()


def get_b2b_settings() -> frappe._dict:
	"""Cached B2B settings from Commera Settings, safe before migrate adds the fields."""
	doc = frappe.get_cached_doc(SETTINGS_DOCTYPE)
	return frappe._dict(
		{
			"enabled": bool(cint(doc.get("b2b_enabled"))),
			"store_mode": cstr(doc.get("b2b_store_mode")) or HYBRID_MODE,
			"hide_prices_from_guests": bool(cint(doc.get("b2b_hide_prices_from_guests"))),
			"require_account_approval": bool(cint(doc.get("b2b_require_account_approval"))),
			"allow_quote_requests": bool(cint(doc.get("b2b_allow_quote_requests"))),
			"allow_invoice_checkout": bool(cint(doc.get("b2b_allow_invoice_checkout"))),
			"require_po_number": bool(cint(doc.get("b2b_require_po_number"))),
			"min_order_amount": flt(doc.get("b2b_min_order_amount")),
			"default_price_list": cstr(doc.get("b2b_default_price_list")) or None,
			"default_payment_terms": cstr(doc.get("b2b_default_payment_terms")) or None,
		}
	)


def is_b2b_enabled() -> bool:
	return get_b2b_settings().enabled


def is_b2b_only_mode() -> bool:
	settings = get_b2b_settings()
	return settings.enabled and settings.store_mode == B2B_ONLY_MODE


def get_buyer_customer(user: str | None = None) -> frappe._dict | None:
	"""Read-only B2B profile of the signed-in shopper's Customer, or None for guests."""
	user = user or frappe.session.user
	if not user or user == "Guest":
		return None
	party = get_party(user=user, create=False)
	if not party or party.doctype != "Customer":
		return None
	return frappe._dict(
		{
			"name": party.name,
			"customer_name": party.customer_name or party.name,
			"customer_type": party.get("customer_type") or "Individual",
			"tax_id": cstr(party.get("tax_id")) or None,
			"default_price_list": cstr(party.get("default_price_list")) or None,
			"payment_terms": cstr(party.get("payment_terms")) or None,
			"b2b_status": cstr(party.get("custom_b2b_status")) or "",
			"allow_net_terms": bool(cint(party.get("custom_b2b_allow_net_terms"))),
			"b2b_notes": cstr(party.get("custom_b2b_notes")) or "",
		}
	)


def is_approved_b2b_buyer(user: str | None = None, customer: frappe._dict | None = None) -> bool:
	if not is_b2b_enabled():
		return False
	customer = customer if customer is not None else get_buyer_customer(user)
	return bool(customer and customer.b2b_status == "Approved")


def should_hide_prices(user: str | None = None, customer: frappe._dict | None = None) -> bool:
	"""Hide catalog prices when enabled and the caller is neither an approved B2B buyer nor staff."""
	settings = get_b2b_settings()
	if not (settings.enabled and settings.hide_prices_from_guests):
		return False
	user = user or frappe.session.user
	if user != "Guest" and has_app_permission():
		return False
	return not is_approved_b2b_buyer(user=user, customer=customer)


def get_effective_payment_terms(customer: frappe._dict | None = None) -> str | None:
	customer = customer if customer is not None else get_buyer_customer()
	if customer and customer.payment_terms:
		return customer.payment_terms
	return get_b2b_settings().default_payment_terms


def can_use_invoice_checkout(user: str | None = None, customer: frappe._dict | None = None) -> bool:
	settings = get_b2b_settings()
	if not (settings.enabled and settings.allow_invoice_checkout):
		return False
	customer = customer if customer is not None else get_buyer_customer(user)
	if not customer or customer.b2b_status != "Approved":
		return False
	return bool(customer.allow_net_terms or customer.payment_terms or settings.default_payment_terms)


def can_request_quote(user: str | None = None, customer: frappe._dict | None = None) -> bool:
	settings = get_b2b_settings()
	if not (settings.enabled and settings.allow_quote_requests):
		return False
	user = user or frappe.session.user
	if user == "Guest":
		return False
	if settings.store_mode == B2B_ONLY_MODE or settings.hide_prices_from_guests:
		return is_approved_b2b_buyer(user=user, customer=customer) or has_app_permission()
	return True


def can_use_quick_order(user: str | None = None, customer: frappe._dict | None = None) -> bool:
	settings = get_b2b_settings()
	if not settings.enabled:
		return False
	user = user or frappe.session.user
	if user == "Guest":
		return False
	return is_approved_b2b_buyer(user=user, customer=customer) or has_app_permission()


def get_estimated_due_date(payment_terms: str | None) -> str | None:
	"""Approximate invoice due date from the Payment Terms Template's max credit_days."""
	if not payment_terms:
		return None
	rows = frappe.get_all(
		"Payment Terms Template Detail",
		filters={"parent": payment_terms},
		fields=["credit_days", "due_date_based_on"],
	)
	days = max(
		(
			cint(row.credit_days)
			for row in rows
			if "day" in cstr(row.due_date_based_on).lower() and cint(row.credit_days) > 0
		),
		default=0,
	)
	return cstr(add_days(nowdate(), days)) if days > 0 else None


def get_b2b_context(user: str | None = None) -> dict:
	"""Storefront B2B state for templates and client scripts."""
	settings = get_b2b_settings()
	if not settings.enabled:
		return {
			"enabled": False,
			"store_mode": HYBRID_MODE,
			"is_b2b_only": False,
			"hide_prices": False,
			"is_approved_buyer": False,
			"can_use_quick_order": False,
			"b2b_status": "",
			"customer": None,
			"company_name": None,
			"tax_id": None,
			"can_request_quote": False,
			"can_use_invoice": False,
			"payment_terms": None,
			"require_po_number": False,
			"min_order_amount": 0.0,
			"require_account_approval": False,
		}

	user = user or frappe.session.user
	customer = get_buyer_customer(user)
	approved = is_approved_b2b_buyer(user=user, customer=customer)
	return {
		"enabled": True,
		"store_mode": settings.store_mode,
		"is_b2b_only": settings.store_mode == B2B_ONLY_MODE,
		"hide_prices": should_hide_prices(user=user, customer=customer),
		"is_approved_buyer": approved,
		"can_use_quick_order": can_use_quick_order(user=user, customer=customer),
		"b2b_status": customer.b2b_status if customer else "",
		"customer": customer.name if (customer and customer.b2b_status) else None,
		"company_name": customer.customer_name if (customer and customer.b2b_status) else None,
		"tax_id": customer.tax_id if customer else None,
		"can_request_quote": can_request_quote(user=user, customer=customer),
		"can_use_invoice": can_use_invoice_checkout(user=user, customer=customer),
		"payment_terms": get_effective_payment_terms(customer) if approved else None,
		"require_po_number": settings.require_po_number and approved,
		"min_order_amount": settings.min_order_amount if approved else 0.0,
		"require_account_approval": settings.require_account_approval,
	}
