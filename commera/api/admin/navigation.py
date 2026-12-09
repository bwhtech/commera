# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import frappe
from frappe.utils import cstr

from commera.commera_ecommerce.doctype.commera_settings.navbar import navbar_manager
from commera.commera_ecommerce.doctype.ecommerce_category.ecommerce_category import (
	MAX_MENU_DEPTH,
)

# Re-exported by reference: frappe.whitelist records the function object, so whitelisting travels with it.
add_node = navbar_manager.add_node
update_node = navbar_manager.update_node
delete_node = navbar_manager.delete_node
delete_all_nodes = navbar_manager.delete_all_nodes
get_delete_preview = navbar_manager.get_delete_preview
get_delete_all_preview = navbar_manager.get_delete_all_preview
move_node = navbar_manager.move_node
import_from_item_group = navbar_manager.import_from_item_group
set_visibility = navbar_manager.set_visibility
get_cascade_products = navbar_manager.get_cascade_products
get_publish_preview = navbar_manager.get_publish_preview
set_published = navbar_manager.set_published


@frappe.whitelist()
def get_editor_data():
	"""The menu editor payload, plus the server's maximum menu depth."""
	frappe.has_permission("Ecommerce Category", "read", throw=True)

	return {
		**navbar_manager.get_menu_editor_data(),
		"max_depth": MAX_MENU_DEPTH,
	}


LINK_TARGET_DOCTYPES = (
	"Item Group",
	"Brand",
	"Ecommerce Category",
	"Style Attribute Configurator",
	"Shop Web Page",
)
LINK_OPTION_LIMIT = 100


@frappe.whitelist()
def get_link_options(doctype: str, search_text: str | None = None):
	"""Options for the link picker on a menu entry."""
	frappe.has_permission("Ecommerce Category", ptype="read", throw=True)

	if doctype not in LINK_TARGET_DOCTYPES:
		frappe.throw(frappe._("A menu entry cannot link to {0}.").format(doctype))

	frappe.has_permission(doctype, ptype="read", throw=True)

	search_text = cstr(search_text).strip()
	if doctype == "Ecommerce Category":
		return get_collection_options(search_text)
	if doctype == "Style Attribute Configurator":
		return get_product_options(search_text)

	filters = {}
	if search_text:
		filters["name"] = ("like", f"%{search_text}%")

	records = frappe.get_all(
		doctype, filters=filters, pluck="name", order_by="name asc", limit=LINK_OPTION_LIMIT
	)
	return [{"label": name, "value": name} for name in records]


def get_collection_options(search_text):
	category = frappe.qb.DocType("Ecommerce Category")
	query = (
		frappe.qb.from_(category)
		.select(category.name, category.display_name, category.category_name)
		.where(
			(category.enabled == 1)
			& (
				(category.show_in_menu == 0)
				| (category.item_group.isnotnull() & (category.item_group != ""))
				| category.parent_ecommerce_category.isnull()
				| (category.parent_ecommerce_category == "")
			)
		)
		.orderby(category.display_name)
		.limit(LINK_OPTION_LIMIT)
	)
	if search_text:
		pattern = f"%{search_text}%"
		query = query.where(category.display_name.like(pattern) | category.category_name.like(pattern))

	return [
		{"label": row.display_name or row.category_name, "value": row.name} for row in query.run(as_dict=True)
	]


def get_product_options(search_text):
	configurator = frappe.qb.DocType("Style Attribute Configurator")
	item = frappe.qb.DocType("Item")
	query = (
		frappe.qb.from_(configurator)
		.left_join(item)
		.on(item.name == configurator.item_template)
		.select(configurator.name, item.item_name)
		.orderby(item.item_name)
		.limit(LINK_OPTION_LIMIT)
	)
	if search_text:
		pattern = f"%{search_text}%"
		query = query.where(item.item_name.like(pattern) | configurator.name.like(pattern))

	return [{"label": row.item_name or row.name, "value": row.name} for row in query.run(as_dict=True)]
