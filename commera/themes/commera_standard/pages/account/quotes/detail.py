import frappe
from frappe import _

from commera.b2b.quotes import format_quote_detail, load_buyer_quote


def get_context(context):
	quote_name = (frappe.form_dict.get("id") or "").strip()
	context.title = _("Quote")
	context.quote = None
	context.quote_error = ""
	if not quote_name:
		context.quote_error = _("Quote not found.")
		return
	try:
		quotation, _customer = load_buyer_quote(quote_name)
		detail = format_quote_detail(quotation, for_buyer=True)
		context.quote = detail
		context.title = _("Quote {0}").format(detail["display_id"])
	except frappe.PermissionError:
		context.quote_error = _("You don't have access to this quote.")
	except frappe.DoesNotExistError:
		context.quote_error = _("Quote not found.")
