import frappe
from frappe.query_builder import Criterion, DocType
from frappe.query_builder.functions import Count
from frappe.utils.data import cstr
from pypika.terms import ExistsCriterion, ValueWrapper

from commera.catalog.option_rules import (
	DEFAULT_OPTION_ATTRIBUTE,
	DEFAULT_OPTION_VALUE,
	DEFAULT_SIZE_VALUE,
	MAX_PRODUCT_OPTIONS,
	SIZE_ATTRIBUTE,
	VARIANT_OPTION_VALUE,
	size_sort_key,
	sort_by_size_order,
)

PRODUCT_DOCTYPE = "Style Attribute Variant"
OPTION_PARAM_PREFIX = "option."
HIDDEN_VALUES = (DEFAULT_OPTION_VALUE, DEFAULT_SIZE_VALUE)
SHOPPER_FILTERS = ("options", "colors", "sizes", "brands", "min_price", "max_price", "has_discount")


def get_selected_options(form: dict) -> dict[str, list[str]]:
	selected = {}
	for key in sorted(cstr(key) for key in form):
		attribute = key.removeprefix(OPTION_PARAM_PREFIX)
		values = [value for value in cstr(form[key]).split(",") if value]
		if key.startswith(OPTION_PARAM_PREFIX) and attribute and values:
			selected[attribute] = values
	return dict(list(selected.items())[: MAX_PRODUCT_OPTIONS + 1])


def get_option_params(options: dict[str, list[str]]) -> dict[str, str]:
	return {f"{OPTION_PARAM_PREFIX}{attribute}": ",".join(values) for attribute, values in options.items()}


def sells_options(variant, options: dict[str, list[str]]):
	item = DocType("Color Size Item").as_("optioned_item")
	return ExistsCriterion(
		frappe.qb.from_(item)
		.select(ValueWrapper(1))
		.where((item.parent == variant.name) & (item.parenttype == PRODUCT_DOCTYPE))
		.where(matches_options(variant, item.item_code, options))
	)


def matches_options(variant, item_code, options: dict[str, list[str]]):
	configurator = DocType("Style Attribute Configurator").as_("option_group")
	row = DocType(VARIANT_OPTION_VALUE).as_("selected_option")
	return Criterion.all(
		[
			(
				variant.attribute_value.isin(values)
				& variant.configurator.isin(
					frappe.qb.from_(configurator)
					.select(configurator.name)
					.where(configurator.item_attribute == attribute)
				)
			)
			| ExistsCriterion(
				frappe.qb.from_(row)
				.select(ValueWrapper(1))
				.where((row.parent == variant.name) & (row.item_code == item_code))
				.where((row.attribute == attribute) & row.value.isin(values))
			)
			for attribute, values in options.items()
		]
	)


def get_option_facets(filters: dict) -> list[dict]:
	from commera.search.query import get_matched_products

	selected = filters.get("options") or {}
	product_names = get_matched_products(filters)
	counts = count_options(filters, product_names, selected)
	for attribute in selected:
		others = {name: values for name, values in selected.items() if name != attribute}
		counts[attribute] = count_options(filters, product_names, others).get(attribute, {})
	if has_shopper_filters(filters):
		page_filters = without_shopper_filters(filters)
		page_counts = count_options(page_filters, get_matched_products(page_filters), {})
		for attribute, values in page_counts.items():
			counts[attribute] = keep_empty_values(counts.get(attribute, {}), values)
	return [
		{
			"name": attribute,
			"values": [
				{"value": value, "count": counts[attribute][value]}
				for value in sort_option_values(attribute, counts[attribute])
			],
		}
		for attribute in sorted(counts, key=lambda name: (name != SIZE_ATTRIBUTE, name))
		if counts[attribute]
	]


def sort_option_values(attribute: str, values) -> list[str]:
	return sort_by_size_order(values) if attribute == SIZE_ATTRIBUTE else sorted(values, key=size_sort_key)


def has_shopper_filters(filters: dict) -> bool:
	return any(filters.get(key) for key in SHOPPER_FILTERS)


def without_shopper_filters(filters: dict) -> dict:
	return {key: value for key, value in filters.items() if key not in SHOPPER_FILTERS}


def keep_empty_values(counts: dict[str, int], page_counts: dict[str, int]) -> dict[str, int]:
	return {**dict.fromkeys(page_counts, 0), **counts}


def count_options(
	filters: dict, product_names: list[str] | None, options: dict[str, list[str]]
) -> dict[str, dict[str, int]]:
	from commera.catalog.grid import get_product_base_query

	if product_names == []:
		return {}

	variant = DocType(PRODUCT_DOCTYPE)
	configurator = DocType("Style Attribute Configurator")
	row = DocType(VARIANT_OPTION_VALUE)
	narrowed = {**(filters if product_names is None else {}), "options": options}

	def get_query():
		return get_product_base_query(narrowed, product_names, join_sizes=False, join_item=False)

	grouped_by = (
		get_query()
		.join(configurator)
		.on(configurator.name == variant.configurator)
		.where(configurator.item_attribute != DEFAULT_OPTION_ATTRIBUTE)
		.where(variant.attribute_value.notin(HIDDEN_VALUES))
		.select(configurator.item_attribute.as_("attribute"), variant.attribute_value.as_("value"))
		.select(Count(variant.name).as_("count"))
		.groupby(configurator.item_attribute, variant.attribute_value)
	)
	picked = (
		get_query()
		.join(row)
		.on(row.parent == variant.name)
		.where(row.value.notin(HIDDEN_VALUES))
		.select(row.attribute, row.value, Count(variant.name).distinct().as_("count"))
		.groupby(row.attribute, row.value)
	)
	if options:
		picked = picked.where(matches_options(variant, row.item_code, options))

	counts = {}
	for found in [*grouped_by.run(as_dict=True), *picked.run(as_dict=True)]:
		values = counts.setdefault(found.attribute, {})
		values[found.value] = values.get(found.value, 0) + found.count
	return counts
