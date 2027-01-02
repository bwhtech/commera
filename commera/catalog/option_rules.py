# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import re

import frappe
from frappe.query_builder.functions import Count
from frappe.utils.data import cint, cstr

MAX_PRODUCT_OPTIONS = 3
OPTION_VALUES_FIELD = "option_values"
VARIANT_OPTION_VALUE = "Variant Option Value"
OPTION_ROW_FIELDS = ("item_code", "attribute", "value", "position")

# Single-item products still need both axes present: checkout and publishing require a Size row.
SIZE_ATTRIBUTE = "Size"
DEFAULT_OPTION_ATTRIBUTE = "Title"
DEFAULT_OPTION_VALUE = "Standard"
DEFAULT_SIZE_VALUE = "One Size"

# Item code and name are 140-character columns; check before ERPNext raises a truncation error.
TITLE_MAX_LENGTH = 140
SIZE_ORDER = ["XS", "S", "M", "L", "XL", "XXL", "XXXL"]


def get_size_label(values: list) -> str:
	return " / ".join(value for value in values if value) or DEFAULT_SIZE_VALUE


def get_variant_options(product_variant) -> dict[str, list[dict]]:
	options_by_item_code = {}
	for row in sorted(product_variant.get(OPTION_VALUES_FIELD) or [], key=lambda row: cint(row.position)):
		options_by_item_code.setdefault(row.item_code, []).append({"name": row.attribute, "value": row.value})
	return options_by_item_code


def get_variant_title(title: str, values: list) -> str:
	shown_values = [
		cstr(value) for value in values if cstr(value) not in ("", DEFAULT_OPTION_VALUE, DEFAULT_SIZE_VALUE)
	]
	name = " - ".join(part for part in (title, *shown_values[:1], " / ".join(shown_values[1:])) if part)
	if len(name) <= TITLE_MAX_LENGTH:
		return name
	suffix = name[len(title) :]
	return (title[: max(TITLE_MAX_LENGTH - len(suffix) - 1, 0)] + "…" + suffix)[:TITLE_MAX_LENGTH]


def names_option(title: str, option: str) -> bool:
	return bool(re.search(rf"(?<!\w){re.escape(option)}(?!\w)", title, re.IGNORECASE))


def get_product_name(title: str, option: str) -> str:
	return title if names_option(title, cstr(option)) else get_variant_title(title, [option])


def size_sort_key(size):
	"""Sort key ranking numeric sizes by value, then known letter sizes by SIZE_ORDER, unknown letters last."""
	try:
		return (0, float(size), "")
	except (TypeError, ValueError):
		size_label = cstr(size).upper()
		rank = SIZE_ORDER.index(size_label) if size_label in SIZE_ORDER else len(SIZE_ORDER)
		return (1, rank, size_label)


def sort_by_size_order(rows, get_size=cstr) -> list:
	attribute_values = frappe.get_all(
		"Item Attribute Value",
		filters={"parent": SIZE_ATTRIBUTE, "parenttype": "Item Attribute"},
		order_by="idx asc",
		pluck="attribute_value",
	)
	attribute_ranks = {cstr(value).casefold(): rank for rank, value in enumerate(attribute_values)}

	def get_sort_key(row):
		size = cstr(get_size(row))
		group, fallback_rank, label = size_sort_key(size)
		is_number = group == 0
		attribute_rank = 0 if is_number else attribute_ranks.get(size.casefold(), len(attribute_ranks))
		return (group, attribute_rank, fallback_rank, label)

	return sorted(rows, key=get_sort_key)


def get_new_product_title_limit(option_attribute: str, options: list) -> int:
	"""A new product also names "<title> <option>" and "<title> - <value>", which must fit in 140 chars."""
	suffixes = [f" {option_attribute}", *(f" - {option}" for option in options)]
	return TITLE_MAX_LENGTH - max(len(suffix) for suffix in suffixes)


def ensure_attribute_exists(attribute_name: str, seed_value: str, abbreviation: str) -> str:
	"""Create a fallback Item Attribute on first use so configurator axes are never empty."""
	if not frappe.db.exists("Item Attribute", attribute_name):
		attribute_doc = frappe.new_doc("Item Attribute")
		attribute_doc.attribute_name = attribute_name
		attribute_doc.append("item_attribute_values", {"attribute_value": seed_value, "abbr": abbreviation})
		attribute_doc.insert()

	return attribute_name


def make_unique_abbreviation(value: str, taken: set, base: str | None = None) -> str:
	base = base or "".join(abbreviate_word(word) for word in cstr(value).split()).upper() or "X"
	if base.casefold() not in taken:
		return base

	suffix = 2
	while f"{base}{suffix}".casefold() in taken:
		suffix += 1
	return f"{base}{suffix}"


def get_value_usage_counts(attribute_names) -> dict[tuple[str, str], int]:
	"""Distinct product templates using each (attribute, value) pair, in one grouped query."""
	if not attribute_names:
		return {}

	item_variant_attribute = frappe.qb.DocType("Item Variant Attribute")
	item = frappe.qb.DocType("Item")

	rows = (
		frappe.qb.from_(item_variant_attribute)
		.join(item)
		.on(item.name == item_variant_attribute.parent)
		.select(
			item_variant_attribute.attribute,
			item_variant_attribute.attribute_value,
			Count(item.variant_of).distinct().as_("used_by"),
		)
		.where(item_variant_attribute.attribute.isin(attribute_names))
		.where(item.variant_of.isnotnull())
		.groupby(item_variant_attribute.attribute, item_variant_attribute.attribute_value)
	).run(as_dict=True)

	return {(row.attribute, row.attribute_value): row.used_by for row in rows}


def get_default_stock_uom() -> str:
	return frappe.db.get_single_value("Stock Settings", "stock_uom") or "Nos"


def abbreviate_word(word: str) -> str:
	characters = [char for char in word if char.isalnum()]
	if any(char.isdigit() for char in characters):
		return "".join(characters)
	return characters[0] if characters else ""
