# Copyright (c) 2025, company@bwhstudios.com and contributors
# For license information, please see license.txt

import frappe
from frappe.utils.data import cint, flt

from commera.catalog.pricing import (
	add_pricing_comment,
	get_selling_price_lists,
	get_size_item_codes,
	insert_item_prices_in_background,
	upsert_item_prices,
)


@frappe.whitelist(methods=["POST"])
def set_variant_prices(
	item_template: str,
	default_rate: float | str | None = None,
	sale_rate: float | str | None = None,
	overwrite_existing: int | str = 0,
	style_attribute_variant_list: list[str] | str | None = None,
) -> dict:
	"""Price every size Item under a template; non-positive rates leave that price list untouched."""
	frappe.has_permission("Item", doc=item_template, ptype="write", throw=True)
	frappe.has_permission("Item Price", ptype="create", throw=True)
	frappe.has_permission("Item Price", ptype="write", throw=True)

	if style_attribute_variant_list:
		style_attribute_variant_list = frappe.parse_json(style_attribute_variant_list)

	default_price_list, sale_price_list = get_selling_price_lists()
	rate_by_price_list = {
		price_list: flt(rate)
		for price_list, rate in ((default_price_list, default_rate), (sale_price_list, sale_rate))
		if flt(rate) > 0
	}

	counts = {"created": 0, "updated": 0, "skipped": 0, "queued": 0}
	if not rate_by_price_list:
		return counts

	item_codes = get_size_item_codes(item_template, style_attribute_variant_list)
	if not item_codes:
		return counts

	rate_by_key = {
		(item_code, price_list): rate
		for price_list, rate in rate_by_price_list.items()
		for item_code in item_codes
	}
	counts = upsert_item_prices(
		rate_by_key,
		item_template=item_template,
		overwrite_existing=bool(cint(overwrite_existing)),
		allow_background=True,
	)
	add_pricing_comment(item_template, counts)
	return counts
