import frappe
from frappe import _
from frappe.rate_limiter import rate_limit
from frappe.utils import cstr

from commera.api.payments import checkout_write_lock, save_cart_quotation
from commera.b2b.settings import get_wholesale_customer, get_wholesale_list, is_b2b_enabled
from commera.core import get_existing_party_ref, get_party
from commera.sdk.cart import get_open_cart_quotation


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=10, seconds=3600, user_based=True)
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
def set_checkout_po_number(po_no: str | None = None) -> dict:
	customer = get_wholesale_customer()
	if not customer:
		raise frappe.PermissionError
	quotation = get_open_cart_quotation()
	if not quotation:
		frappe.throw(_("Enter your address first."), frappe.DoesNotExistError)
	value = cstr(po_no).strip()
	if len(value) > 140:
		frappe.throw(_("Use at most 140 characters for your PO number."))
	with checkout_write_lock(quotation):
		if (
			quotation.docstatus
			or quotation.party_name != customer.name
			or not quotation.commera_is_wholesale
			or quotation.selling_price_list != get_wholesale_list(quotation.currency, customer)
		):
			raise frappe.PermissionError
		if value != (quotation.commera_b2b_po_no or ""):
			quotation.commera_b2b_po_no = value or None
			save_cart_quotation(quotation)
	return {"po_no": value}
