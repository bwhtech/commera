# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import frappe
from frappe.utils import cint, cstr
from frappe.utils.nestedset import NestedSet, get_ancestors_of

from commera.commera_ecommerce.doctype.commera_menu.menu_links import (
	add_link_targets,
	clear_unused_link_targets,
	drop_dead_links,
	get_item_groups_by_entry,
	set_hrefs,
)
from commera.localization import Localization, translate

MENU_DOCTYPE = "Commera Menu"
THEME_SETTINGS = "Shop Theme Settings"
HEADER, FOOTER = "Header", "Footer"
# Levels below the menu itself: tab > mega-menu column > link, and column > link in the footer.
MAX_DEPTH = {HEADER: 3, FOOTER: 2}
SLOT_FIELDS = {HEADER: "header_menu", FOOTER: "footer_menu"}
ENTRY_FIELDS = [
	"name",
	"title",
	"parent_commera_menu",
	"enabled",
	"display_order",
	"icon",
	"link_type",
	"link_brand",
	"link_url",
	"link_collection",
	"link_product",
	"link_page",
	"lft",
]


class CommeraMenu(NestedSet):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from commera.commera_ecommerce.doctype.commera_collection_item_group.commera_collection_item_group import (
			CommeraCollectionItemGroup,
		)

		display_order: DF.Int
		enabled: DF.Check
		icon: DF.Data | None
		lft: DF.Int
		link_brand: DF.Link | None
		link_collection: DF.Link | None
		link_item_groups: DF.Table[CommeraCollectionItemGroup]
		link_page: DF.Link | None
		link_product: DF.Link | None
		link_type: DF.Literal["", "Item Group", "Brand", "URL", "Collection", "Product", "Page"]
		link_url: DF.Data | None
		menu_type: DF.Literal["", "Header", "Footer"]
		old_parent: DF.Link | None
		parent_commera_menu: DF.Link | None
		rgt: DF.Int
		title: DF.Data
	# end: auto-generated types

	nsm_parent_field = "parent_commera_menu"

	def validate(self):
		if not self.parent_commera_menu:
			self.validate_menu()
			return

		self.menu_type = None
		clear_unused_link_targets(self)
		self.validate_depth()

	def validate_menu(self):
		if self.menu_type not in MAX_DEPTH:
			frappe.throw(frappe._("Pick whether this is a header or a footer menu."))
		if not self.is_new() and self.has_value_changed("menu_type"):
			self.validate_type_change()
		self.link_type = ""
		clear_unused_link_targets(self)

	def validate_type_change(self):
		validate_menu_not_live(self.name, self.title, self.get_doc_before_save().menu_type)
		levels = get_subtree_height(self.name)
		if levels > MAX_DEPTH[self.menu_type]:
			frappe.throw(
				frappe._(
					"This menu has {0} levels and a {1} menu holds {2}. Move some entries up first."
				).format(levels, frappe._(self.menu_type).lower(), MAX_DEPTH[self.menu_type])
			)

	def validate_depth(self):
		ancestors = get_ancestors_of(MENU_DOCTYPE, self.parent_commera_menu)
		root = ancestors[-1] if ancestors else self.parent_commera_menu
		max_depth = MAX_DEPTH.get(frappe.db.get_value(MENU_DOCTYPE, root, "menu_type"), 0)
		depth = len(ancestors) + 1
		height = 0 if self.is_new() else get_subtree_height(self.name)
		if depth + height > max_depth:
			frappe.throw(
				frappe._("Menus are limited to {0} levels — this move would push '{1}' past that.").format(
					max_depth, self.title
				)
			)


def get_entry_depths(name):
	lft, rgt = frappe.db.get_value(MENU_DOCTYPE, name, ["lft", "rgt"])
	depth_by_name = {name: 0}
	parent_by_name = {}
	for row in frappe.get_all(
		MENU_DOCTYPE,
		filters={"lft": (">", lft), "rgt": ("<", rgt)},
		fields=["name", "parent_commera_menu"],
		order_by="lft asc",
	):
		depth_by_name[row.name] = depth_by_name.get(row.parent_commera_menu, 0) + 1
		parent_by_name[row.name] = row.parent_commera_menu
	return depth_by_name, parent_by_name


def get_subtree_height(name):
	return max(get_entry_depths(name)[0].values())


def get_entries_too_deep(menu, max_depth):
	depth_by_name = get_entry_depths(menu)[0]
	return [name for name, depth in depth_by_name.items() if depth > max_depth]


def move_entries_up(menu, max_depth):
	while get_subtree_height(menu) > max_depth:
		depth_by_name, parent_by_name = get_entry_depths(menu)
		for name, depth in depth_by_name.items():
			if depth != max_depth + 1:
				continue
			entry = frappe.get_doc(MENU_DOCTYPE, name)
			grandparent = parent_by_name[parent_by_name[name]]
			entry.parent_commera_menu = grandparent
			entry.display_order = get_next_order(grandparent)
			entry.save()


def validate_menu_not_live(menu, title, menu_type):
	if frappe.get_cached_doc(THEME_SETTINGS).get(SLOT_FIELDS[menu_type]) == menu:
		frappe.throw(
			frappe._("{0} is shown in your storefront's {1}. Pick another menu there first.").format(
				title, frappe._(menu_type).lower()
			)
		)


def get_entry_count(menu):
	lft, rgt = frappe.db.get_value(MENU_DOCTYPE, menu, ["lft", "rgt"])
	return frappe.db.count(MENU_DOCTYPE, {"lft": (">", lft), "rgt": ("<", rgt)})


def get_menu_root(name):
	"""The menu an entry belongs to; a menu is its own root."""
	ancestors = get_ancestors_of(MENU_DOCTYPE, name)
	return ancestors[-1] if ancestors else name


def fetch_menu_entries(menu, enabled_only=False):
	bounds = frappe.db.get_value(MENU_DOCTYPE, menu, ["lft", "rgt"])
	if not bounds:
		return [], {}

	filters = {"lft": (">", bounds[0]), "rgt": ("<", bounds[1])}
	if enabled_only:
		filters["enabled"] = 1
	entries = frappe.get_all(MENU_DOCTYPE, filters=filters, fields=ENTRY_FIELDS, order_by="lft asc")
	if not entries:
		return [], {}

	item_groups_by_entry = get_item_groups_by_entry([entry.name for entry in entries], MENU_DOCTYPE)
	add_link_targets(entries)
	return [dict(entry) for entry in entries], item_groups_by_entry


def get_menu_tree(menu, enabled_only=False):
	"""The menu's entries as nested nodes, shaped like the category menu the themes already read.
	The storefront read is epoch-cached per menu; hrefs are computed per request for the active language."""
	if not menu:
		return []
	if enabled_only:
		from commera.storefront_cache import get_epoch_cached

		raw_entries, item_groups_by_entry = get_epoch_cached(
			"commera_menu",
			(cstr(menu),),
			("catalog", "shop"),
			lambda: fetch_menu_entries(menu, enabled_only=True),
			ttl=300,
		)
	else:
		raw_entries, item_groups_by_entry = fetch_menu_entries(menu)

	entries = [frappe._dict(entry) for entry in raw_entries]
	nodes = {}
	roots = []
	for entry in entries:
		nodes[entry.name] = build_node(entry, item_groups_by_entry.get(entry.name, []))

	for entry in entries:
		if entry.parent_commera_menu == menu:
			roots.append(nodes[entry.name])
		elif parent := nodes.get(entry.parent_commera_menu):
			# A hidden entry takes its whole branch with it rather than promoting the children.
			parent["children"].append(nodes[entry.name])

	for node in nodes.values():
		node["children"].sort(key=get_sort_key)
	roots.sort(key=get_sort_key)

	for root in roots:
		set_hrefs(root, root["route_slug"])

	return drop_dead_links(roots) if enabled_only else roots


def get_sort_key(node):
	return (node["display_order"] or 0, node["lft"])


def build_node(entry, item_groups):
	return {
		"name": entry.name,
		"label": entry.title,
		# Never blank: a blank parent reads as a category tab, which links to its own listing.
		"parent": entry.parent_commera_menu,
		# A collection entry carries the collection's handle, so `?category=` lookups find it.
		"route_slug": (entry.link_route or "") if entry.link_type == "Collection" else "",
		"link_type": entry.link_type or "",
		"item_groups": item_groups,
		"brand": entry.link_brand or "",
		"url": entry.link_url or "",
		"collection": entry.link_collection or "",
		"product": entry.link_product or "",
		"page": entry.link_page or "",
		"link_label": entry.link_label or "",
		"link_route": entry.link_route or "",
		"link_resolved": bool(entry.link_resolved),
		"icon": entry.icon or "",
		"image": "",
		"description": "",
		"meta_title": "",
		"meta_description": "",
		"og_image": "",
		"noindex": 0,
		"visible": bool(cint(entry.enabled)),
		"display_order": entry.display_order,
		"lft": entry.lft,
		"children": [],
	}


def walk_menu(menu):
	pending = list(reversed(menu))
	while pending:
		node = pending.pop()
		yield node
		pending.extend(reversed(node["children"]))


def translate_menu(menu, localization: Localization | None = None):
	"""Translate every entry's label in place, keeping the source label for old `?category=` links."""
	nodes = list(walk_menu(menu))
	records = [{"name": node["name"], "title": node["label"]} for node in nodes]
	for node, fields in zip(nodes, translate(records, ["title"], localization, MENU_DOCTYPE), strict=True):
		node["source_label"] = node["label"]
		node["label"] = fields["title"].value
	return menu


def get_slot_menu(menu_type):
	"""The menu the theme settings show in the header or footer; an editor preview may swap it."""
	preview_menus = frappe.flags.commera_preview_menus or {}
	if preview_menus.get(menu_type):
		return preview_menus[menu_type]
	return frappe.get_cached_doc(THEME_SETTINGS).get(SLOT_FIELDS[menu_type])


def set_preview_menu(menu_type, menu):
	"""Render `menu` in the `menu_type` slot for this request: the editor previews the menu it edits."""
	if not menu:
		return
	if (
		frappe.db.get_value(
			MENU_DOCTYPE, {"name": menu, "parent_commera_menu": ("is", "not set")}, "menu_type"
		)
		!= menu_type
	):
		frappe.throw(frappe._("Pick a {0} menu.").format(frappe._(menu_type)))
	frappe.flags.commera_preview_menus = {**(frappe.flags.commera_preview_menus or {}), menu_type: menu}


def get_menus():
	settings = frappe.get_cached_doc(THEME_SETTINGS)
	in_use = {settings.get(field) for field in SLOT_FIELDS.values()}
	menus = frappe.get_all(
		MENU_DOCTYPE,
		filters={"parent_commera_menu": ("is", "not set")},
		fields=["name", "title", "menu_type", "lft", "rgt", "modified"],
		order_by="title asc",
	)
	return [
		{
			"name": menu.name,
			"title": menu.title,
			"menu_type": menu.menu_type,
			"entries": (menu.rgt - menu.lft - 1) // 2,
			"in_use": menu.name in in_use,
			"modified": menu.modified,
		}
		for menu in menus
	]


def create_menu(title, menu_type):
	menu = frappe.new_doc(MENU_DOCTYPE)
	menu.title = title
	menu.menu_type = menu_type
	return menu.insert()


def create_entry(parent, title, link_type=None, link_target=None, display_order=None):
	from commera.commera_ecommerce.doctype.commera_settings.navbar.navbar_manager import set_link

	entry = frappe.new_doc(MENU_DOCTYPE)
	entry.title = title
	entry.parent_commera_menu = parent
	entry.display_order = get_next_order(parent) if display_order is None else display_order
	set_link(entry, link_type, link_target)
	return entry.insert()


def get_sibling_names(parent):
	return frappe.get_all(
		MENU_DOCTYPE,
		filters={"parent_commera_menu": parent},
		order_by="display_order asc, lft asc",
		pluck="name",
	)


def get_next_order(parent):
	orders = frappe.get_all(MENU_DOCTYPE, filters={"parent_commera_menu": parent}, pluck="display_order")
	return max([order or 0 for order in orders], default=0) + 1


def delete_subtree(name):
	lft, rgt = frappe.db.get_value(MENU_DOCTYPE, name, ["lft", "rgt"])
	for entry in frappe.get_all(
		MENU_DOCTYPE, filters={"lft": (">=", lft), "rgt": ("<=", rgt)}, order_by="lft desc", pluck="name"
	):
		frappe.delete_doc(MENU_DOCTYPE, entry)
