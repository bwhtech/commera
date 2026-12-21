import frappe
from frappe import _
from frappe.utils import cint, cstr

from commera.api.permission import has_app_permission
from commera.b2b.prices import get_product_wholesale_prices, save_wholesale_price
from commera.b2b.quotes import (
	decline_quote as decline_quote_doc,
)
from commera.b2b.quotes import (
	format_quote_detail,
	list_admin_quotes,
	revise_admin_quote,
	save_admin_quote_pricing,
	send_admin_quote,
)
from commera.b2b.settings import is_b2b_enabled, validate_wholesale_list


def check_access(customer: str, permission: str):
	if not has_app_permission() or not is_b2b_enabled():
		raise frappe.PermissionError
	frappe.has_permission("Customer", doc=customer, ptype=permission, throw=True)


def check_quote_access(quote: str | None = None, permission: str = "read"):
	if not has_app_permission():
		raise frappe.PermissionError
	frappe.has_permission("Quotation", doc=quote, ptype=permission, throw=True)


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


def check_product_access(item_template: str, permission: str):
	if not has_app_permission() or not is_b2b_enabled():
		raise frappe.PermissionError
	frappe.has_permission("Item", doc=item_template, ptype=permission, throw=True)
	frappe.has_permission("Item Price", ptype=permission, throw=True)


@frappe.whitelist(methods=["GET", "POST"])
@frappe.read_only()
def get_product_prices(item_template: str):
	check_product_access(item_template, "read")
	return get_product_wholesale_prices(item_template)


@frappe.whitelist(methods=["POST"])
def save_product_price(item_template: str, rate: float, style_attribute_variant: str | None = None):
	check_product_access(item_template, "write")
	return save_wholesale_price(item_template, rate, style_attribute_variant)


@frappe.whitelist(methods=["GET", "POST"])
@frappe.read_only()
def get_quotes(
	status: str | None = None,
	search: str | None = None,
	start: int = 0,
	page_length: int = 20,
	sort_by: str = "default",
	sort_order: str = "desc",
	conditions: list | str | None = None,
):
	check_quote_access(permission="read")
	return list_admin_quotes(
		status=status,
		search=search,
		start=start,
		page_length=page_length,
		sort_by=sort_by,
		sort_order=sort_order,
		conditions=conditions,
	)


@frappe.whitelist(methods=["GET", "POST"])
@frappe.read_only()
def get_quote(quote: str):
	check_quote_access(quote=quote, permission="read")
	doc = frappe.get_doc("Quotation", quote)
	if not cint(doc.get("commera_is_b2b_quote")):
		frappe.throw(_("This quotation is not a wholesale quote."), frappe.DoesNotExistError)
	return format_quote_detail(doc, for_buyer=False)


@frappe.whitelist(methods=["POST"])
def save_quote_pricing(
	quote: str,
	items: list[dict] | str | None = None,
	shipping_charge: float | None = None,
	valid_till: str | None = None,
	merchant_note: str | None = None,
	preview_only: int | bool = 0,
):
	check_quote_access(quote=quote, permission="read" if cint(preview_only) else "write")
	parsed_items = frappe.parse_json(items) if isinstance(items, str) else items
	return save_admin_quote_pricing(
		quote,
		items=parsed_items,
		shipping_charge=shipping_charge,
		valid_till=valid_till,
		merchant_note=merchant_note,
		preview_only=bool(cint(preview_only)),
	)


@frappe.whitelist(methods=["POST"])
def send_quote(
	quote: str,
	items: list[dict] | str | None = None,
	shipping_charge: float | None = None,
	valid_till: str | None = None,
	merchant_note: str | None = None,
):
	check_quote_access(quote=quote, permission="submit")
	parsed_items = frappe.parse_json(items) if isinstance(items, str) else items
	return send_admin_quote(
		quote,
		items=parsed_items,
		shipping_charge=shipping_charge,
		valid_till=valid_till,
		merchant_note=merchant_note,
	)


@frappe.whitelist(methods=["POST"])
def revise_quote(quote: str):
	check_quote_access(quote=quote, permission="write")
	return revise_admin_quote(quote)


@frappe.whitelist(methods=["POST"])
def decline_quote(quote: str, reason: str | None = None):
	check_quote_access(quote=quote, permission="write")
	doc = frappe.get_doc("Quotation", quote, for_update=True)
	if not cint(doc.get("commera_is_b2b_quote")):
		frappe.throw(_("This quotation is not a wholesale quote."), frappe.DoesNotExistError)
	return decline_quote_doc(doc, reason=reason, by_buyer=False)
