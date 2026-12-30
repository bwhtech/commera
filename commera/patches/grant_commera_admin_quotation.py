import frappe

from commera.patches.grant_commera_admin_translation_rights import grant_rights
from commera.platform.roles import COMMERA_ADMIN

QUOTATION_RIGHTS = ("read", "write", "create", "submit", "cancel", "amend")


def execute():
	if not frappe.db.exists("Role", COMMERA_ADMIN):
		return
	grant_rights("Quotation", QUOTATION_RIGHTS)
