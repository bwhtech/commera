import frappe
from frappe import _
from frappe.utils.data import cint, cstr

from commera.b2b.quotes import list_buyer_quotes
from commera.seo import apply_title_template, default_seo

no_cache = True


def get_context(context):
	page = max(cint(frappe.form_dict.get("page")), 1)
	status = cstr(frappe.form_dict.get("status")).strip().lower() or None
	context.quotes_page = list_buyer_quotes(page=page, page_size=20, status=status)
	context.seo = {**default_seo(), "title": apply_title_template(_("Quotes")), "noindex": True}
	return context
