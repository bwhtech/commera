import frappe
from frappe import _
from frappe.rate_limiter import rate_limit
from frappe.utils import cstr

from commera.b2b.quotes import (
	decline_quote as decline_quote_doc,
)
from commera.b2b.quotes import (
	format_quote_detail,
	list_buyer_quotes,
	load_buyer_quote,
	start_buyer_quote_payment,
	submit_quote_request,
)
from commera.b2b.settings import get_wholesale_customer, get_wholesale_list, is_b2b_enabled
from commera.checkout.approval import get_checkout_version, validate_checkout_version
from commera.checkout.session import lock_for_edit, save_cart_quotation
from commera.customers.party import get_existing_party_ref, get_party
from commera.platform.db import retry_on_deadlock
from commera.sdk.cart import get_open_cart_quotation


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=10, seconds=3600, user_based=True)
@retry_on_deadlock
def apply_for_b2b(company_name: str, notes: str | None = None) -> dict:
	"""The applicant may request review of their own account, never edit its ERP identity or terms."""
	if frappe.session.user == "Guest" or not is_b2b_enabled():
		raise frappe.PermissionError
	company_name = cstr(company_name).strip()
	notes = cstr(notes).strip()
	if not company_name or len(company_name) > 140 or len(notes) > 2000:
		frappe.throw(_("Enter a business name of up to 140 characters and notes of up to 2,000 characters."))
	existing = get_existing_party_ref(frappe.session.user)
	if existing and (existing[0] != "Customer" or existing[2]):
		raise frappe.PermissionError
	party = get_party()
	if party.doctype != "Customer" or party.disabled:
		raise frappe.PermissionError
	customer = frappe.get_doc("Customer", party.name, for_update=True)
	if not any(row.user == frappe.session.user for row in customer.portal_users):
		raise frappe.PermissionError
	if customer.commera_b2b_status not in ("Pending", "Approved"):
		customer.commera_b2b_company_name = company_name
		customer.commera_b2b_notes = notes
		customer.commera_b2b_status = "Pending"
		# The shopper owns this portal link. Only the application fields above are writable here.
		customer.save(ignore_permissions=True)
	return {"status": customer.commera_b2b_status, "company_name": customer.commera_b2b_company_name}


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=60, seconds=3600, user_based=True)
@retry_on_deadlock
def set_checkout_po_number(po_no: str | None = None, expected_version: str | None = None) -> dict:
	customer = get_wholesale_customer()
	if not customer:
		raise frappe.PermissionError
	quotation = get_open_cart_quotation()
	if not quotation:
		frappe.throw(_("Enter your address first."), frappe.DoesNotExistError)
	value = cstr(po_no).strip()
	if len(value) > 140:
		frappe.throw(_("Use at most 140 characters for your PO number."))
	lock_for_edit(quotation)
	if (
		quotation.docstatus
		or quotation.party_name != customer.name
		or not quotation.commera_is_wholesale
		or quotation.selling_price_list != get_wholesale_list(quotation.currency, customer)
	):
		raise frappe.PermissionError
	validate_checkout_version(quotation, expected_version)
	if value != (quotation.commera_b2b_po_no or ""):
		quotation.commera_b2b_po_no = value or None
		save_cart_quotation(quotation)
	return {"po_no": value, "version": get_checkout_version(quotation)}


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=30, seconds=3600, user_based=True)
@retry_on_deadlock
def request_quote(
	po_no: str | None = None,
	needed_by: str | None = None,
	buyer_note: str | None = None,
	billing_address: str | None = None,
	shipping_address: str | None = None,
	lines: list[dict] | str | None = None,
) -> dict:
	from commera.platform.validation import parse_json_arg

	parsed_lines = parse_json_arg(lines, list, _("Quote lines")) if lines is not None else None
	return submit_quote_request(
		lines=parsed_lines,
		po_no=po_no,
		needed_by=needed_by,
		buyer_note=buyer_note,
		billing_address=billing_address,
		shipping_address=shipping_address,
		clear_cart=parsed_lines is None,
	)


@frappe.whitelist(methods=["GET", "POST"])
@frappe.read_only()
def get_buyer_quotes(status: str | None = None, page: int = 1, page_size: int = 20) -> dict:
	return list_buyer_quotes(status=status, page=page, page_size=page_size)


@frappe.whitelist(methods=["GET", "POST"])
@frappe.read_only()
def get_buyer_quote(quote_name: str) -> dict:
	quotation, _ = load_buyer_quote(quote_name)
	return format_quote_detail(quotation, for_buyer=True)


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=60, seconds=3600, user_based=True)
@retry_on_deadlock
def start_quote_payment(
	quote_name: str,
	payment_mode: str = "",
	po_no: str | None = None,
	expected_total: float | None = None,
	payment_phone: str | None = None,
	billing_address: str | None = None,
	shipping_address: str | None = None,
) -> dict:
	return start_buyer_quote_payment(
		quote_name,
		payment_mode,
		po_no=po_no,
		expected_total=expected_total,
		payment_phone=payment_phone,
		billing_address=billing_address,
		shipping_address=shipping_address,
	)


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=30, seconds=3600, user_based=True)
@retry_on_deadlock
def decline_quote(quote_name: str, reason: str | None = None) -> dict:
	quotation, _ = load_buyer_quote(quote_name)
	return decline_quote_doc(quotation, reason=reason, by_buyer=True)
