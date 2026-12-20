import frappe
from frappe import _
from frappe.utils.data import cint, cstr

from commera.abandoned_checkout.recovery import is_recovery_unsubscribed, verify_unsubscribe_token
from commera.localization import url

no_cache = True


def get_context(context):
	email = cstr(frappe.form_dict.get("email")).strip().lower()
	token = cstr(frappe.form_dict.get("token")).strip()
	valid = verify_unsubscribe_token(email, token)
	context.email = email
	context.token = token
	context.valid = valid
	context.unsubscribed = bool(cint(frappe.form_dict.get("done"))) or (
		valid and is_recovery_unsubscribed(email)
	)
	context.shop_url = url("/")
	context.title = _("Unsubscribe from checkout reminders")
	context.show_breadcrumb = False
