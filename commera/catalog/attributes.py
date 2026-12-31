# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.query_builder.functions import Count
from frappe.utils.data import cstr

from commera.catalog.option_rules import (
	DEFAULT_OPTION_ATTRIBUTE,
	DEFAULT_OPTION_VALUE,
	DEFAULT_SIZE_VALUE,
	SIZE_ATTRIBUTE,
	get_value_usage_counts,
	make_unique_abbreviation,
	size_sort_key,
)
from commera.catalog.product_taxonomy import SUPERSEDED_VALUES
from commera.catalog.swatches import (
	COLOUR_ATTRIBUTE,
	DUPLICATE_COLOUR_ATTRIBUTE,
	ensure_default_swatch,
	get_default_colour,
	get_swatch_map,
)


def read_attribute_values(attribute: str) -> list:
	"""The colours and sizes this store already uses, so the create form suggests instead of retypes."""
	values = frappe.get_all(
		"Item Attribute Value",
		filters={"parent": attribute, "parenttype": "Item Attribute"},
		order_by="idx asc",
		pluck="attribute_value",
	)
	values = sorted(
		(value for value in values if not is_placeholder_value(attribute, value)),
		key=size_sort_key,
	)
	swatches = get_swatch_map(attribute)
	usage = get_value_usage_counts([attribute])

	rows = [
		decorate_value_with_swatch(value, swatches, usage.get((attribute, value), 0))
		for value in get_picker_values(attribute, values, usage)
	]
	if attribute == COLOUR_ATTRIBUTE:
		# A colour added without a swatch (an import, older demo data) still gets its dot from its name.
		for row in rows:
			if not row["color"] and not row["image"]:
				row["color"] = get_default_colour(row["value"])
	return rows


def read_attributes() -> list:
	"""The Attributes screen: every Item Attribute with its values, swatches and a live usage count.
	Three queries however many attributes exist; never per attribute."""
	attribute_names = frappe.get_all(
		"Item Attribute",
		filters={"name": ["!=", DEFAULT_OPTION_ATTRIBUTE]},
		pluck="name",
		order_by="name asc",
	)
	if not attribute_names:
		return []

	value_rows = frappe.get_all(
		"Item Attribute Value",
		filters={"parent": ["in", attribute_names], "parenttype": "Item Attribute"},
		fields=["parent", "attribute_value", "abbr"],
		order_by="parent asc, idx asc",
	)
	values_by_attribute = {}
	for row in value_rows:
		if not is_placeholder_value(row.parent, row.attribute_value):
			values_by_attribute.setdefault(row.parent, []).append(row.attribute_value)

	usage_by_attribute = get_attribute_usage_counts(attribute_names)
	usage_by_value, products_by_value = get_value_usage(attribute_names)
	swatches_by_attribute = get_swatches_for_attributes(attribute_names)

	return [
		{
			"name": name,
			"values": [
				decorate_value_with_swatch(
					value,
					swatches_by_attribute.get(name, {}),
					usage_by_value.get((name, value), 0),
					products_by_value.get((name, value)),
				)
				for value in get_picker_values(name, values_by_attribute.get(name, []), usage_by_value)
			],
			"used_by": usage_by_attribute.get(name, 0),
			"is_colour": name == COLOUR_ATTRIBUTE,
			"is_option": is_option_attribute(name, attribute_names),
		}
		for name in attribute_names
	]


def create_attribute_record(name: str, values: list | str | None = None) -> dict:
	"""A new attribute, with as many starting values as the owner typed, comma separated.
	Abbreviations are always auto-generated here (make_unique_abbreviation), so a collision cannot occur."""
	name = cstr(name).strip()
	if not name:
		frappe.throw(_("Enter an attribute name"))

	attribute = frappe.new_doc("Item Attribute")
	attribute.attribute_name = name

	taken = set()
	seen = set()
	for raw_value in cstr(values or "").split(","):
		value = raw_value.strip()
		if not value or value.casefold() in seen:
			continue
		seen.add(value.casefold())
		abbreviation = make_unique_abbreviation(value, taken)
		taken.add(abbreviation.casefold())
		attribute.append("item_attribute_values", {"attribute_value": value, "abbr": abbreviation})

	attribute.insert()

	for row in attribute.item_attribute_values:
		ensure_default_swatch(attribute.name, row.attribute_value)

	return {"name": attribute.name}


def add_attribute_value_record(attribute: str, value: str, abbreviation: str | None = None) -> dict:
	"""Add one value to an existing attribute. An explicit abbreviation is refused on collision (see
	check_abbreviations_are_distinct); omit it and one is auto-generated, which cannot collide."""
	value = cstr(value).strip()
	if not value:
		frappe.throw(_("Enter a value"))

	attribute_doc = frappe.get_doc("Item Attribute", attribute)
	if any(row.attribute_value.casefold() == value.casefold() for row in attribute_doc.item_attribute_values):
		frappe.throw(_("{0} already has a value called {1}.").format(attribute, value))

	if abbreviation:
		abbreviation = cstr(abbreviation).strip().upper()
		check_abbreviations_are_distinct(attribute_doc, abbreviation)
	else:
		taken = {cstr(row.abbr).casefold() for row in attribute_doc.item_attribute_values}
		abbreviation = make_unique_abbreviation(value, taken)

	attribute_doc.append("item_attribute_values", {"attribute_value": value, "abbr": abbreviation})
	attribute_doc.save()

	ensure_default_swatch(attribute, value)

	swatches = get_swatch_map(attribute)
	return {
		"name": attribute_doc.name,
		"values": [
			decorate_value_with_swatch(row.attribute_value, swatches)
			for row in attribute_doc.item_attribute_values
		],
	}


def save_swatch(attribute: str, value: str, color: str | None = None, image: str | None = None) -> dict:
	"""Give one attribute value a swatch — a colour, an image, or both."""
	value = cstr(value).strip()
	if not value:
		frappe.throw(_("Enter a value"))

	color = cstr(color).strip() or None
	image = cstr(image).strip() or None

	existing = frappe.db.exists("Swatch", {"attribute": attribute, "attribute_value": value})
	swatch = frappe.get_doc("Swatch", existing) if existing else frappe.new_doc("Swatch")
	swatch.attribute = attribute
	swatch.attribute_value = value
	swatch.color = color
	swatch.image = image
	swatch.save(ignore_permissions=True)

	return {"value": value, "color": swatch.color, "image": swatch.image}


def save_missing_swatches(attribute: str, values: list, colors: dict) -> None:
	if not isinstance(colors, dict):
		frappe.throw(_("Options could not be read"))

	color_by_key = {cstr(value).strip().casefold(): color for value, color in colors.items()}
	swatches = get_swatch_map(attribute)
	missing = {
		value: color_by_key[value.casefold()]
		for value in values
		if value not in swatches and color_by_key.get(value.casefold())
	}
	if not missing:
		return

	frappe.has_permission("Item Attribute", doc=attribute, ptype="write", throw=True)
	for value, color in missing.items():
		save_swatch(attribute, value, color)


def rename_attribute_value_record(attribute: str, value: str, new_value: str) -> dict:
	"""Rename one value. Refused once a product uses it: the value text is copied onto every variant,
	and its item code and storefront route are built from the old word and do not move."""
	new_value = cstr(new_value).strip()
	if not new_value:
		frappe.throw(_("Enter a value"))
	if new_value == value:
		return {"value": value}

	used_by = get_value_usage_counts([attribute]).get((attribute, value), 0)
	if used_by:
		if used_by == 1:
			frappe.throw(
				_("{0} is used by 1 product. Renaming it would leave its SKUs and links saying {0}.").format(
					frappe.bold(value)
				)
			)
		frappe.throw(
			_("{0} is used by {1} products. Renaming it would leave their SKUs and links saying {0}.").format(
				frappe.bold(value), used_by
			)
		)

	attribute_doc = frappe.get_doc("Item Attribute", attribute)
	row = next(
		(row for row in attribute_doc.item_attribute_values if row.attribute_value == value),
		None,
	)
	if not row:
		frappe.throw(_("{0} has no value called {1}.").format(attribute, value))
	if any(
		other.attribute_value.casefold() == new_value.casefold()
		for other in attribute_doc.item_attribute_values
		if other.name != row.name
	):
		frappe.throw(_("{0} already has a value called {1}.").format(attribute, new_value))

	row.attribute_value = new_value
	attribute_doc.save()

	existing = frappe.db.exists("Swatch", {"attribute": attribute, "attribute_value": value})
	if existing:
		swatch = frappe.get_doc("Swatch", existing)
		swatch.attribute_value = new_value
		swatch.save()
		frappe.rename_doc("Swatch", existing, f"{attribute}-{new_value}", force=True)

	return {"value": new_value}


def delete_swatch(attribute: str, value: str) -> dict:
	"""Drop the swatch for one value. The value itself stays."""
	existing = frappe.db.exists("Swatch", {"attribute": attribute, "attribute_value": cstr(value).strip()})
	if existing:
		frappe.delete_doc("Swatch", existing)

	return {"value": value, "color": None, "image": None}


def get_picker_values(attribute: str, values: list, usage_by_value: dict) -> list:
	superseded = SUPERSEDED_VALUES.get(attribute)
	if not superseded:
		return values
	value_keys = {cstr(value).casefold() for value in values}
	return [
		value
		for value in values
		if value not in superseded
		or superseded[value].casefold() not in value_keys
		or usage_by_value.get((attribute, value))
	]


def decorate_value_with_swatch(
	value: str, swatches: dict, used_by: int = 0, used_in: list | None = None
) -> dict:
	swatch = swatches.get(value) or {}
	return {
		"value": value,
		"color": swatch.get("color"),
		"image": swatch.get("image"),
		"used_by": used_by,
		"used_in": used_in or [],
	}


def is_placeholder_value(attribute: str, value: str) -> bool:
	"""The hidden value a product with no sizes (One Size) or no options (Standard) sells on. Never offered
	as a pick: chosen next to real sizes it makes a variant the product page then hides."""
	return (attribute, value) in (
		(SIZE_ATTRIBUTE, DEFAULT_SIZE_VALUE),
		(DEFAULT_OPTION_ATTRIBUTE, DEFAULT_OPTION_VALUE),
	)


def is_option_attribute(name: str, attribute_names: list) -> bool:
	"""Whether a product can vary by this attribute. Size is the fixed second axis, the placeholder only
	holds products with no options, and ERPNext's British "Colour" is a second spelling of Color."""
	if name in (SIZE_ATTRIBUTE, DEFAULT_OPTION_ATTRIBUTE):
		return False
	return not (name == DUPLICATE_COLOUR_ATTRIBUTE and COLOUR_ATTRIBUTE in attribute_names)


def get_swatches_for_attributes(attribute_names) -> dict:
	"""Every swatch across the listed attributes in one query, grouped by attribute."""
	rows = frappe.get_all(
		"Swatch",
		filters={"attribute": ["in", attribute_names]},
		fields=["attribute", "attribute_value", "color", "image"],
	)
	grouped = {}
	for row in rows:
		grouped.setdefault(row.attribute, {})[row.attribute_value] = {
			"color": row.color,
			"image": row.image,
		}
	return grouped


def get_attribute_usage_counts(attribute_names) -> dict:
	"""Distinct product templates using each attribute, in one grouped query — not one per attribute."""
	item_variant_attribute = frappe.qb.DocType("Item Variant Attribute")
	item = frappe.qb.DocType("Item")

	rows = (
		frappe.qb.from_(item_variant_attribute)
		.join(item)
		.on(item.name == item_variant_attribute.parent)
		.select(item_variant_attribute.attribute, Count(item.variant_of).distinct().as_("used_by"))
		.where(item_variant_attribute.attribute.isin(attribute_names))
		.where(item.variant_of.isnotnull())
		.groupby(item_variant_attribute.attribute)
	).run(as_dict=True)

	return {row.attribute: row.used_by for row in rows}


def get_value_usage(attribute_names, limit: int = 2):
	item_variant_attribute = frappe.qb.DocType("Item Variant Attribute")
	item = frappe.qb.DocType("Item")
	template = frappe.qb.DocType("Item").as_("template")

	rows = (
		frappe.qb.from_(item_variant_attribute)
		.join(item)
		.on(item.name == item_variant_attribute.parent)
		.join(template)
		.on(template.name == item.variant_of)
		.select(
			item_variant_attribute.attribute,
			item_variant_attribute.attribute_value,
			template.name,
			template.item_name,
		)
		.distinct()
		.where(item_variant_attribute.attribute.isin(attribute_names))
		.orderby(template.item_name)
	).run(as_dict=True)

	usage_by_value, products_by_value = {}, {}
	for row in rows:
		key = (row.attribute, row.attribute_value)
		usage_by_value[key] = usage_by_value.get(key, 0) + 1
		products = products_by_value.setdefault(key, [])
		if len(products) < limit:
			products.append(row.item_name or row.name)
	return usage_by_value, products_by_value


def check_abbreviations_are_distinct(attribute_doc, abbreviation: str, skip_row_name: str | None = None):
	"""Refuse a colliding abbreviation up front: two values sharing one generate the same item code, and the
	variant insert dies with DuplicateEntryError. Case-insensitive, as Item Attribute.validate_duplication is."""
	taken = {
		cstr(row.abbr).casefold() for row in attribute_doc.item_attribute_values if row.name != skip_row_name
	}
	if cstr(abbreviation).casefold() in taken:
		frappe.throw(
			_("Abbreviation {0} is already used by another value on {1}.").format(
				abbreviation, attribute_doc.name
			)
		)
