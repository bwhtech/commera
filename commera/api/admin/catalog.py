# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit
from frappe.utils.data import cint, cstr, flt

from commera.api.admin.variant_pricing import set_variant_prices
from commera.catalog.attributes import (
	add_attribute_value_record,
	create_attribute_record,
	delete_swatch,
	read_attribute_values,
	read_attributes,
	rename_attribute_value_record,
	save_swatch,
)
from commera.catalog.category_tree import get_choices
from commera.catalog.collection_products import CATEGORY
from commera.catalog.collections import (
	COLLECTION_PAGE_LENGTH,
	add_collection_members,
	delete_collection_record,
	read_categories,
	read_collection_detail,
	read_collection_list,
	read_collections,
	read_default_category,
	remove_collection_members,
	rename_collection_record,
	save_category,
	save_collection,
)
from commera.catalog.detail import build_product_detail
from commera.catalog.listing import (
	PAGE_LENGTH,
	TOP_PRODUCTS_LIMIT,
	read_pricing_rows,
	read_product_list,
	read_top_products,
)
from commera.catalog.media import parse_image_urls
from commera.catalog.options import save_product_options_for_template
from commera.catalog.pricing import get_size_item_codes
from commera.catalog.product_taxonomy import (
	find_category,
	get_category_options,
	get_option_names,
	get_store_category_groups,
	search_categories,
)
from commera.catalog.products import (
	delete_product_chain,
	save_product,
	save_product_published,
	set_product_restock_level,
	update_product_doc,
)
from commera.catalog.publish import get_publish_blockers
from commera.catalog.stock import stock_receipt_payload
from commera.catalog.variant_jobs import get_variant_job_status as read_variant_job_status
from commera.catalog.variant_jobs import retry_variant_job_run
from commera.platform import telemetry
from commera.platform.db import retry_on_deadlock
from commera.platform.request_keys import run_once_per_request_key
from commera.shipping.item_specs import save_package_specs

MAX_CATEGORY_RESULTS = 100


@frappe.whitelist()
@frappe.read_only()
def get_products(
	search: str | None = None,
	collection: str | None = None,
	disabled: int | None = None,
	published: int | None = None,
	start: int = 0,
	page_length: int = PAGE_LENGTH,
	sort_by: str = "updated",
	sort_order: str = "desc",
	conditions: list | str | None = None,
):
	"""One call, one complete Products screen."""
	frappe.has_permission("Item", ptype="read", throw=True)
	return read_product_list(
		search=search,
		collection=collection,
		disabled=disabled,
		published=published,
		start=start,
		page_length=page_length,
		sort_by=sort_by,
		sort_order=sort_order,
		conditions=conditions,
	)


@frappe.whitelist()
@frappe.read_only()
def get_pricing_rows(
	search: str | None = None,
	collection: str | None = None,
	start: int = 0,
	page_length: int = PAGE_LENGTH,
	sort_by: str = "updated",
	sort_order: str = "desc",
	conditions: list | str | None = None,
):
	"""One row per sellable option (Style Attribute Variant) for Pricing.vue."""
	frappe.has_permission("Item", ptype="read", throw=True)
	return read_pricing_rows(
		search=search,
		collection=collection,
		start=start,
		page_length=page_length,
		sort_by=sort_by,
		sort_order=sort_order,
		conditions=conditions,
	)


@frappe.whitelist()
@frappe.read_only()
def get_product(item_template: str):
	"""Everything one product's edit screen needs, in one call."""
	frappe.has_permission("Item", doc=item_template, ptype="read", throw=True)
	return build_product_detail(item_template)


@frappe.whitelist()
@frappe.read_only()
def get_top_products(limit: int = TOP_PRODUCTS_LIMIT):
	"""Home screen bestsellers, one row per product template."""
	frappe.has_permission("Item", ptype="read", throw=True)
	frappe.has_permission("Sales Order", ptype="read", throw=True)
	return read_top_products(limit=limit)


@frappe.whitelist()
def get_categories(search_text: str | None = None):
	frappe.has_permission("Item Group", ptype="read", throw=True)
	return read_categories(search_text)


@frappe.whitelist()
def get_default_category() -> str | None:
	frappe.has_permission("Item Group", ptype="read", throw=True)
	return read_default_category()


@frappe.whitelist()
@frappe.read_only()
def get_category_choices(search_text: str | None = None, parent: str | None = None):
	frappe.has_permission("Item Group", ptype="read", throw=True)
	return get_choices(cstr(search_text).strip(), cstr(parent).strip())


@frappe.whitelist(methods=["POST"])
def create_category(title: str, top_level: bool | int = False, gst_hsn_code: str | None = None):
	frappe.has_permission("Item Group", ptype="create", throw=True)
	return save_category(title, cint(top_level), gst_hsn_code)


@frappe.whitelist()
def get_collections(search_text: str | None = None):
	frappe.has_permission(CATEGORY, ptype="read", throw=True)
	return read_collections(search_text)


@frappe.whitelist()
@frappe.read_only()
def list_collections(
	search: str | None = None,
	start: int = 0,
	page_length: int = PAGE_LENGTH,
	sort_by: str = "title",
	sort_order: str = "asc",
):
	frappe.has_permission(CATEGORY, ptype="read", throw=True)
	return read_collection_list(
		search=search, start=start, page_length=page_length, sort_by=sort_by, sort_order=sort_order
	)


@frappe.whitelist()
@frappe.read_only()
def get_collection_detail(
	collection: str, search: str | None = None, start: int = 0, page_length: int = COLLECTION_PAGE_LENGTH
):
	frappe.has_permission(CATEGORY, ptype="read", throw=True)
	return read_collection_detail(collection, search=search, start=start, page_length=page_length)


@frappe.whitelist(methods=["POST"])
def create_collection(title: str):
	collection = save_collection(title)
	telemetry.capture("collection_created")
	return collection


@frappe.whitelist(methods=["POST"])
def rename_collection(collection: str, title: str):
	frappe.has_permission(CATEGORY, ptype="write", throw=True)
	return rename_collection_record(collection, title)


@frappe.whitelist(methods=["POST"])
def delete_collection(collection: str):
	frappe.has_permission(CATEGORY, ptype="delete", throw=True)
	delete_collection_record(collection)


@frappe.whitelist(methods=["POST"])
def add_products_to_collection(item_templates: list | str, collection: str):
	return add_collection_members(item_templates, collection)


@frappe.whitelist(methods=["POST"])
def remove_products_from_collection(item_templates: list | str, collection: str):
	return remove_collection_members(item_templates, collection)


@frappe.whitelist()
@frappe.read_only()
def get_attribute_values(attribute: str):
	"""The colours and sizes this store already uses, so the create form suggests instead of retypes."""
	frappe.has_permission("Item Attribute", doc=attribute, ptype="read", throw=True)
	return read_attribute_values(attribute)


@frappe.whitelist()
@frappe.read_only()
def get_attributes():
	"""The Attributes screen: every Item Attribute with its values, swatches and a live usage count."""
	frappe.has_permission("Item Attribute", ptype="read", throw=True)
	return read_attributes()


@frappe.whitelist(methods=["POST"])
def create_attribute(name: str, values: list | str | None = None):
	"""A new attribute, with as many starting values as the owner typed, comma separated."""
	frappe.has_permission("Item Attribute", ptype="create", throw=True)
	return create_attribute_record(name, values)


@frappe.whitelist(methods=["POST"])
def add_attribute_value(attribute: str, value: str, abbreviation: str | None = None):
	"""Add one value to an existing attribute."""
	frappe.has_permission("Item Attribute", doc=attribute, ptype="write", throw=True)
	return add_attribute_value_record(attribute, value, abbreviation)


@frappe.whitelist(methods=["POST"])
def set_swatch(attribute: str, value: str, color: str | None = None, image: str | None = None):
	"""Give one attribute value a swatch — a colour, an image, or both."""
	frappe.has_permission("Item Attribute", doc=attribute, ptype="write", throw=True)
	return save_swatch(attribute, value, color, image)


@frappe.whitelist(methods=["POST"])
def rename_attribute_value(attribute: str, value: str, new_value: str):
	"""Rename one value when no product uses it."""
	frappe.has_permission("Item Attribute", doc=attribute, ptype="write", throw=True)
	return rename_attribute_value_record(attribute, value, new_value)


@frappe.whitelist(methods=["POST"])
def clear_swatch(attribute: str, value: str):
	"""Drop the swatch for one value. The value itself stays."""
	frappe.has_permission("Item Attribute", doc=attribute, ptype="write", throw=True)
	return delete_swatch(attribute, value)


@frappe.whitelist()
def get_product_types(category: str):
	frappe.has_permission("Item Attribute", ptype="read", throw=True)
	return get_store_category_groups(cstr(category).strip())


@frappe.whitelist()
def get_option_suggestions(product_type: str):
	frappe.has_permission("Item Attribute", ptype="read", throw=True)
	category = find_category(cstr(product_type))
	return get_category_options(category) if category else []


@frappe.whitelist()
def get_taxonomy_option_names():
	frappe.has_permission("Item Attribute", ptype="read", throw=True)
	return get_option_names()


@frappe.whitelist()
@frappe.read_only()
def search_product_categories(query: str, limit: int = 20, excluded_verticals: str | list | None = None):
	frappe.has_permission("Item Attribute", ptype="read", throw=True)
	return search_categories(
		cstr(query),
		min(max(cint(limit), 1), MAX_CATEGORY_RESULTS),
		frozenset(cstr(vertical) for vertical in frappe.parse_json(excluded_verticals or "[]")),
	)


@frappe.whitelist(methods=["POST"])
def create_product(
	title: str,
	category: str | None = None,
	collections: list | str | None = None,
	options: list | str | None = None,
	price: float | str | None = None,
	sale_price: float | str | None = None,
	combinations: list | str | None = None,
	new_category: str | None = None,
):
	product = save_product(
		title, category, collections, options, price, sale_price, combinations, new_category
	)
	telemetry.capture("product_created", {"source": "options" if frappe.parse_json(options) else "manual"})
	return product


@frappe.whitelist(methods=["POST"])
def save_product_options(
	item_template: str | int,
	add: list | str | None = None,
	remove: list | str | None = None,
	option_attribute: str | None = None,
	options: list | str | None = None,
):
	frappe.has_permission("Item", doc=item_template, ptype="write", throw=True)
	frappe.has_permission("Item", ptype="create", throw=True)
	return save_product_options_for_template(
		item_template, add=add, remove=remove, option_attribute=option_attribute, options=options
	)


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_variant_job_status(job_id: str):
	return read_variant_job_status(job_id)


@frappe.whitelist(methods=["POST"])
def retry_variant_job(job_id: str):
	return retry_variant_job_run(job_id)


@frappe.whitelist(methods=["POST"])
def update_product(
	item_template: str,
	title: str | None = None,
	category: str | None = None,
	description: str | None = None,
	disabled: int | str | None = None,
	collections: list | str | None = None,
	tax_template: str | None = None,
	gst_hsn_code: str | None = None,
):
	"""`tax_template` "" resets the product to its category's rate; `gst_hsn_code` "" clears the code."""
	frappe.has_permission("Item", doc=item_template, ptype="write", throw=True)
	return update_product_doc(
		item_template,
		title=title,
		category=category,
		description=description,
		disabled=disabled,
		collections=collections,
		tax_template=tax_template,
		gst_hsn_code=gst_hsn_code,
	)


@frappe.whitelist(methods=["POST"])
def delete_product(item_template: str | int):
	"""Remove a product nothing refers to, options and sellable sizes included."""
	frappe.has_permission("Item", doc=item_template, ptype="delete", throw=True)
	return delete_product_chain(item_template)


@frappe.whitelist(methods=["POST"])
def set_restock_level(item_template: str | int, level: int | str, item_codes: list | str | None = None):
	"""The stock level a product reads as low at: on every size, or only on `item_codes`."""
	frappe.has_permission("Item", doc=item_template, ptype="write", throw=True)
	return set_product_restock_level(item_template, level, frappe.parse_json(item_codes))


@frappe.whitelist(methods=["POST"])
def set_variant_published(style_attribute_variant: str, publish: int | str):
	variant = frappe.get_doc("Style Attribute Variant", style_attribute_variant)
	variant.check_permission("write")

	publish = cint(publish)
	if publish:
		blockers = get_publish_blockers([variant.name])[variant.name]
		if blockers:
			frappe.throw(_("Cannot publish yet: {0}").format(", ".join(blockers)))

	was_published = variant.is_published
	variant.is_published = publish
	variant.save()
	if publish and not was_published:
		telemetry.capture("product_published")

	return {"name": variant.name, "is_published": bool(variant.is_published)}


@frappe.whitelist(methods=["POST"])
def add_product_images(style_attribute_variant: str, file_urls: list | str):
	"""Attach already-uploaded files to an option, then report what still blocks publishing."""
	variant = frappe.get_doc("Style Attribute Variant", style_attribute_variant)
	variant.check_permission("write")
	variant.add_images(parse_image_urls(file_urls))
	variant.reload()

	return {
		"name": variant.name,
		"images": [row.image for row in variant.images],
		"blockers": get_publish_blockers([variant.name])[variant.name],
	}


@frappe.whitelist(methods=["POST"])
def remove_product_image(style_attribute_variant: str, file_url: str):
	variant = frappe.get_doc("Style Attribute Variant", style_attribute_variant)
	variant.remove_image(file_url)
	variant.reload()

	return {
		"name": variant.name,
		"images": [row.image for row in variant.images],
		"blockers": get_publish_blockers([variant.name])[variant.name],
	}


@frappe.whitelist(methods=["POST"])
def move_product_image(style_attribute_variant: str, file_url: str, position: int | str = 0):
	"""Put one photo at a position, 0 being the cover. Undoing a removal puts the photo back where it was."""
	variant = frappe.get_doc("Style Attribute Variant", style_attribute_variant)
	variant.check_permission("write")
	moved = next((row for row in variant.images if row.image == file_url), None)
	if not moved:
		frappe.throw(_("Image not found on this variant: {0}").format(file_url))

	rows = [row for row in variant.images if row is not moved]
	rows.insert(max(0, min(cint(position), len(rows))), moved)
	for index, row in enumerate(rows, start=1):
		row.idx = index
	variant.images = rows
	variant.save()

	return {"name": variant.name, "images": [row.image for row in variant.images]}


@frappe.whitelist(methods=["POST"])
def save_product_prices(style_attribute_variant: str, size_prices: list | str):
	"""Edit the per-size default and sale prices of one option."""
	variant = frappe.get_doc("Style Attribute Variant", style_attribute_variant)
	return variant.save_size_prices(size_prices)


@frappe.whitelist(methods=["POST"])
def set_variant_price(
	style_attribute_variant: str,
	default_rate: float | str | None = None,
	sale_rate: float | str | None = None,
):
	for rate in (default_rate, sale_rate):
		if rate is not None and flt(rate) <= 0:
			frappe.throw(_("Enter a price above zero. A price cannot be removed once it is set."))

	variant = frappe.get_doc("Style Attribute Variant", style_attribute_variant)
	variant.check_permission("write")

	return set_variant_prices(
		variant.item_style,
		default_rate=default_rate,
		sale_rate=sale_rate,
		overwrite_existing=1,
		style_attribute_variant_list=[style_attribute_variant],
	)


@frappe.whitelist(methods=["POST"])
def save_all_variant_values(
	item_template: str,
	default_rate: float | str | None = None,
	sale_rate: float | str | None = None,
	weight: float | str | None = None,
	length: float | str | None = None,
	width: float | str | None = None,
	height: float | str | None = None,
):
	frappe.has_permission("Item", doc=item_template, ptype="write", throw=True)
	for rate in (default_rate, sale_rate):
		if rate is not None and flt(rate) <= 0:
			frappe.throw(_("Enter a price above zero. A price cannot be removed once it is set."))
	specs = {
		key: flt(value)
		for key, value in {"weight": weight, "length": length, "width": width, "height": height}.items()
		if value is not None
	}
	if any(value < 0 for value in specs.values()):
		frappe.throw(_("Weight and package size cannot be negative."))

	if default_rate is not None or sale_rate is not None:
		set_variant_prices(
			item_template, default_rate=default_rate, sale_rate=sale_rate, overwrite_existing=1
		)
	if specs:
		save_package_specs(get_size_item_codes(item_template), specs)


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=120, seconds=60, user_based=True)
@retry_on_deadlock
def receive_product_stock(
	style_attribute_variant: str,
	received_quantities: dict | str,
	valuation_rates: dict | str | None = None,
	request_key: str | None = None,
):
	"""Take stock in against one option - a submitted Material Receipt into the shop warehouse."""
	variant = frappe.get_doc("Style Attribute Variant", style_attribute_variant)
	return run_once_per_request_key(
		"catalog.receive_stock",
		request_key,
		[variant.name, *stock_receipt_payload(received_quantities, valuation_rates)],
		lambda: {"stock_entry": variant.book_stock_receipt(received_quantities, valuation_rates)},
	)


@frappe.whitelist(methods=["POST"])
def set_product_published(item_template: str, publish: int | str):
	"""Publish or unpublish every option of a product in one go.

	Options that are not ready are skipped rather than failing the whole request, and come back named.
	"""
	result, went_live = save_product_published(item_template, publish)
	if went_live:
		telemetry.capture("product_published")
	return result
