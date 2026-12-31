import frappe
from frappe.model.rename_doc import rename_doc

from commera.plugins.user import PLUGINS_USER

OLD_PLUGINS_USER = "commera-plugins@commera.local"


def execute():
	if not frappe.db.exists("User", OLD_PLUGINS_USER) or frappe.db.exists("User", PLUGINS_USER):
		return

	rename_doc(
		"User",
		OLD_PLUGINS_USER,
		PLUGINS_USER,
		ignore_permissions=True,
		show_alert=False,
		rebuild_search=False,
	)

	user = frappe.get_doc("User", PLUGINS_USER)
	if user.email != PLUGINS_USER:
		user.email = PLUGINS_USER
		user.flags.ignore_permissions = True
		user.save()
