import frappe
from frappe.utils.nestedset import rebuild_tree


def execute():
	if not frappe.get_meta("Commera Collection").is_tree:
		return
	if not frappe.db.exists("Commera Collection", {"rgt": 0}):
		return

	rebuild_tree("Commera Collection")
