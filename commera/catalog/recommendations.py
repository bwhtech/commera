# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import frappe
from frappe.query_builder import DocType

from commera.catalog.collection_products import get_first_collections, variant_in_categories
from commera.catalog.grid import get_product_list


def get_recommended_products(product_variant, limit: int = 8) -> list:
	collection = get_first_collections([product_variant.configurator]).get(product_variant.configurator)
	variant = DocType("Style Attribute Variant")
	query = (
		frappe.qb.from_(variant)
		.select(variant.name)
		.where((variant.is_published == 1) & (variant.configurator != product_variant.configurator))
		.limit(limit)
	)
	if collection:
		query = query.where(variant_in_categories(variant, [collection["name"]]))
	else:
		query = query.where(variant.item_group == product_variant.item_group)
	style_attribute_variants = query.run(pluck=True)
	if not style_attribute_variants:
		return []
	return get_product_list(product_list=style_attribute_variants)
