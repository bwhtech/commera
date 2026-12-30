# Copyright (c) 2025, company@bwhstudios.com and contributors
# For license information, please see license.txt

import frappe

from commera.catalog.pricing import apply_variant_prices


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

	return apply_variant_prices(
		item_template,
		default_rate=default_rate,
		sale_rate=sale_rate,
		overwrite_existing=overwrite_existing,
		style_attribute_variant_list=style_attribute_variant_list,
	)
