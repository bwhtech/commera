# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils import add_days, create_batch, nowdate
from frappe.utils.data import cint, cstr, flt

from commera.catalog.category_tree import get_item_group_category
from commera.catalog.collection_products import get_collections_by_product
from commera.catalog.listing import get_size_stock
from commera.catalog.option_rules import (
	DEFAULT_OPTION_ATTRIBUTE,
	DEFAULT_OPTION_VALUE,
	MAX_PRODUCT_OPTIONS,
	SIZE_ATTRIBUTE,
	sort_by_size_order,
)
from commera.catalog.options import get_current_options, get_variant_values
from commera.catalog.pricing import get_size_prices
from commera.catalog.publish import get_publish_blockers
from commera.catalog.stock import get_low_stock_levels, get_shared_level
from commera.catalog.variant_jobs import get_active_variant_job
from commera.orders.queries import get_permitted_orders_query
from commera.platform.store_config import IN_CLAUSE_CHUNK_SIZE
from commera.shipping.item_specs import SPEC_KEYS, get_shipping_specs
from commera.taxes.service import read_product_tax


def build_product_detail(item_template: str) -> dict:
	"""Everything one product's edit screen needs, in one call."""
	template = frappe.db.get_value(
		"Item",
		item_template,
		[
			"name",
			"item_name",
			"image",
			"item_group",
			"description",
			"disabled",
			"modified",
			"has_variants",
			"is_stock_item",
			"commera_is_gift_card",
		],
		as_dict=True,
	)
	if not template:
		frappe.throw(_("Product {0} not found").format(item_template))
	tracks_stock = bool(cint(template.is_stock_item))
	is_gift_card = bool(cint(template.commera_is_gift_card))

	configurators = frappe.get_all(
		"Style Attribute Configurator",
		filters={"item_template": item_template},
		fields=["name", "item_attribute"],
	)
	variants = (
		frappe.get_all(
			"Style Attribute Variant",
			filters={"configurator": ["in", [row.name for row in configurators]]},
			fields=["name", "attribute_value", "display_name", "is_published", "route", "creation"],
			order_by="creation asc, name asc",
		)
		if configurators
		else []
	)
	variant_names = [row.name for row in variants]

	size_rows = [
		row
		for chunk in create_batch(variant_names, IN_CLAUSE_CHUNK_SIZE)
		for row in frappe.get_all(
			"Color Size Item",
			filters={"parent": ["in", chunk], "parenttype": "Style Attribute Variant"},
			fields=["parent", "size", "item_code"],
			order_by="idx asc",
		)
	]
	values_by_item = get_variant_values([row.item_code for row in size_rows if row.item_code])
	sizes = (
		sort_by_size_order(
			size_rows,
			lambda row: values_by_item.get(row.item_code, {SIZE_ATTRIBUTE: row.size}).get(SIZE_ATTRIBUTE),
		)
		if size_rows
		else []
	)
	images = [
		row
		for chunk in create_batch(variant_names, IN_CLAUSE_CHUNK_SIZE)
		for row in frappe.get_all(
			"Website Slideshow Item",
			filters={"parent": ["in", chunk], "parenttype": "Style Attribute Variant"},
			fields=["parent", "image"],
			order_by="idx asc",
		)
	]

	item_codes = [row.item_code for row in sizes if row.item_code]
	option_attribute = configurators[0].item_attribute if configurators else None
	page_rank = {name: rank for rank, name in enumerate(variant_names)}
	options = get_current_options(
		option_attribute,
		[row.item_code for row in sorted(sizes, key=lambda row: page_rank[row.parent]) if row.item_code],
		values_by_item,
	)
	prices_by_item_code = get_size_prices(item_codes)
	stock_by_item_code = get_size_stock(item_codes) if tracks_stock else {}
	specs_by_item_code = get_shipping_specs(item_codes)
	low_stock_levels = get_low_stock_levels(item_codes) if tracks_stock else {}

	sizes_by_variant = {}
	for row in sizes:
		price = prices_by_item_code.get(cstr(row.item_code), {})
		stock = stock_by_item_code.get(cstr(row.item_code), {})
		specs = specs_by_item_code.get(cstr(row.item_code), {})
		sizes_by_variant.setdefault(row.parent, []).append(
			{
				"size": row.size,
				"item_code": row.item_code,
				"values": [
					values_by_item.get(row.item_code, {}).get(attribute) for attribute, _values in options
				],
				# default_rate is the MRP shown struck through once a sale_rate is set.
				"default_rate": price.get("default_rate"),
				"sale_rate": price.get("sale_rate"),
				"stock": stock.get("stock", 0) if tracks_stock else None,
				"committed": stock.get("committed", 0) if tracks_stock else 0,
				"restock_level": low_stock_levels.get(cstr(row.item_code)) if tracks_stock else None,
				**{key: specs.get(key) for key in SPEC_KEYS},
			}
		)

	images_by_variant = {}
	for row in images:
		images_by_variant.setdefault(row.parent, []).append(row.image)

	variants = [
		row
		for row in variants
		if not (
			option_attribute != DEFAULT_OPTION_ATTRIBUTE
			and row.attribute_value == DEFAULT_OPTION_VALUE
			and not sizes_by_variant.get(row.name)
		)
	]
	variants = sort_by_first_item(variants, sizes_by_variant)
	blockers = get_publish_blockers([row.name for row in variants])
	product_type = get_item_group_category(template.item_group)

	return {
		"name": template.name,
		"title": template.item_name,
		"image": template.image,
		"category": template.item_group,
		"product_type": product_type.id if product_type else "",
		"collections": get_collections_by_product([row.name for row in configurators]).get(
			configurators[0].name if configurators else None, []
		),
		"description": template.description,
		"disabled": bool(template.disabled),
		"tracks_stock": tracks_stock,
		"is_gift_card": is_gift_card,
		"updated": template.modified,
		"restock_level": get_shared_level(low_stock_levels) if tracks_stock else None,
		"option_attribute": option_attribute,
		"options": [{"attribute": attribute, "values": values} for attribute, values in options],
		"can_edit_options": bool(template.has_variants and configurators)
		and len(options) <= MAX_PRODUCT_OPTIONS,
		# In the Size attribute's order so sparse colours do not merge out of sequence.
		"size_order": list(dict.fromkeys(row.size for row in sizes)),
		"variants": [
			{
				"name": row.name,
				"option": row.attribute_value or row.display_name,
				"is_published": bool(row.is_published),
				"route": row.route,
				"storefront_url": f"/products/{row.route}" if row.route else None,
				"sizes": sizes_by_variant.get(row.name, []),
				"images": images_by_variant.get(row.name, []),
				"blockers": blockers[row.name],
			}
			for row in variants
		],
		"recent_sales": get_recent_product_sales(item_codes)
		if frappe.has_permission("Sales Order", ptype="read")
		else None,
		"tax": read_product_tax(template.name, template.item_group, template.item_name),
		"active_variant_job": get_active_variant_job(template.name),
	}


def sort_by_first_item(variants: list, sizes_by_variant: dict) -> list:
	"""Colours in the order the seller added them: generate_variants groups colour rows in no set order, so
	a colour's first item is the truer clock, and a colour with no items falls back to its own creation."""
	item_codes = [
		size["item_code"] for sizes in sizes_by_variant.values() for size in sizes if size["item_code"]
	]
	created = {}
	for chunk in create_batch(item_codes, IN_CLAUSE_CHUNK_SIZE):
		for name, creation in frappe.get_all(
			"Item", filters={"name": ["in", chunk]}, fields=["name", "creation"], as_list=True
		):
			created[name] = creation

	def first_created(variant):
		times = [
			created[size["item_code"]]
			for size in sizes_by_variant.get(variant.name, [])
			if size["item_code"] in created
		]
		return (min(times) if times else variant.creation, variant.name)

	return sorted(variants, key=first_created) if item_codes else variants


def get_recent_product_sales(item_codes, window_days: int = 30) -> dict:
	"""Units, orders and revenue for one product's own sizes over the trailing window."""
	if not item_codes:
		return {"window_days": window_days, "units_sold": 0, "order_count": 0, "revenue": 0}

	sales_order = frappe.qb.DocType("Sales Order")
	sales_order_item = frappe.qb.DocType("Sales Order Item")
	rows = []
	for chunk in create_batch(list(item_codes), IN_CLAUSE_CHUNK_SIZE):
		rows.extend(
			frappe.qb.from_(sales_order_item)
			.join(sales_order)
			.on(sales_order.name == sales_order_item.parent)
			.select(sales_order_item.qty, sales_order_item.amount, sales_order.name)
			.where(
				(sales_order_item.item_code.isin(chunk))
				& sales_order.name.isin(get_permitted_orders_query(["name"]))
				& (sales_order.docstatus == 1)
				& (sales_order.transaction_date >= add_days(nowdate(), -window_days))
			)
			.run(as_dict=True)
		)

	return {
		"window_days": window_days,
		"units_sold": sum(flt(row.qty) for row in rows),
		"order_count": len({row.name for row in rows}),
		"revenue": sum(flt(row.amount) for row in rows),
	}
