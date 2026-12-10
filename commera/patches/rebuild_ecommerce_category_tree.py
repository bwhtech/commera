import frappe
from frappe.utils.nestedset import rebuild_tree


def execute():
	"""Seat pre-tree Commera Collection rows in the nested set.

	`bench migrate` adds lft/rgt but never populates them, so pre-tree rows sit at 0/0 and overlap new inserts.
	"""
	if not frappe.get_meta("Commera Collection").is_tree:
		return
	if not frappe.db.exists("Commera Collection", {"rgt": 0}):
		return

	rebuild_tree("Commera Collection")
