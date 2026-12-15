import frappe

from commera.commera_ecommerce.doctype.commera_menu.menu_links import (
	ITEM_GROUP_LINK_DOCTYPE,
	clear_menu_tree_cache,
	get_item_groups_by_entry,
)

CATEGORY = "Commera Collection"


def execute():
	# The flat DocType drops these fields before post_model_sync runs, so only the table still has them.
	if not frappe.db.has_column(CATEGORY, "link_type"):
		return

	entries = frappe.get_all(
		CATEGORY, filters={"link_type": "Item Group"}, fields=["name", "item_group"], order_by="lft asc"
	)
	if not entries:
		return

	item_groups_by_entry = get_item_groups_by_entry([entry.name for entry in entries], CATEGORY)
	collection_by_item_group = get_collection_by_item_group()

	converted = []
	for entry in entries:
		item_groups = item_groups_by_entry.get(entry.name, [])
		if len(item_groups) != 1:
			continue
		item_group = item_groups[0]
		collection = (
			entry.name if entry.item_group == item_group else collection_by_item_group.get(item_group)
		)
		if not collection:
			continue

		frappe.db.set_value(
			CATEGORY,
			entry.name,
			{"link_type": "Collection", "link_collection": collection},
			update_modified=False,
		)
		converted.append(entry.name)

	if not converted:
		return

	link = frappe.qb.DocType(ITEM_GROUP_LINK_DOCTYPE)
	frappe.qb.from_(link).delete().where((link.parenttype == CATEGORY) & link.parent.isin(converted)).run()
	frappe.clear_document_cache(CATEGORY)
	clear_menu_tree_cache()


def get_collection_by_item_group():
	collection_by_item_group = {}
	for row in frappe.get_all(
		CATEGORY,
		filters={"item_group": ["is", "set"]},
		fields=["name", "item_group"],
		order_by="show_in_menu asc, lft asc",
	):
		collection_by_item_group.setdefault(row.item_group, row.name)
	return collection_by_item_group
