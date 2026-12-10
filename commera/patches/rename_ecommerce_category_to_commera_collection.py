import frappe
from frappe.model.utils.rename_field import (
	update_property_setters,
	update_reports,
	update_user_settings,
	update_users_report_view_settings,
)

DOCTYPE = "Commera Collection"
PARENT_FIELD = "parent_commera_collection"
LEGACY_PARENT_FIELD = "parent_ecommerce_category"


def execute():
	rename_doctype("Ecommerce Category Item Group", "Commera Collection Item Group")
	rename_doctype("Ecommerce Category", DOCTYPE)
	rename_parent_field()


def rename_doctype(old: str, new: str):
	if not frappe.db.exists("DocType", old) or frappe.db.exists("DocType", new):
		return

	# In developer mode the rename saves every DocType that links here, which re-exports its JSON from
	# the pre-sync schema over the app's files. in_import skips that export.
	in_import = frappe.flags.in_import
	frappe.flags.in_import = True
	try:
		frappe.rename_doc("DocType", old, new, force=True)
	finally:
		frappe.flags.in_import = in_import


def rename_parent_field():
	# Renamed in place, not copied: the nested set keeps its column, values and index.
	if not frappe.db.table_exists(DOCTYPE) or not frappe.db.has_column(DOCTYPE, LEGACY_PARENT_FIELD):
		return
	if frappe.db.has_column(DOCTYPE, PARENT_FIELD):
		return

	frappe.db.rename_column(DOCTYPE, LEGACY_PARENT_FIELD, PARENT_FIELD)
	for update in (
		update_reports,
		update_users_report_view_settings,
		update_property_setters,
		update_user_settings,
	):
		update(DOCTYPE, LEGACY_PARENT_FIELD, PARENT_FIELD)
