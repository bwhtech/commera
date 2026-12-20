# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils import create_batch
from frappe.utils.data import cstr, flt
from frappe.utils.nestedset import get_root_of

from commera.data.product_taxonomy import CATEGORY_PREFIX
from commera.product_options import (
	OPTION_ROW_FIELDS,
	OPTION_VALUES_FIELD,
	VARIANT_OPTION_VALUE,
	get_product_name,
	get_size_label,
)
from commera.utils import IN_CLAUSE_CHUNK_SIZE

STORE_COLLECTIONS = "Store Collections"


def get_category(category: str) -> str:
	category = cstr(category).strip()
	if category.startswith(CATEGORY_PREFIX):
		from commera.category_tree import add_taxonomy_item_groups

		return add_taxonomy_item_groups(category.removeprefix(CATEGORY_PREFIX))
	if not frappe.db.exists("Item Group", category):
		frappe.throw(_("Category {0} does not exist.").format(category))
	if category in (get_root_of("Item Group"), STORE_COLLECTIONS):
		frappe.throw(_("{0} holds other categories, so products cannot be filed under it.").format(category))
	return category


def get_variant_names(item_templates: list) -> list[str]:
	"""Every Style Attribute Variant of a set of products, in two queries."""
	if not item_templates:
		return []

	configurators = frappe.get_all(
		"Style Attribute Configurator", filters={"item_template": ["in", item_templates]}, pluck="name"
	)
	if not configurators:
		return []
	return frappe.get_all(
		"Style Attribute Variant", filters={"configurator": ["in", configurators]}, pluck="name"
	)


def get_ecommerce_stock(item_codes) -> dict[str, float]:
	if not item_codes:
		return {}

	warehouse = frappe.get_cached_value("Commera Settings", "Commera Settings", "ecommerce_warehouse")
	if not warehouse:
		# ponytail: stock reads as zero until the warehouse is set, revisit if multi-warehouse lands
		return {}

	stock = {}
	for chunk in create_batch(list(item_codes), IN_CLAUSE_CHUNK_SIZE):
		rows = frappe.get_all(
			"Bin",
			filters={"item_code": ["in", chunk], "warehouse": warehouse},
			fields=["item_code", "actual_qty"],
		)
		for row in rows:
			stock[cstr(row.item_code)] = flt(row.actual_qty)
	return stock


def sync_variant_options(
	configurator: str,
	item_template: str | int,
	attributes: list,
	wanted: dict,
	item_code_by_key: dict,
	created_codes: set,
	*,
	on_progress=None,
	commit_chunk_size: int = 0,
) -> list[str]:
	rows_by_page = get_page_rows(attributes, wanted, item_code_by_key)
	option_rows_by_page = get_page_option_rows(attributes, wanted, item_code_by_key)
	variants = frappe.get_all(
		"Style Attribute Variant",
		filters={"configurator": configurator},
		fields=["name", "attribute_value"],
	)
	variant_names = [row.name for row in variants]
	current_by_variant = get_current_size_rows(variant_names)
	current_options_by_variant = get_current_option_rows(variant_names)

	updates = []
	pages_with_new_variants = []
	for variant in variants:
		page_key = cstr(variant.attribute_value).casefold()
		_value, listed = rows_by_page.pop(page_key, (None, []))
		option_rows = option_rows_by_page.get(page_key, [])
		if any(item_code in created_codes for _label, item_code in listed):
			pages_with_new_variants.append(variant.name)
		if listed == current_by_variant.get(
			variant.name, []
		) and option_rows == current_options_by_variant.get(variant.name, []):
			continue
		updates.append((variant.name, listed, option_rows))

	new_pages = list(rows_by_page.values())
	total_pages = len(updates) + len(new_pages)
	done_pages = 0

	for variant_name, listed, option_rows in updates:
		save_variant_rows(variant_name, listed, option_rows)
		done_pages += 1
		if commit_chunk_size and (done_pages % commit_chunk_size == 0 or done_pages == total_pages):
			# nosemgrep: frappe-manual-commit  # job only — flush page updates before emitting progress
			frappe.db.commit()
			if on_progress:
				on_progress(done_pages, total_pages)

	title = frappe.db.get_value("Item", item_template, "item_name") or item_template
	for value, listed in new_pages:
		page = frappe.get_doc(
			{
				"doctype": "Style Attribute Variant",
				"display_name": get_product_name(title, value),
				"configurator": configurator,
				"attribute_value": value,
				"attribute_name": value,
				"is_published": 0,
				"sizes": [{"size": label, "item_code": item_code} for label, item_code in listed],
				OPTION_VALUES_FIELD: [
					dict(zip(OPTION_ROW_FIELDS, row, strict=True))
					for row in option_rows_by_page.get(cstr(value).casefold(), [])
				],
			}
		).insert()
		pages_with_new_variants.append(page.name)
		done_pages += 1
		if commit_chunk_size and (done_pages % commit_chunk_size == 0 or done_pages == total_pages):
			# nosemgrep: frappe-manual-commit  # job only — flush new pages before emitting progress
			frappe.db.commit()
			if on_progress:
				on_progress(done_pages, total_pages)

	if total_pages == 0 and on_progress:
		on_progress(0, 0)

	return pages_with_new_variants


def get_combination_key(values) -> tuple:
	return tuple(cstr(value).casefold() for value in values)


def get_page_option_rows(attributes: list, wanted: dict, item_code_by_key: dict) -> dict:
	rows_by_page = {}
	for key, values in wanted.items():
		rows_by_page.setdefault(cstr(values[0]).casefold(), []).extend(
			(item_code_by_key[key], attribute, value, position)
			for position, (attribute, value) in enumerate(
				zip(attributes[1:], values[1:], strict=True), start=2
			)
		)
	return rows_by_page


def get_page_rows(attributes: list, wanted: dict, item_code_by_key: dict) -> dict:
	ranks = get_value_ranks(attributes[1:])
	rows_by_page = {cstr(values[0]).casefold(): (values[0], []) for values in wanted.values()}
	for values in sorted(
		wanted.values(),
		key=lambda values: [
			rank.get(cstr(value).casefold(), len(rank)) for rank, value in zip(ranks, values[1:], strict=True)
		],
	):
		rows_by_page[cstr(values[0]).casefold()][1].append(
			(get_size_label(list(values[1:])), item_code_by_key[get_combination_key(values)])
		)
	return rows_by_page


def get_value_ranks(attributes: list) -> list:
	rows = frappe.get_all(
		"Item Attribute Value",
		filters={"parent": ["in", attributes]},
		fields=["parent", "attribute_value"],
		order_by="idx asc",
	)
	ranks = {attribute: {} for attribute in attributes}
	for row in rows:
		rank = ranks[row.parent]
		rank.setdefault(cstr(row.attribute_value).casefold(), len(rank))
	return [ranks[attribute] for attribute in attributes]


def get_current_size_rows(variant_names: list[str]) -> dict[str, list[tuple[str, str]]]:
	if not variant_names:
		return {}
	current_by_variant = {}
	for chunk in create_batch(variant_names, IN_CLAUSE_CHUNK_SIZE):
		for row in frappe.get_all(
			"Color Size Item",
			filters={"parenttype": "Style Attribute Variant", "parent": ["in", chunk]},
			fields=["parent", "size", "item_code"],
			order_by="idx asc",
		):
			current_by_variant.setdefault(row.parent, []).append((row.size, row.item_code))
	return current_by_variant


def get_current_option_rows(variant_names: list[str]) -> dict[str, list[tuple]]:
	if not variant_names:
		return {}
	current_options_by_variant = {}
	for chunk in create_batch(variant_names, IN_CLAUSE_CHUNK_SIZE):
		for row in frappe.get_all(
			VARIANT_OPTION_VALUE,
			filters={"parenttype": "Style Attribute Variant", "parent": ["in", chunk]},
			fields=["parent", *OPTION_ROW_FIELDS],
			order_by="idx asc",
		):
			current_options_by_variant.setdefault(row.parent, []).append(
				tuple(row[field] for field in OPTION_ROW_FIELDS)
			)
	return current_options_by_variant


def save_variant_rows(variant_name: str, listed: list, option_rows: list) -> None:
	variant_doc = frappe.get_doc("Style Attribute Variant", variant_name)
	variant_doc.sizes = []
	for label, item_code in listed:
		variant_doc.append("sizes", {"size": label, "item_code": item_code})
	variant_doc.set(
		OPTION_VALUES_FIELD, [dict(zip(OPTION_ROW_FIELDS, row, strict=True)) for row in option_rows]
	)
	variant_doc.save()
