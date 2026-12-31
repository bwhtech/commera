import frappe

from commera.patches.grant_commera_admin_translation_rights import grant_rights
from commera.platform.roles import COMMERA_ADMIN

STOCK_RIGHTS = {
	"Delivery Note": ("read", "write", "create", "submit"),
	"Stock Entry": ("read", "write", "create", "submit"),
}


def execute():
	if not frappe.db.exists("Role", COMMERA_ADMIN):
		return
	for doctype, rights in STOCK_RIGHTS.items():
		grant_rights(doctype, rights)
