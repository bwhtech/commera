import frappe

from commera.patches.grant_commera_admin_translation_rights import grant_rights
from commera.roles import COMMERA_ADMIN


def execute():
	"""The Inventory dashboard reads Bin with its reader's own permissions."""
	if frappe.db.exists("Role", COMMERA_ADMIN):
		grant_rights("Bin", ("read",))
