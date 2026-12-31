from urllib.parse import urlencode

import frappe
from frappe import _

from commera.discovery.seo import apply_title_template, default_seo
from commera.orders.shopper_view.order_detail import build_order_detail_view
from commera.sdk.format import url

no_cache = True


def get_context(context):
	order_id = frappe.form_dict.get("order_id")
	order_key = frappe.form_dict.get("key") or None
	try:
		view = build_order_detail_view(order_id, order_key)
	except frappe.PermissionError:
		return get_unavailable_context(context, order_id)
	context.order_view = view
	context.seo = {
		**default_seo(),
		"title": apply_title_template(_("Order {0}").format(view["short_id"])),
		"noindex": True,
	}
	return context


def get_unavailable_context(context, order_id):
	"""The same page for a replaced link, a wrong key, and an order that does not exist."""
	context.template_suffix = "unavailable"
	context.http_status_code = 403
	context.login_url = None
	if frappe.session.user == "Guest":
		return_to = f"{url('/account/orders/detail')}?{urlencode({'order_id': order_id or ''})}"
		context.login_url = f"{url('/account/login')}?{urlencode({'redirect-to': return_to})}"
	context.seo = {
		**default_seo(),
		"title": apply_title_template(_("This order link no longer works")),
		"noindex": True,
	}
	return context
