# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import frappe
from frappe.utils.data import cstr, flt

from commera.catalog.images import get_item_images
from commera.catalog.pricing import get_item_templates_by_item_code

TOP_PRODUCT_LIMIT = 5


def get_most_bought(paid_order_names: list) -> dict:
	"""What the customer kept from their paid orders, one row per product with the sizes and colours they
	chose. Returned units and unpaid orders are left out, the rule behind "N paid"."""
	lines = read_kept_lines(paid_order_names)
	if not lines:
		return {"units": 0, "product_count": 0, "top_products": []}

	item_codes = list({line.item_code for line in lines})
	product_by_code = get_product_by_item_code(item_codes)
	products = {}
	for line in lines:
		product = products.setdefault(
			product_by_code[line.item_code], frappe._dict(units=0.0, spend=0.0, units_by_item={})
		)
		product.units += line.units
		product.spend += line.spend
		product.units_by_item[line.item_code] = product.units_by_item.get(line.item_code, 0) + line.units

	ranked = sorted(products.items(), key=lambda entry: (-entry[1].units, entry[0]))[:TOP_PRODUCT_LIMIT]
	return {
		"units": sum(line.units for line in lines),
		"product_count": len(products),
		"top_products": describe_products(ranked),
	}


def read_kept_lines(order_names: list) -> list:
	"""Each order line's units less those returned, with its spend scaled to match; fully returned lines
	are dropped. Spend is the net amount, which carries the line's share of any order discount."""
	if not order_names:
		return []
	lines = frappe.get_all(
		"Sales Order Item",
		filters={"parent": ["in", order_names], "parenttype": "Sales Order"},
		fields=["item_code", "qty", "returned_qty", "base_net_amount"],
	)
	kept = []
	for line in lines:
		units = flt(line.qty) - flt(line.returned_qty)
		if units > 0:
			kept.append(
				frappe._dict(
					item_code=line.item_code,
					units=units,
					spend=flt(line.base_net_amount) * units / flt(line.qty),
				)
			)
	return kept


def get_product_by_item_code(item_codes: list) -> dict:
	"""Each sold size's product template, or the item itself when it has none."""
	template_by_code = get_item_templates_by_item_code(item_codes)
	variant_of = dict(
		frappe.get_all(
			"Item", filters={"name": ["in", item_codes]}, fields=["name", "variant_of"], as_list=True
		)
	)
	return {code: template_by_code.get(code) or variant_of.get(code) or code for code in item_codes}


def describe_products(ranked: list) -> list:
	item_codes = [code for _product, totals in ranked for code in totals.units_by_item]
	labels = get_variant_labels(item_codes)
	images = get_item_images(item_codes)
	names = dict(
		frappe.get_all(
			"Item",
			filters={"name": ["in", [product for product, _totals in ranked]]},
			fields=["name", "item_name"],
			as_list=True,
		)
	)
	rows = []
	for product, totals in ranked:
		variants = sorted(totals.units_by_item, key=lambda code: (-totals.units_by_item[code], code))
		rows.append(
			{
				"product": product,
				"name": names.get(product) or product,
				"variants": [labels[code] for code in variants if labels.get(code)],
				"units": totals.units,
				"spend": totals.spend,
				"image": next((images[code] for code in variants if images.get(code)), None),
			}
		)
	return rows


def get_variant_labels(item_codes: list) -> dict:
	"""A variant's attribute values in order, such as "Red · M"."""
	values_by_code = {}
	for row in frappe.get_all(
		"Item Variant Attribute",
		filters={"parent": ["in", item_codes], "parenttype": "Item"},
		fields=["parent", "attribute_value"],
		order_by="idx asc",
	):
		if row.attribute_value:
			values_by_code.setdefault(row.parent, []).append(cstr(row.attribute_value))
	return {code: " · ".join(values) for code, values in values_by_code.items()}
