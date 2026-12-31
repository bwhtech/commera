import frappe
from frappe import _
from frappe.utils.data import cint, cstr

from commera.discovery.seo import apply_title_template, default_seo
from commera.orders.shopper_view.order_list import build_order_list_view

no_cache = True


def get_context(context):
	page = max(cint(frappe.form_dict.get("page")), 1)
	status_filter = cstr(frappe.form_dict.get("status") or "all").strip().lower()
	context.orders_view = build_order_list_view(page=page, page_size=10, status_filter=status_filter)
	context.seo = {**default_seo(), "title": apply_title_template(_("Orders")), "noindex": True}
	return context
