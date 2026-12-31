"""What the extended Desk forms read, such as Item and Sales Order."""

import frappe
from frappe import _

from commera.catalog.stock import get_available_stocks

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
