from functools import wraps

import frappe
from erpnext.controllers.website_list_for_contact import get_transaction_list
from frappe import _
from frappe.rate_limiter import rate_limit

from commera.search.typeahead import get_typeahead
from commera.utils import get_available_stocks, validate_document_access


def auth_required(func):
	@wraps(func)
	def wrapper(*args, **kwargs):
		current_user = frappe.session.user
		if current_user == "Guest":
			raise frappe.PermissionError
		return func(*args, **kwargs)

	return wrapper


# Only what the screen renders: the whole document carries contact_email, phone and the address block.
ORDER_DETAIL_FIELDS = (
	"name",
	"status",
	"docstatus",
	"transaction_date",
	"delivery_date",
	"currency",
	"net_total",
	"total_taxes_and_charges",
	"grand_total",
	"rounded_total",
)
ORDER_DETAIL_ITEM_FIELDS = ("item_code", "item_name", "qty", "rate", "amount", "image")


# Guests read an order only with its private link key; validate_document_access compares it.
@frappe.whitelist(allow_guest=True)  # nosemgrep: guest-whitelisted-method
@rate_limit(limit=120, seconds=60 * 60)
def get_order_detail(order_name: str, key: str | None = None):
	sales_order = validate_document_access("Sales Order", order_name, key)

	detail = {fieldname: sales_order.get(fieldname) for fieldname in ORDER_DETAIL_FIELDS}
	detail["items"] = [
		{fieldname: item.get(fieldname) for fieldname in ORDER_DETAIL_ITEM_FIELDS}
		for item in sales_order.items
	]
	return {"sales_order": detail}


@frappe.whitelist()
def get_whitelist_transaction_list(
	doctype: str,
	txt: str | None = None,
	filters: dict | None = None,
	limit_start: int | str = 0,
	limit_page_length: int | str = 20,
	order_by: str = "modified",
	custom: bool = False,
):
	return get_transaction_list(doctype, txt, filters, limit_start, limit_page_length, order_by, custom)


# Catalogue search is public and rate limited; it returns only published products.
@frappe.whitelist(allow_guest=True)  # nosemgrep: guest-whitelisted-method
@rate_limit(limit=120, seconds=60)
def get_search_results(search: str):
	"""The product cards of `commera.api.search.typeahead`, kept for themes that call this endpoint."""
	return get_typeahead(search)["products"]


@frappe.whitelist()
def notify_user_product(item: str):
	try:
		user = frappe.session.user

		exists = frappe.db.exists(
			"OOS Notify Subscription",
			{
				"user": user,
				"item": item,
			},
		)
		if exists:
			frappe.db.set_value("OOS Notify Subscription", exists, "notified", 0)
		else:
			frappe.get_doc(
				{
					"doctype": "OOS Notify Subscription",
					"user": user,
					"item": item,
					"notified": 0,
				}
			).insert()
	except Exception:
		frappe.throw(_("Cannot subscribe for notification"))


SEO_PREVIEW_FIELDS = ("store_name", "seo_title_template", "default_meta_description")
# The Commera Settings fields each extended Desk form shows. Commera Settings itself is not readable
# by every user who edits these forms.
FORM_SETTINGS_FIELDS = {
	"Item": ("based_on_attribute", "default_price_list", "sale_price_list"),
	"Style Attribute Variant": SEO_PREVIEW_FIELDS,
	"Commera Collection": SEO_PREVIEW_FIELDS,
	"Commera Settings": SEO_PREVIEW_FIELDS,
}


@frappe.whitelist(methods=["GET"])
def get_form_settings(doctype: str) -> dict:
	fieldnames = FORM_SETTINGS_FIELDS.get(doctype)
	if not fieldnames:
		frappe.throw(_("{0} shows no Commera Settings").format(doctype))
	frappe.has_permission(doctype, "read", throw=True)

	settings = frappe.get_cached_doc("Commera Settings")
	return {fieldname: settings.get(fieldname) for fieldname in fieldnames}


@frappe.whitelist()
def get_stock_for_items(item_codes: list[str] | str):
	frappe.has_permission("Bin", throw=True)

	if isinstance(item_codes, str):
		item_codes = frappe.parse_json(item_codes)

	warehouse = frappe.get_cached_value("Commera Settings", "Commera Settings", "ecommerce_warehouse")
	stocks = get_available_stocks(item_codes, warehouse)
	return {item_code: data["stock_qty"] for item_code, data in stocks.items()}
