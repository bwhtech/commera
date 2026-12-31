import frappe

from commera.catalog.category_tree import get_item_group_index
from commera.catalog.product_taxonomy import get_taxonomy


def execute():
	if not frappe.get_meta("Item Group").has_field("gst_hsn_code"):
		return
	without_code = set(
		frappe.get_all("Item Group", filters={"gst_hsn_code": ["is", "not set"]}, pluck="name")
	)
	categories_by_path = get_taxonomy().categories_by_path
	wanted = {}
	for path, group in get_item_group_index().groups_by_path.items():
		category = categories_by_path.get(path)
		if group.name in without_code and not group.hidden and category and category.hsn_code:
			wanted[group.name] = category.hsn_code
	if not wanted:
		return
	known = set(
		frappe.get_all("GST HSN Code", filters={"name": ["in", list(set(wanted.values()))]}, pluck="name")
	)
	changes = {name: {"gst_hsn_code": code} for name, code in wanted.items() if code in known}
	if changes:
		frappe.db.bulk_update("Item Group", changes, update_modified=False)
