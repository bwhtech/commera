import frappe

from commera.patches.grant_commera_admin_translation_rights import grant_rights
from commera.platform.roles import COMMERA_ADMIN

DELIVERY_NOTE_RIGHTS = ("read", "write", "create", "submit", "cancel", "delete")


def execute():
	if not frappe.db.exists("Role", COMMERA_ADMIN):
		return
	grant_rights("Delivery Note", DELIVERY_NOTE_RIGHTS)
