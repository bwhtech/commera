import frappe
from frappe import _
from frappe.utils import cstr

from commera.api.permission import has_app_permission
from commera.b2b.settings import is_b2b_enabled, validate_wholesale_list


def check_access(customer: str, permission: str):
	if not has_app_permission() or not is_b2b_enabled():
		raise frappe.PermissionError
	frappe.has_permission("Customer", doc=customer, ptype=permission, throw=True)


@frappe.whitelist(methods=["GET", "POST"])
@frappe.read_only()
def get_customer_b2b(customer: str):
	check_access(customer, "read")
	doc = frappe.get_doc("Customer", customer)
	return {
		"customer": doc.name,
		"customer_name": doc.customer_name,
		"b2b_status": doc.commera_b2b_status or "",
		"company_name": doc.commera_b2b_company_name or "",
		"notes": doc.commera_b2b_notes or "",
		"price_list": doc.commera_b2b_price_list or "",
		"default_price_list": frappe.get_cached_doc("Commera Settings").b2b_default_price_list or "",
		# As on the Markets screen, staff may choose active selling lists without reading their prices.
		"price_list_options": frappe.get_all(
			"Price List", filters={"enabled": 1, "selling": 1}, pluck="name", order_by="name"
		),
	}


@frappe.whitelist(methods=["POST"])
def save_customer_b2b(customer: str, b2b_status: str | None = None, price_list: str | None = None):
	check_access(customer, "write")
	doc = frappe.get_doc("Customer", customer, for_update=True)
	if b2b_status is not None:
		if b2b_status not in ("Approved", "Rejected", doc.commera_b2b_status or ""):
			frappe.throw(_("Choose a valid wholesale status."))
		doc.commera_b2b_status = b2b_status
	if price_list is not None:
		doc.commera_b2b_price_list = cstr(price_list).strip() or None
		validate_wholesale_list(doc.commera_b2b_price_list)
	if doc.commera_b2b_status == "Approved":
		name = doc.commera_b2b_price_list or frappe.get_cached_doc("Commera Settings").b2b_default_price_list
		if not name or doc.disabled:
			frappe.throw(_("Select a price list and enable this customer before approving wholesale access."))
		validate_wholesale_list(name)
	doc.save()
	return get_customer_b2b(customer)
