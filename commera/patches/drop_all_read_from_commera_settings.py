"""Commera Settings no longer grants read to the automatic role All. Delete that Custom DocPerm row, and
go back to the doctype's own rules when the rows left copy them, as drop_commera_custom_docperms does."""

import frappe
from frappe.core.doctype.doctype.doctype import clear_permissions_cache
from frappe.permissions import reset_perms

from commera.patches.drop_commera_custom_docperms import get_rules

DOCTYPE = "Commera Settings"


def execute():
	frappe.db.delete("Custom DocPerm", {"parent": DOCTYPE, "role": "All"})
	if frappe.db.exists("Custom DocPerm", {"parent": DOCTYPE}) and get_rules(
		"Custom DocPerm", DOCTYPE
	) == get_rules("DocPerm", DOCTYPE):
		reset_perms(DOCTYPE)
	clear_permissions_cache(DOCTYPE)
