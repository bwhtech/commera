import frappe
from frappe import _

from commera.discovery.seo import apply_title_template, default_seo
from commera.orders.shopper_view.order_detail import build_order_detail_view

no_cache = True


def get_context(context):
	order_id = frappe.form_dict.get("order_id")
	order_key = frappe.form_dict.get("key") or None
	view = build_order_detail_view(order_id, order_key)
	context.order_view = view
	context.seo = {
		**default_seo(),
		"title": apply_title_template(_("Order {0}").format(view["short_id"])),
		"noindex": True,
	}
	return context
