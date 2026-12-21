import frappe
from frappe import _
from frappe.utils import flt

from commera.catalog.pricing import (
	add_pricing_comment,
	get_base_price_rows_by_key,
	get_selling_price_lists,
	get_size_item_codes,
	require_variant_pricing_permissions,
	upsert_item_prices,
)


def get_editable_wholesale_list() -> str | None:
	"""The default wholesale list, unless shoppers buy from it too: an edit there would change retail prices."""
	name = frappe.get_cached_doc("Commera Settings").b2b_default_price_list
	if not name or name in get_selling_price_lists():
		return None
	price_list = frappe.get_cached_value("Price List", name, ["enabled", "selling"], as_dict=True)
	return name if price_list and price_list.enabled and price_list.selling else None


def get_product_wholesale_prices(item_template: str) -> dict:
	price_list = get_editable_wholesale_list()
	if not price_list:
		name = frappe.get_cached_doc("Commera Settings").b2b_default_price_list
		return {
			"price_list": None,
			"retail_price_list": name if name in get_selling_price_lists() else None,
			"currency": None,
			"rates": {},
		}
	price_rows = get_base_price_rows_by_key(get_size_item_codes(item_template), [price_list])
	return {
		"price_list": price_list,
		"retail_price_list": None,
		"currency": frappe.get_cached_value("Price List", price_list, "currency"),
		"rates": {
			item_code: flt(row.price_list_rate) for (item_code, _price_list), row in price_rows.items()
		},
	}


def save_wholesale_price(item_template: str, rate: float, style_attribute_variant: str | None = None) -> dict:
	require_variant_pricing_permissions(item_template)
	if flt(rate) <= 0:
		frappe.throw(_("Enter a price above zero. A price cannot be removed once it is set."))
	price_list = get_editable_wholesale_list()
	if not price_list:
		frappe.throw(_("Choose a price list for wholesale in Settings first."))

	variants = [style_attribute_variant] if style_attribute_variant else None
	item_codes = get_size_item_codes(item_template, variants)
	if not item_codes:
		frappe.throw(_("This product has nothing to price yet."))
	counts = upsert_item_prices(
		{(item_code, price_list): flt(rate) for item_code in item_codes}, item_template=item_template
	)
	add_pricing_comment(item_template, counts)
	return get_product_wholesale_prices(item_template)
