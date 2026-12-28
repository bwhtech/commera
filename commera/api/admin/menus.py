# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt


import frappe
from frappe.utils import cint, cstr

from commera import telemetry
from commera.commera_ecommerce.doctype.commera_menu import commera_menu
from commera.commera_ecommerce.doctype.commera_menu.commera_menu import (
	MAX_DEPTH,
	MENU_DOCTYPE,
	SLOT_FIELDS,
	THEME_SETTINGS,
	get_menu_root,
	get_menu_tree,
	get_sibling_names,
)
from commera.commera_ecommerce.doctype.commera_menu.menu_links import clear_menu_tree_cache
from commera.commera_ecommerce.doctype.commera_settings.editor_input import require_value
from commera.commera_ecommerce.doctype.commera_settings.navbar.navbar_manager import apply_order, set_link

TELEMETRY_MENUS = {"Header": "navbar", "Footer": "footer"}


@frappe.whitelist()
@frappe.read_only()
def get_menus():
	frappe.has_permission(MENU_DOCTYPE, "read", throw=True)
	return commera_menu.get_menus()


@frappe.whitelist()
def list_menus(
	tab: str = "all", search: str | None = None, start: int | str = 0, page_length: int | str = 20
):
	frappe.has_permission(MENU_DOCTYPE, "read", throw=True)
	needle = cstr(search).strip().casefold()
	searched = [row for row in commera_menu.get_menus() if needle in row["title"].casefold()]
	tab_counts = {
		menu_type: sum(row["menu_type"] == menu_type for row in searched) for menu_type in MAX_DEPTH
	}
	rows = searched if tab == "all" else [row for row in searched if row["menu_type"] == tab]
	start = cint(start)
	return {
		"menus": rows[start : start + (cint(page_length) or 20)],
		"total": len(rows),
		"tab_counts": tab_counts,
	}


@frappe.whitelist(methods=["POST"])
def create_menu(title: str, menu_type: str):
	frappe.has_permission(MENU_DOCTYPE, "create", throw=True)
	menu = commera_menu.create_menu(require_value(title, frappe._("Name is required.")), menu_type)
	if menu.menu_type == commera_menu.HEADER:
		commera_menu.create_entry(menu.name, frappe._("Main menu"))
	return {"name": menu.name, "title": menu.title, "menu_type": menu.menu_type}


@frappe.whitelist(methods=["POST"])
def set_menu_type(name: str, menu_type: str, move_entries_up: int | str = 0):
	frappe.has_permission(MENU_DOCTYPE, "write", throw=True)
	menu = frappe.get_doc(MENU_DOCTYPE, get_menu(name).name)
	if menu_type not in MAX_DEPTH:
		frappe.throw(frappe._("Pick whether this is a header or a footer menu."))
	if cint(move_entries_up) and menu.menu_type != menu_type:
		commera_menu.validate_menu_not_live(menu.name, menu.title)
		commera_menu.move_entries_up(menu.name, MAX_DEPTH[menu_type])
	menu.menu_type = menu_type
	menu.save()
	clear_menu_tree_cache()
	return {"name": menu.name, "menu_type": menu.menu_type, "max_depth": MAX_DEPTH[menu.menu_type]}


@frappe.whitelist(methods=["POST"])
def rename_menu(name: str, title: str):
	frappe.has_permission(MENU_DOCTYPE, "write", throw=True)
	menu = get_menu(name)
	menu.title = require_value(title, frappe._("Name is required."))
	menu.save()
	clear_menu_tree_cache()
	return {"name": menu.name, "title": menu.title}


@frappe.whitelist()
@frappe.read_only()
def get_type_change_preview(name: str, menu_type: str):
	frappe.has_permission(MENU_DOCTYPE, "read", throw=True)
	menu = get_menu(name)
	if menu_type not in MAX_DEPTH:
		frappe.throw(frappe._("Pick whether this is a header or a footer menu."))
	return {
		"max_depth": MAX_DEPTH[menu_type],
		"entries_to_move": len(commera_menu.get_entries_too_deep(menu.name, MAX_DEPTH[menu_type])),
	}


@frappe.whitelist(methods=["POST"])
def delete_menu(name: str):
	frappe.has_permission(MENU_DOCTYPE, "delete", throw=True)
	menu = get_menu(name)

	settings = frappe.get_cached_doc(THEME_SETTINGS)
	if any(settings.get(field) == menu.name for field in SLOT_FIELDS.values()):
		frappe.throw(
			frappe._(
				"{0} is shown on your storefront. Pick another menu in the theme settings first."
			).format(menu.title)
		)

	commera_menu.delete_subtree(menu.name)
	return commera_menu.get_menus()


@frappe.whitelist()
@frappe.read_only()
def get_editor_data(menu: str):
	return read_editor_data(menu)


def read_editor_data(menu: str) -> dict:
	frappe.has_permission(MENU_DOCTYPE, "read", throw=True)
	menu = get_menu(menu)
	return {
		"name": menu.name,
		"title": menu.title,
		"menu_type": menu.menu_type,
		"max_depth": MAX_DEPTH[menu.menu_type],
		"live": commera_menu.get_slot_menu(menu.menu_type) == menu.name,
		"menu": get_menu_tree(menu.name),
	}


@frappe.whitelist(methods=["POST"])
def add_node(
	menu: str,
	parent: str | None = None,
	display_name: str | None = None,
	link_type: str | None = None,
	link_target: str | list | None = None,
):
	frappe.has_permission(MENU_DOCTYPE, "create", throw=True)
	menu = get_menu(menu).name
	parent = cstr(parent).strip() or menu
	if get_menu_root(parent) != menu:
		frappe.throw(frappe._("That entry is not part of this menu."))

	title = require_value(display_name, frappe._("Display name is required."))
	commera_menu.create_entry(parent, title, link_type, link_target)
	return get_changed_menu(menu)


@frappe.whitelist(methods=["POST"])
def update_node(
	name: str,
	display_name: str | None = None,
	link_type: str | None = None,
	link_target: str | list | None = None,
	icon: str | None = None,
	visible: int | str | None = None,
):
	frappe.has_permission(MENU_DOCTYPE, "write", throw=True)
	entry = get_entry(name)
	if display_name is not None:
		entry.title = require_value(display_name, frappe._("Display name is required."))
	if link_type is not None:
		set_link(entry, link_type, link_target)
	if icon is not None:
		entry.icon = icon
	if visible is not None:
		entry.enabled = cint(visible)
	entry.save()
	return get_changed_menu(get_menu_root(entry.name))


@frappe.whitelist()
@frappe.read_only()
def get_delete_preview(name: str):
	frappe.has_permission(MENU_DOCTYPE, "read", throw=True)
	entry = get_entry(name)
	return {"label": entry.title, "count": commera_menu.get_entry_count(entry.name)}


@frappe.whitelist(methods=["POST"])
def delete_node(name: str):
	frappe.has_permission(MENU_DOCTYPE, "delete", throw=True)
	entry = get_entry(name)
	menu = get_menu_root(entry.name)
	commera_menu.delete_subtree(entry.name)
	return get_changed_menu(menu)


@frappe.whitelist(methods=["POST"])
def move_node(name: str, to_parent: str | None = None, target_index: int | str = 0):
	frappe.has_permission(MENU_DOCTYPE, "write", throw=True)
	entry = get_entry(name)
	menu = get_menu_root(entry.name)
	to_parent = cstr(to_parent).strip() or menu
	if get_menu_root(to_parent) != menu:
		frappe.throw(frappe._("Entries can only move within their own menu."))

	from_parent = entry.parent_commera_menu
	entry.parent_commera_menu = to_parent
	entry.save()

	apply_order(get_sibling_names(from_parent), MENU_DOCTYPE)
	ordered_names = [sibling for sibling in get_sibling_names(to_parent) if sibling != entry.name]
	ordered_names.insert(max(0, min(cint(target_index), len(ordered_names))), entry.name)
	apply_order(ordered_names, MENU_DOCTYPE)
	clear_menu_tree_cache()
	return get_changed_menu(menu)


@frappe.whitelist(methods=["POST"])
def set_visibility(name: str, visible: int | str):
	frappe.has_permission(MENU_DOCTYPE, "write", throw=True)
	entry = get_entry(name)
	entry.enabled = cint(visible)
	entry.save()
	return get_changed_menu(get_menu_root(entry.name))


def get_menu(name):
	menu = frappe.get_doc(MENU_DOCTYPE, name)
	if menu.parent_commera_menu:
		frappe.throw(frappe._("{0} is a menu entry, not a menu.").format(menu.title))
	return menu


def get_entry(name):
	entry = frappe.get_doc(MENU_DOCTYPE, name)
	if not entry.parent_commera_menu:
		frappe.throw(frappe._("{0} is a menu, not a menu entry.").format(entry.title))
	return entry


def get_changed_menu(menu):
	data = read_editor_data(menu)
	telemetry.capture("menu_edited", {"menu": TELEMETRY_MENUS[data["menu_type"]]}, interval="1d")
	return data
