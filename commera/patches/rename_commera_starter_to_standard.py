import frappe

# The frappe.rename_doc wrapper does not expose ignore_permissions; only the model function does.
from frappe.model.rename_doc import rename_doc


def execute():
	frappe.flags.in_import = True
	try:
		rename_if_pending("DocType", "Commera Starter Settings", "Commera Standard Settings")
		rename_if_pending("Shop Theme", "Commera Starter", "Commera Standard")
	finally:
		frappe.flags.in_import = False


def rename_if_pending(doctype: str, old_name: str, new_name: str) -> bool:
	if not is_pending(doctype, old_name, new_name):
		return False

	rename_doc(
		doctype,
		old_name,
		new_name,
		ignore_permissions=True,
		show_alert=False,
		rebuild_search=False,
	)
	return True


def is_pending(doctype: str, old_name: str, new_name: str) -> bool:
	if not frappe.db.table_exists(doctype):
		return False
	return bool(frappe.db.exists(doctype, old_name)) and not frappe.db.exists(doctype, new_name)
