import frappe
from frappe import _
from frappe.utils.data import cstr

from commera.b2b.quotes import get_buyer_quote
from commera.seo import apply_title_template, default_seo

no_cache = True


def get_context(context):
	quote_id = cstr(frappe.form_dict.get("id")).strip()
	if not quote_id:
		raise frappe.PageDoesNotExistError
	try:
		context.quote = get_buyer_quote(quote_id)
	except frappe.PermissionError as exc:
		raise frappe.PageDoesNotExistError from exc
	context.seo = {**default_seo(), "title": apply_title_template(context.quote["name"]), "noindex": True}
	return context
