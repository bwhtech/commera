# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt


import frappe

from commera.commera_ecommerce.doctype.commera_menu.commera_menu import (
	FOOTER,
	HEADER,
	MENU_DOCTYPE,
	SLOT_FIELDS,
	THEME_SETTINGS,
	create_entry,
	create_menu,
	delete_subtree,
	get_entry_count,
	get_sibling_names,
)
from commera.commera_ecommerce.doctype.commera_menu.menu_links import (
	clear_menu_tree_cache,
	get_item_groups_by_entry,
)
from commera.localization.content import DOCTYPE as TRANSLATION_DOCTYPE
from commera.localization.content import register

MAIN_MENU = "Main menu"
FOOTER_MENU = "Footer"
CATEGORY = "Commera Collection"
SECTION = "Footer Section Config"
LINK = "Footer Link"
STARTER_FOOTER_COLUMNS = {
	"Shop": (("All products", "/products"),),
	"Account": (("My account", "/account/profile"), ("Orders", "/account/orders")),
}


def add_default_menus(replace=False):
	header = get_or_create_menu(MAIN_MENU, HEADER)
	footer = get_or_create_menu(FOOTER_MENU, FOOTER)

	if replace:
		remove_entries(header)
		remove_entries(footer)
	if not get_entry_count(header):
		copy_category_menu(header)
	if not get_entry_count(footer):
		copy_footer_sections(footer)

	set_empty_slots({HEADER: header, FOOTER: footer})
	clear_menu_tree_cache()


def seed_footer_when_empty():
	footer = get_or_create_menu(FOOTER_MENU, FOOTER)
	if get_entry_count(footer):
		return

	for title, links in STARTER_FOOTER_COLUMNS.items():
		column = create_entry(footer, title)
		for label, link_url in links:
			create_entry(column.name, label, "URL", link_url)


def get_or_create_menu(title, menu_type):
	existing = frappe.get_all(
		MENU_DOCTYPE,
		filters={"title": title, "menu_type": menu_type, "parent_commera_menu": ("is", "not set")},
		pluck="name",
		limit=1,
	)
	return existing[0] if existing else create_menu(title, menu_type).name


def remove_entries(menu):
	for entry in get_sibling_names(menu):
		delete_subtree(entry)


LEGACY_MENU_COLUMNS = (
	"name",
	"display_name",
	"category_name",
	"parent_commera_collection",
	"enabled",
	"display_order",
	"link_type",
	"link_brand",
	"link_url",
	"link_collection",
	"link_product",
	"link_page",
	"icon",
)


def copy_category_menu(menu):
	# Beta.8 and older have no show_in_menu: every category was in the menu.
	if not frappe.db.has_column(CATEGORY, "link_type"):
		return
	copied = {}
	add_category_entries(menu, get_category_menu_tree(), copied, is_top_level=True)
	copy_translations(CATEGORY, "display_name", copied)


def get_category_menu_tree():
	category = frappe.qb.DocType(CATEGORY)
	columns = [column for column in LEGACY_MENU_COLUMNS if frappe.db.has_column(CATEGORY, column)]
	query = frappe.qb.from_(category).select(*(category[column] for column in columns)).orderby(category.lft)
	has_menu_flag = frappe.db.has_column(CATEGORY, "show_in_menu")
	if has_menu_flag:
		query = query.where(category.show_in_menu == 1)
	entries = query.run(as_dict=True)
	item_groups_by_entry = get_item_groups_by_entry([entry.name for entry in entries], CATEGORY)

	nodes = {
		entry.name: {
			"name": entry.name,
			"label": entry.get("display_name") or entry.get("category_name") or entry.name,
			"link_type": entry.get("link_type") or "",
			"item_groups": item_groups_by_entry.get(entry.name, []),
			"brand": entry.get("link_brand") or "",
			"url": entry.get("link_url") or "",
			"collection": entry.get("link_collection") or "",
			"product": entry.get("link_product") or "",
			"page": entry.get("link_page") or "",
			"icon": entry.get("icon") or "",
			"visible": bool(entry.get("enabled", 1)),
			"display_order": entry.get("display_order") or 0,
			"children": [],
		}
		for entry in entries
	}
	roots = []
	for entry in entries:
		if not entry.get("parent_commera_collection"):
			roots.append(nodes[entry.name])
		elif parent := nodes.get(entry.get("parent_commera_collection")):
			parent["children"].append(nodes[entry.name])

	for node in nodes.values():
		node["children"].sort(key=lambda child: (child["display_order"], child["label"]))
	roots.sort(key=lambda node: (node["display_order"], node["label"]))
	if not has_menu_flag:
		link_beta_8_entries(roots)
	return roots


def link_beta_8_entries(roots):
	"""Beta.8 opened a top-level entry on its own link, else its shown branch's groups, else every
	product. move_category_item_groups_into_collections filled each linked child's collection."""
	for root in roots:
		if not get_category_link(root)[0] and not has_shown_item_groups(root):
			root["link_type"], root["url"] = "URL", "/products"
		pending = list(root["children"])
		while pending:
			node = pending.pop()
			if node["link_type"] == "Item Group" and node["item_groups"]:
				node["link_type"], node["collection"] = "Collection", node["name"]
			pending.extend(node["children"])


def has_shown_item_groups(node) -> bool:
	return bool(node["item_groups"]) or any(
		child["visible"] and has_shown_item_groups(child) for child in node["children"]
	)


def add_category_entries(parent, nodes, copied, is_top_level=False):
	for display_order, node in enumerate(nodes, start=1):
		link_type, link_target = get_category_link(node)
		if is_top_level and not link_type:
			link_type, link_target = "Collection", node["name"]

		entry = create_entry(parent, node["label"], link_type, link_target, display_order)
		if not node["visible"]:
			entry.db_set("enabled", 0, update_modified=False)
		if node["icon"]:
			entry.db_set("icon", node["icon"], update_modified=False)
		copied[node["name"]] = entry.name
		add_category_entries(entry.name, node["children"], copied)


def get_category_link(node):
	targets = {
		"Item Group": node["item_groups"],
		"Brand": node["brand"],
		"URL": node["url"],
		"Collection": node["collection"],
		"Product": node["product"],
		"Page": node["page"],
	}
	link_type = node["link_type"]
	if link_type not in targets or not targets[link_type]:
		return "", None
	return link_type, targets[link_type]


def copy_footer_sections(menu):
	settings = frappe.get_doc("Commera Settings")
	rows = sorted(settings.get("footer_sections") or [], key=lambda row: row.section_order or 0)
	section_names = [row.footer_section for row in rows if row.footer_section]
	if not section_names:
		return

	titles = dict(
		frappe.get_all(
			SECTION, filters={"name": ("in", section_names)}, fields=["name", "section_title"], as_list=True
		)
	)
	links_by_section = {}
	for link in frappe.get_all(
		LINK,
		filters={"parenttype": SECTION, "parent": ("in", section_names)},
		fields=["name", "parent", "link_label", "link_url", "link_order", "enabled"],
		order_by="link_order asc, idx asc",
	):
		links_by_section.setdefault(link.parent, []).append(link)

	copied_sections, copied_links = {}, {}
	for display_order, row in enumerate(rows, start=1):
		if row.footer_section not in titles:
			continue
		column = create_entry(
			menu, titles[row.footer_section] or row.footer_section, display_order=display_order
		)
		if not row.enabled:
			column.db_set("enabled", 0, update_modified=False)
		copied_sections[row.footer_section] = column.name

		for link_order, link in enumerate(links_by_section.get(row.footer_section, []), start=1):
			entry = create_entry(
				column.name,
				link.link_label,
				"URL" if link.link_url else "",
				link.link_url,
				link_order,
			)
			if not link.enabled:
				entry.db_set("enabled", 0, update_modified=False)
			copied_links[link.name] = entry.name

	copy_translations(SECTION, "section_title", copied_sections)
	copy_translations(LINK, "link_label", copied_links)


def copy_translations(doctype, field, copied):
	if not copied:
		return
	for translation in frappe.get_all(
		TRANSLATION_DOCTYPE,
		filters={
			"reference_doctype": doctype,
			"reference_name": ("in", list(copied)),
			"reference_field": field,
			"translated_value": ("is", "set"),
		},
		fields=["reference_name", "language", "market", "translated_value"],
	):
		register(
			MENU_DOCTYPE,
			copied[translation.reference_name],
			"title",
			translation.language,
			translation.translated_value,
			translation.market or None,
		)


def set_empty_slots(menus):
	settings = frappe.get_doc(THEME_SETTINGS)
	empty = {menu_type: menu for menu_type, menu in menus.items() if not settings.get(SLOT_FIELDS[menu_type])}
	if not empty:
		return
	for menu_type, menu in empty.items():
		settings.set(SLOT_FIELDS[menu_type], menu)
	settings.save(ignore_permissions=True)
