"""Who may still be reminded about a sent wholesale quote, checked at the moment the email goes out."""

import frappe
from frappe import _
from frappe.utils import cint, cstr

from commera.b2b.quotes import effective_quote_status
from commera.b2b.settings import is_b2b_quotes_enabled
from commera.customers.party import get_existing_party_ref, get_user_email


def get_reminder_block_reason(quotation) -> str | None:
	"""Why this quotation must not get a reminder, or None when its buyer can still pay it."""
	if not cint(quotation.get("commera_is_b2b_quote")):
		return _("not a wholesale quote")
	if not is_b2b_quotes_enabled():
		return _("wholesale quotes are turned off")
	if has_linked_order(quotation) or has_received_payment(quotation):
		return _("the quote already has an order or payment")
	# ERPNext's own status also records quotes marked lost or ordered from Desk.
	is_open = cint(quotation.docstatus) == 1 and quotation.status == "Open"
	if not is_open or effective_quote_status(quotation) != "Quoted":
		return _("the quote is no longer open")
	if not is_quote_buyer(quotation):
		return _("the quote contact cannot open this quote")
	return None


def has_linked_order(quotation) -> bool:
	return bool(
		quotation.get("commera_b2b_sales_order")
		or frappe.db.exists("Sales Order", {"commera_b2b_quote": quotation.name, "docstatus": ("<", 2)})
		or frappe.db.exists("Sales Order Item", {"prevdoc_docname": quotation.name, "docstatus": ("<", 2)})
	)


def has_received_payment(quotation) -> bool:
	return bool(
		frappe.db.exists(
			"Gateway Payment Request",
			{"ref_doctype": "Quotation", "ref_docname": quotation.name, "status": "Paid"},
		)
	)


def is_quote_buyer(quotation) -> bool:
	"""Whether the quote's contact has a login that can open and pay it."""
	email = cstr(quotation.contact_email).strip().lower()
	if not email or quotation.quotation_to != "Customer":
		return False
	customer = frappe.get_doc("Customer", quotation.party_name)
	if customer.disabled or customer.get("commera_b2b_status") != "Approved":
		return False
	for row in customer.portal_users:
		if cstr(get_user_email(row.user)).lower() != email:
			continue
		# A login shared by several customers opens only the quotes of the one it resolves to.
		party = get_existing_party_ref(row.user)
		opens_this_customer = bool(party) and tuple(party[:2]) == ("Customer", customer.name)
		if opens_this_customer and cint(frappe.db.get_value("User", row.user, "enabled")):
			return True
	return False
