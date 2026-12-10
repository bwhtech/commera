# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import frappe
from frappe.query_builder import Case
from frappe.utils.nestedset import get_root_of

from commera.commera_ecommerce.doctype.commera_settings.editor_input import (
	parse_list,
	require_safe_url,
	require_value,
)
from commera.utils import IN_CLAUSE_CHUNK_SIZE


def apply_order(ordered_names, doctype):
	category = frappe.qb.DocType(doctype)

	for offset in range(0, len(ordered_names), IN_CLAUSE_CHUNK_SIZE):
		chunk = ordered_names[offset : offset + IN_CLAUSE_CHUNK_SIZE]
		display_order = Case()
		for index, name in enumerate(chunk, start=offset + 1):
			display_order = display_order.when(category.name == name, index)

		(
			frappe.qb.update(category)
			.set(category.display_order, display_order)
			.where(category.name.isin(chunk))
			.run()
		)

	if ordered_names:
		frappe.clear_document_cache(doctype)


def set_link(doc, link_type, link_target):
	doc.link_type = link_type or ""
	doc.link_item_groups = []
	doc.link_brand = None
	doc.link_url = None

	if link_type == "Item Group":
		for item_group in parse_list(link_target):
			doc.append("link_item_groups", {"item_group": item_group})
	elif link_type == "Brand":
		doc.link_brand = link_target
	elif link_type == "URL":
		doc.link_url = require_safe_url(link_target, frappe._("URL is required."))
	elif link_type == "Collection":
		doc.link_collection = require_value(link_target, frappe._("Pick a collection."))
	elif link_type == "Product":
		doc.link_product = require_value(link_target, frappe._("Pick a product."))
	elif link_type == "Page":
		doc.link_page = require_value(link_target, frappe._("Pick a page."))
	elif link_type:
		frappe.throw(frappe._("Unsupported link type: {0}").format(link_type))


def get_source_item_groups():
	roots = frappe.get_all(
		"Item Group",
		filters={"parent_item_group": get_root_of("Item Group")},
		fields=["name", "lft", "rgt"],
		order_by="lft asc",
	)
	if not roots:
		return [], []

	item_group_table = frappe.qb.DocType("Item Group")
	within_any_root = None
	for root in roots:
		within_root = (item_group_table.lft >= root.lft) & (item_group_table.rgt <= root.rgt)
		within_any_root = within_root if within_any_root is None else (within_any_root | within_root)

	rows = (
		frappe.qb.from_(item_group_table)
		.select(item_group_table.name, item_group_table.item_group_name, item_group_table.parent_item_group)
		.where(within_any_root)
		.orderby(item_group_table.lft)
		.run(as_dict=True)
	)
	return [root.name for root in roots], rows


def add_item_group_entries(menu):
	"""Copy the Item Group tree into a menu: a one-time copy, never a live mirror."""
	from commera.commera_ecommerce.doctype.commera_menu.commera_menu import HEADER, MAX_DEPTH, create_entry

	root_names, source_groups = get_source_item_groups()
	root_names = set(root_names)
	entry_for_group, level_for_group = {}, {}
	for group in source_groups:
		if group.name in root_names:
			parent, level = menu, 1
		elif group.parent_item_group in entry_for_group:
			parent = entry_for_group[group.parent_item_group]
			level = level_for_group[group.parent_item_group] + 1
		else:
			continue
		if level > MAX_DEPTH[HEADER]:
			continue

		entry = create_entry(parent, group.item_group_name or group.name, "Item Group", [group.name])
		entry_for_group[group.name] = entry.name
		level_for_group[group.name] = level


def seed_menu_when_empty():
	"""Give a store with no menu a header menu copied from its Item Group tree. Install only - never on
	every migrate, or a menu the shop owner emptied on purpose gets refilled."""
	from commera.commera_ecommerce.doctype.commera_menu.commera_menu import HEADER, MENU_DOCTYPE
	from commera.commera_ecommerce.doctype.commera_menu.legacy_menus import MAIN_MENU, get_or_create_menu

	if frappe.db.count(MENU_DOCTYPE):
		return

	add_item_group_entries(get_or_create_menu(MAIN_MENU, HEADER))
