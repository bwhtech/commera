import frappe
from frappe import _
from frappe.utils.data import cstr

from commera.localization import url

no_cache = True


def get_context(context):
	"""Hands a recovery token to a POST form so email link scanners never touch carts or click counts."""
	context.token = cstr(frappe.form_dict.get("token")).strip()
	context.forwarded_params = {
		key: cstr(value) for key, value in frappe.form_dict.items() if key.startswith("utm_") and value
	}
	context.cart_url = url("/cart")
	context.csrf_token = (
		frappe.sessions.get_csrf_token()
		if frappe.session.user != "Guest"
		else cstr(frappe.session.data.get("csrf_token"))
	)
	context.title = _("Restore your cart")
	context.show_breadcrumb = False
