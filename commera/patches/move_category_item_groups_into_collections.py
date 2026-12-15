import frappe
from frappe.query_builder import DocType

from commera.commera_ecommerce.doctype.commera_menu.menu_links import (
	clear_menu_tree_cache,
	get_item_groups_by_entry,
)
from commera.product_collections import (
	CATEGORY,
	add_collection_products,
	get_route_slug,
	variant_in_collections,
)
from commera.search.build import enqueue_full_rebuild
from commera.shop_data import get_item_groups_with_descendants


def execute():
	"""Beta.8 and older found a category's products through its linked item groups; a flat collection
	lists them. The menu patch that follows keeps the old tree."""
	# Beta.9 added show_in_menu, and add_collection_slugs moves that shape.
	if not frappe.db.has_column(CATEGORY, "link_type") or frappe.db.has_column(CATEGORY, "show_in_menu"):
		return

	categories = get_categories()
	item_groups_by_category = get_collection_item_groups(categories)
	add_collection_products(
		{name: get_products(item_groups) for name, item_groups in item_groups_by_category.items()}
	)
	for category in categories:
		if category.name in item_groups_by_category and not category.route_slug:
			slug = get_route_slug(frappe.scrub(category.category_name or category.name), category.name)
			frappe.db.set_value(CATEGORY, category.name, "route_slug", slug, update_modified=False)
	clear_menu_tree_cache()
	enqueue_full_rebuild(deduplicate=True)


def get_categories():
	category = DocType(CATEGORY)
	return (
		frappe.qb.from_(category)
		.select(
			category.name,
			category.category_name,
			category.parent_commera_collection,
			category.link_type,
			category.route_slug,
		)
		.orderby(category.lft)
	).run(as_dict=True)


def get_collection_item_groups(categories) -> dict[str, list[str]]:
	"""Each Item Group entry keeps its own groups; a top-level entry, as its beta.8 page did, takes its
	whole subtree's."""
	linked = [category.name for category in categories if category.link_type == "Item Group"]
	own = get_item_groups_by_entry(linked, CATEGORY)
	parent_of = {category.name: category.parent_commera_collection for category in categories}

	item_groups = {name: list(groups) for name, groups in own.items()}
	for name, groups in own.items():
		if (root := get_root(name, parent_of)) != name:
			item_groups.setdefault(root, []).extend(groups)
	return {name: list(dict.fromkeys(groups)) for name, groups in item_groups.items()}


def get_root(name, parent_of) -> str:
	seen = {name}
	while (parent := parent_of.get(name)) and parent not in seen:
		seen.add(parent)
		name = parent
	return name


def get_products(item_groups) -> list[str]:
	variant = DocType("Style Attribute Variant")
	return (
		frappe.qb.from_(variant)
		.select(variant.configurator)
		.distinct()
		.where(
			variant.configurator.isnotnull()
			& variant_in_collections(variant, get_item_groups_with_descendants(item_groups))
		)
	).run(pluck=True)
