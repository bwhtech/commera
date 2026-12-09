# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import frappe

from commera.branding import get_brand_assets
from commera.commera_ecommerce.doctype.ecommerce_category.ecommerce_category import get_menu_tree
from commera.localization import Localization, get_pinned_localization, translate
from commera.store_frame import get_shop_details
from commera.utils import IN_CLAUSE_CHUNK_SIZE

ITEM_GROUP_RANGE_CHUNK_SIZE = 100
CATEGORY_DOCTYPE = "Ecommerce Category"
CATEGORY_FIELDS = ["display_name", "description", "meta_title", "meta_description"]


def get_storefront_menu(localization: Localization | None = None):
	"""Request-scoped enabled menu tree in the request language, memoised on `frappe.local`.
	An explicit or pinned `localization` (an editor preview) gets a fresh tree in that language."""
	localization = localization or get_pinned_localization()
	if localization:
		return translate_menu(get_menu_tree(enabled_only=True), localization)
	menu = getattr(frappe.local, "commera_storefront_menu", None)
	if menu is None:
		menu = translate_menu(get_menu_tree(enabled_only=True))
		frappe.local.commera_storefront_menu = menu
	return menu


def translate_menu(menu, localization: Localization | None = None):
	"""Translate every node's label, description and SEO fields in place.
	The menu editor reads the untranslated tree."""
	nodes = list(walk_menu(menu))
	for node, fields in zip(nodes, translate_categories(nodes, localization), strict=True):
		# Old `?category=` links carry the source label, so it must still match.
		node["source_label"] = node["label"]
		node.update(fields)
	return menu


def translate_categories(categories, localization: Localization | None = None):
	"""The `label`, `description`, `meta_title` and `meta_description` of each category, translated.
	`label` is the display name, or the category name when that is blank."""
	# The label stands in for the display name, so a blank one falls back to `_()` of the category name.
	records = [
		{
			"name": category["name"],
			"display_name": category["label"],
			"description": category.get("description"),
			"meta_title": category.get("meta_title"),
			"meta_description": category.get("meta_description"),
		}
		for category in categories
	]
	return [
		{
			"label": fields["display_name"].value,
			"description": fields["description"].value,
			"meta_title": fields["meta_title"].value,
			"meta_description": fields["meta_description"].value,
		}
		for fields in translate(records, CATEGORY_FIELDS, localization, CATEGORY_DOCTYPE)
	]


def find_menu_root(menu, category):
	"""Locate the tab a `?category=` value names: its route slug, entry name or source label.
	The shown label changes with the language, so links must not depend on it."""
	for node in menu:
		if category in (node["route_slug"], node["name"], node.get("source_label", node["label"])):
			return node
	return None


def get_collection_node(name):
	"""A collection outside the menu, shaped like a menu tab for the listing page."""
	category = frappe.db.get_value(
		CATEGORY_DOCTYPE,
		name,
		["name", "category_name", "display_name", "route_slug", "og_image", "noindex", *CATEGORY_FIELDS[1:]],
		as_dict=True,
	)
	category.label = category.display_name or category.category_name
	node = {**category, "children": [], "item_groups": []}
	node.update(translate_categories([node])[0])
	return node


def get_category_item_groups(node):
	"""Every item group a menu entry covers: its subtree's links plus their Item Group descendants.

	The listing grid and the publish cascade share this, so a tab shows exactly what publishing it reaches.
	"""
	return get_item_groups_with_descendants(get_subtree_item_groups(node))


def build_facet_node(node):
	"""One sidebar facet, or None when the entry can never filter the listing."""
	children = build_facet_nodes(node["children"])
	# A URL or Brand entry links no item group: its facet would filter on the empty string.
	if not node["item_groups"] and not children:
		return None
	from commera.product_collections import get_subcategory_handles

	return {
		"handles": get_subcategory_handles(node["item_groups"]),
		"display_name": node["label"],
		"children": children,
		"is_leaf": int(not children),
	}


def build_facet_nodes(nodes):
	facets = [build_facet_node(node) for node in nodes]
	return [facet for facet in facets if facet]


def get_category_tree(root_category):
	"""Facet subtree for one menu tab, so the sidebar and the navbar always agree."""
	root = find_menu_root(get_storefront_menu(), root_category)
	facet = build_facet_node(root) if root else None
	if not facet:
		return {
			"name": root_category,
			"display_name": root_category,
			"children": [],
			"is_leaf": 1,
		}
	return facet


def get_category_facets(category):
	"""Sidebar facets for the listing: one tab's columns, or every tab keyed by its label."""
	menu = get_storefront_menu()
	if category:
		root = find_menu_root(menu, category)
		return {root["label"]: build_facet_nodes(root["children"])} if root else {}
	return {root["label"]: build_facet_nodes(root["children"]) for root in menu}


def as_legacy_item_group(node):
	"""Shape one menu entry the way the pre-tree headers read an Item Group row.

	`name` is the `?subcategory=` value, which the listing filter reads as a comma-separated list of handles.
	"""
	from commera.product_collections import get_subcategory_handles

	return frappe._dict(
		name=",".join(get_subcategory_handles(node["item_groups"])) or node["name"],
		display_name=node["label"],
	)


def build_legacy_navigation(menu):
	"""The pre-tree `navigation_categories` shape, now fed by the menu tree."""
	navigation_categories = []
	for root in menu:
		child_category_sections = []
		has_mega_menu = False
		for child in root["children"]:
			grandchild_item_groups = [as_legacy_item_group(grandchild) for grandchild in child["children"]]
			child_category_sections.append(
				frappe._dict(
					child_item_group=as_legacy_item_group(child),
					grandchild_item_groups=grandchild_item_groups,
				)
			)
			if grandchild_item_groups:
				has_mega_menu = True

		navigation_categories.append(
			frappe._dict(
				category=frappe._dict(
					name=root["name"],
					display_name=root["label"],
					route_slug=root["route_slug"],
					href=root["href"],
				),
				child_category_sections=child_category_sections,
				child_item_groups=[as_legacy_item_group(child) for child in root["children"]],
				has_mega_menu=has_mega_menu,
			)
		)
	return navigation_categories


def get_featured_brands(menu):
	"""Brands the menu links to, deduped across the tree and ordered by first appearance."""
	brands = []
	pending = list(reversed(menu))
	while pending:
		node = pending.pop()
		if node["link_type"] == "Brand" and node["brand"] and node["brand"] not in brands:
			brands.append(node["brand"])
		pending.extend(reversed(node["children"]))
	return [frappe._dict(name=brand) for brand in brands]


def get_header_data(localization: Localization | None = None):
	"""The header's settings, store name and menu, in the request language or in `localization`."""
	settings = frappe.get_cached_doc("Commera Settings", "Commera Settings")
	menu = get_storefront_menu(localization)

	return frappe._dict(
		settings=settings,
		store_name=get_shop_details(localization).name or "Commera",
		brand_logo=get_brand_assets().logo,
		navigation_menu=menu,
		navigation_categories=build_legacy_navigation(menu),
		featured_brands=get_featured_brands(menu),
		has_social_links=bool(
			settings.facebook_url
			or settings.twitter_url
			or settings.instagram_url
			or settings.tiktok_url
			or settings.snapchat_url
		),
	)


def get_subtree_item_groups(node):
	item_groups = []
	pending = [node]
	while pending:
		current = pending.pop()
		item_groups.extend(current["item_groups"])
		pending.extend(current["children"])
	return list(dict.fromkeys(item_groups))


def get_item_groups_with_descendants(item_groups):
	if not item_groups:
		return []

	bands = []
	for offset in range(0, len(item_groups), IN_CLAUSE_CHUNK_SIZE):
		chunk = item_groups[offset : offset + IN_CLAUSE_CHUNK_SIZE]
		bands.extend(frappe.get_all("Item Group", filters={"name": ["in", chunk]}, fields=["lft", "rgt"]))

	item_group = frappe.qb.DocType("Item Group")
	expanded = list(item_groups)
	for offset in range(0, len(bands), ITEM_GROUP_RANGE_CHUNK_SIZE):
		within_any_band = None
		for band in bands[offset : offset + ITEM_GROUP_RANGE_CHUNK_SIZE]:
			within_band = (item_group.lft >= band.lft) & (item_group.rgt <= band.rgt)
			within_any_band = within_band if within_any_band is None else (within_any_band | within_band)

		expanded.extend(
			row.name
			for row in frappe.qb.from_(item_group)
			.select(item_group.name)
			.where(within_any_band)
			.orderby(item_group.lft)
			.run(as_dict=True)
		)

	return list(dict.fromkeys(expanded))


def walk_menu(menu):
	pending = list(reversed(menu))
	while pending:
		node = pending.pop()
		yield node
		pending.extend(reversed(node["children"]))
