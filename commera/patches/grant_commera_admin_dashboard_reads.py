import frappe

from commera.patches.grant_commera_admin_translation_rights import grant_rights
from commera.platform.roles import COMMERA_ADMIN


def execute():
	"""The Insights dashboards read these tables with their reader's own permissions."""
	if not frappe.db.exists("Role", COMMERA_ADMIN):
		return
	grant_rights("Bin", ("read",))
	# Without Custom DocPerm rows, the doctype JSON grants this one.
	if frappe.db.exists("Custom DocPerm", {"parent": "Storefront Analytics Event"}):
		grant_rights("Storefront Analytics Event", ("read",))
