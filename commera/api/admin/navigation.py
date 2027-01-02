# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import frappe
from frappe.utils import cstr

from commera.platform.list_query import get_readable_criterion

LINK_TARGET_DOCTYPES = (
	"Item Group",
	"Brand",
	"Commera Collection",
	"Style Attribute Configurator",
	"Shop Web Page",
)
LINK_OPTION_LIMIT = 100


@frappe.whitelist()
def get_link_options(doctype: str, search_text: str | None = None):
	"""Options for the link picker on a menu entry."""
	frappe.has_permission("Commera Menu", ptype="read", throw=True)

	if doctype not in LINK_TARGET_DOCTYPES:
		frappe.throw(frappe._("A menu entry cannot link to {0}.").format(doctype))

	frappe.has_permission(doctype, ptype="read", throw=True)

	search_text = cstr(search_text).strip()
	if doctype == "Commera Collection":
		return get_collection_options(search_text)
	if doctype == "Style Attribute Configurator":
		return get_product_options(search_text)

	filters = {}
	if search_text:
		filters["name"] = ("like", f"%{search_text}%")

	records = frappe.get_list(
		doctype, filters=filters, pluck="name", order_by="name asc", limit=LINK_OPTION_LIMIT
	)
	return [{"label": name, "value": name} for name in records]


def get_collection_options(search_text):
	filters = {"enabled": 1}
	if search_text:
		filters["title"] = ("like", f"%{search_text}%")
	return frappe.get_list(
		"Commera Collection",
		filters=filters,
		fields=["title as label", "name as value"],
		order_by="title asc",
		limit=LINK_OPTION_LIMIT,
	)


def get_product_options(search_text):
	configurator = frappe.qb.DocType("Style Attribute Configurator")
	item = frappe.qb.DocType("Item")
	query = (
		frappe.qb.from_(configurator)
		.left_join(item)
		.on(item.name == configurator.item_template)
		.select(configurator.name, item.item_name)
		.where(get_readable_criterion("Style Attribute Configurator", configurator.name))
		.orderby(item.item_name)
		.limit(LINK_OPTION_LIMIT)
	)
	if search_text:
		pattern = f"%{search_text}%"
		query = query.where(item.item_name.like(pattern) | configurator.name.like(pattern))

	return [{"label": row.item_name or row.name, "value": row.name} for row in query.run(as_dict=True)]
