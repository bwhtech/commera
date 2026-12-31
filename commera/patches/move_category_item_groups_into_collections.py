import frappe
from frappe.query_builder import DocType

from commera.catalog.collection_products import (
	CATEGORY,
	add_collection_products,
	get_route_slug,
	variant_in_collections,
)
from commera.commera.doctype.commera_menu.menu_links import (
	clear_menu_tree_cache,
	get_item_groups_by_entry,
)
from commera.search.build import enqueue_full_rebuild
from commera.storefront.shop_data import get_item_groups_with_descendants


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
			category.enabled,
			category.route_slug,
		)
		.orderby(category.lft)
	).run(as_dict=True)


def get_collection_item_groups(categories) -> dict[str, list[str]]:
	"""As beta.8 listed them: an Item Group entry its exact groups, a top-level entry its shown
	branch's groups and their descendants."""
	own = get_item_groups_by_entry([category.name for category in categories], CATEGORY)
	by_name = {category.name: category for category in categories}
	item_groups = {
		category.name: list(dict.fromkeys(own[category.name]))
		for category in categories
		if category.link_type == "Item Group" and own.get(category.name)
	}
	branches = {}
	for name, groups in own.items():
		if root := get_shown_root(name, by_name):
			branches.setdefault(root, []).extend(groups)
	for root, groups in branches.items():
		item_groups[root] = get_item_groups_with_descendants(list(dict.fromkeys(groups)))
	return item_groups


def get_shown_root(name, by_name) -> str | None:
	"""The top-level entry whose page listed this entry, or None when a hidden entry hid it."""
	seen = set()
	while name in by_name and name not in seen and by_name[name].enabled:
		seen.add(name)
		if not (parent := by_name[name].parent_commera_collection):
			return name
		name = parent
	return None


def get_products(item_groups) -> list[str]:
	variant = DocType("Style Attribute Variant")
	return (
		frappe.qb.from_(variant)
		.select(variant.configurator)
		.distinct()
		.where(variant.configurator.isnotnull() & variant_in_collections(variant, item_groups))
	).run(pluck=True)
