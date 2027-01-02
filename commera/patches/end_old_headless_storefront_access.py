import frappe

from commera.commera.doctype.commera_settings.headless_storefront import get_saved_client, remove_oauth_client
from commera.platform.oauth import SIGN_IN_DOCTYPES


def execute():
	client = get_saved_client()
	if not client:
		return
	settings = frappe.get_single("Commera Settings")
	if settings.headless_storefront_url:
		end_staff_sign_ins(client)
		return
	remove_oauth_client(settings)
	frappe.db.set_single_value("Commera Settings", "headless_oauth_client", None)


def end_staff_sign_ins(client: str):
	"""Only shoppers sign in to a headless storefront."""
	for doctype in SIGN_IN_DOCTYPES:
		users = frappe.get_all(doctype, filters={"client": client}, pluck="user", distinct=True)
		staff = frappe.get_all(
			"User", filters={"name": ["in", users], "user_type": ["!=", "Website User"]}, pluck="name"
		)
		if staff:
			frappe.db.delete(doctype, {"client": client, "user": ["in", staff]})
