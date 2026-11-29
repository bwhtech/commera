"""What a store keeps out of search engines, read live so agent reads leave the shopper index as it is."""

import frappe


def noindex_names(doctype: str) -> list[str]:
	return frappe.get_all(doctype, filters={"noindex": 1}, pluck="name")


def indexable_product_names() -> list[str]:
	return frappe.get_all("Style Attribute Variant", filters={"is_published": 1, "noindex": 0}, pluck="name")
