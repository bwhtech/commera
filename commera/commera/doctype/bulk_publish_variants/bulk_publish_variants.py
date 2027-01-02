# Copyright (c) 2025, company@bwhstudios.com and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document
from frappe.query_builder import DocType
from frappe.utils import cint

from commera.catalog.publish import (
	PRODUCT_DOCTYPE,
	get_variants_to_publish,
	get_writable_variants,
	publish_variants,
	save_publish_state,
)
from commera.commera.doctype.commera_settings.editor_input import parse_list


@frappe.whitelist(methods=["POST"])
def set_variants_published(publish: int | str, names: list | str):
	"""Publish or unpublish exactly the variants named: `bulk_toggle_publish` ANDs this Single's stored
	filter fields in, which would silently shrink an explicit selection."""
	frappe.has_permission(PRODUCT_DOCTYPE, "write", throw=True)

	names = parse_list(names)
	if not names:
		return {"updated_count": 0}
	for name in names:
		frappe.has_permission(PRODUCT_DOCTYPE, "write", doc=name, throw=True)

	return {"updated_count": len(publish_variants(cint(publish), names=names))}


class BulkPublishVariants(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		brand: DF.Link | None
		dcs: DF.Data | None
		item_code: DF.Data | None
		season_code: DF.Data | None
		vendor_code: DF.Data | None
	# end: auto-generated types

	@frappe.whitelist(methods=["POST"])
	def bulk_toggle_publish(
		self,
		publish: bool = True,
		style_attribute_variant_list: list[str] | None = None,
	):
		frappe.has_permission(PRODUCT_DOCTYPE, "write", throw=True)
		# The form posts "0" or "false" as text, and a non-empty string is truthy.
		publish = (
			int(publish.strip().lower() not in ("0", "false", ""))
			if isinstance(publish, str)
			else cint(publish)
		)

		style_attribute_variant = DocType(PRODUCT_DOCTYPE)
		color_size_item = DocType("Color Size Item")
		child_item = DocType("Item").as_("child_item")
		style_item = DocType("Item").as_("style_item")
		item_attr = DocType("Item Variant Attribute")

		query = (
			frappe.qb.from_(style_attribute_variant)
			.left_join(color_size_item)
			.on(color_size_item.parent == style_attribute_variant.name)
			.left_join(child_item)
			.on(child_item.name == color_size_item.item_code)
			.left_join(style_item)
			.on(style_item.name == style_attribute_variant.item_style)
			.left_join(item_attr)
			.on(item_attr.parent == child_item.name)
		)
		if style_attribute_variant_list:
			query = query.where(style_attribute_variant.name.isin(style_attribute_variant_list))
		if self.vendor_code:
			query = query.where(
				(style_item.custom_vendor_code == self.vendor_code)
				| (child_item.custom_vendor_code == self.vendor_code)
			)
		if self.dcs:
			query = query.where((style_item.custom_dcs == self.dcs) | (child_item.custom_dcs == self.dcs))
		if self.brand:
			query = query.where((style_item.brand == self.brand) | (child_item.brand == self.brand))
		if self.item_code:
			query = query.where((style_item.name == self.item_code) | (child_item.name == self.item_code))
		if self.season_code:
			query = query.where(
				(item_attr.attribute == "Season") & (item_attr.attribute_value == self.season_code)
			)

		query = query.select(style_attribute_variant.name)
		query = query.distinct()
		matched_names = get_writable_variants([row["name"] for row in query.run(as_dict=True)])
		changed_names = publish_variants(publish, names=matched_names) if matched_names else []

		return {"updated_count": len(changed_names), "total_matched": len(matched_names)}
