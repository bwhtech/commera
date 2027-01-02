import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

from commera.commera.customizations import CUSTOM_FIELDS


def execute():
	"""Customers whose history shows a removed portal user: only staff add portal users to them from now on."""
	create_custom_fields({"Customer": CUSTOM_FIELDS["Customer"]})
	customers = {
		version.docname
		for version in frappe.get_all(
			"Version",
			filters={"ref_doctype": "Customer", "data": ("like", '%"portal_users"%')},
			fields=["docname", "data"],
		)
		if removes_portal_user(version.data)
	}
	for customer in customers:
		frappe.db.set_value(
			"Customer", customer, "commera_staff_manage_portal_users", 1, update_modified=False
		)


def removes_portal_user(version_data: str) -> bool:
	data = frappe.parse_json(version_data) or {}
	removed_rows = data.get("removed") or []
	if any(row and row[0] == "portal_users" for row in removed_rows):
		return True
	changed_rows = data.get("row_changed") or []
	return any(
		row and row[0] == "portal_users" and any(change and change[0] == "user" for change in row[3])
		for row in changed_rows
		if len(row) > 3
	)
