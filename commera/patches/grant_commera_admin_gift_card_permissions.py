import frappe

from commera.patches.grant_commera_admin_translation_rights import grant_rights
from commera.platform.roles import COMMERA_ADMIN

GIFT_CARD_RIGHTS = {
	"Commera Gift Card": ("read", "write", "create"),
	"Commera Gift Card Transaction": ("read",),
	"Commera Gift Card Hold": ("read", "write", "create"),
	"Commera Gift Card Settings": ("read", "write", "create"),
}


def execute():
	"""Grant Commera Admin gift card permissions on sites that already customized DocPerms."""
	if not frappe.db.exists("Role", COMMERA_ADMIN):
		return
	for doctype, rights in GIFT_CARD_RIGHTS.items():
		# Without Custom DocPerm rows, the DocType JSON grants Commera Admin directly.
		if frappe.db.exists("Custom DocPerm", {"parent": doctype}):
			grant_rights(doctype, rights)
