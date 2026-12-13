import frappe
from frappe import _

from commera.b2b.settings import get_b2b_context
from commera.core import get_user_email
from commera.seo import apply_title_template, default_seo

no_cache = True


def get_context(context):
	context.b2b = get_b2b_context()
	context.initial_email = "" if frappe.session.user == "Guest" else get_user_email()
	context.seo = {**default_seo(), "title": apply_title_template(_("Apply for a B2B account")), "noindex": True}
	return context
