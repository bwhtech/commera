from urllib.parse import urlencode

import frappe
from frappe import _

from commera import order_access, seo
from commera.sdk import account
from commera.sdk.format import url

no_cache = True


def get_context(context):
	context.no_cache = 1
	context.login_url = None
	order = None
	details = None

	if frappe.session.user == "Guest":
		request = getattr(frappe.local, "request", None)
		return_to = request.full_path.removesuffix("?") if request else url("/account/orders/confirmation")
		context.login_url = f"{url('/account/login')}?{urlencode({'redirect-to': return_to})}"
	else:
		order, details = get_owned_order_summary(frappe.form_dict.get("order_id"))

	context.confirmation_config = {"order": order, "details": details}
	context.seo = seo.build_page_seo({"noindex": 1}, display_name=_("Order confirmed"))
	return context


def get_owned_order_summary(order_id):
	if not order_id or order_access.get_order_access(order_id) != order_access.OWNER_ACCESS:
		return None, None
	raw = account.get_order(order_id)
	order = {
		"name": raw["name"],
		"link": f"{url('/account/orders/detail')}?{urlencode({'order_id': raw['name']})}",
		"grand_total": raw["rounded_total"] or raw["grand_total"],
		"currency": raw["currency"],
	}
	details = {
		"items": [
			{
				"line_id": item["line_id"],
				"image": item["image"],
				"title": item["title"],
				"size": item["size"],
				"qty": item["qty"],
				"amount": item["amount"],
			}
			for item in raw["items"]
		],
		"total": raw["total"],
		"discounts": raw["discounts"],
		"shipping": raw["shipping"],
		"plugin_fees": raw["plugin_fees"],
		"taxes": raw["taxes"],
		"cod_charge": raw["cod_charge"],
		"rounding_adjustment": raw["rounding_adjustment"],
		"payment_mode": raw["payment_mode"],
		"payment_state": raw.get("payment_state"),
		"payment_receipt": raw.get("payment_receipt"),
		"payment_receipt_label": raw.get("payment_receipt_label"),
		"rounded_total": raw["rounded_total"],
		"grand_total": raw["grand_total"],
		"currency": raw["currency"],
	}
	return order, details
