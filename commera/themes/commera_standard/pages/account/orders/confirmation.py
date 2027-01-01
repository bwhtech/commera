from urllib.parse import urlencode

import frappe
from frappe import _

from commera.checkout.cod import COD_PAYMENT_MODE
from commera.discovery import seo
from commera.localization.resolver import get_request_path
from commera.orders import access as order_access
from commera.orders.digital import needs_shipping
from commera.orders.payments import describe_payment_method
from commera.sdk import account
from commera.sdk.format import url

no_cache = True


def get_context(context):
	context.no_cache = 1
	context.login_url = None
	order = None
	details = None

	if frappe.session.user == "Guest":
		context.login_url = get_login_url()
	else:
		order, details = get_owned_order_summary(frappe.form_dict.get("order_id"))

	context.confirmation_config = {"order": order, "details": details}
	context.seo = seo.build_page_seo({"noindex": 1}, display_name=_("Order confirmed"))
	return context


def get_login_url() -> str:
	"""Sign-in that returns to this page as the browser asked for it, language prefix and query kept."""
	request = getattr(frappe.local, "request", None)
	return_to = get_request_path() if request else ""
	if not return_to:
		return_to = url("/account/orders/confirmation")
	elif query := request.query_string.decode():
		return_to = f"{return_to}?{query}"
	return f"{url('/account/login')}?{urlencode({'redirect-to': return_to})}"


def get_owned_order_summary(order_id):
	if not order_id or order_access.get_order_access(order_id) != order_access.OWNER_ACCESS:
		return None, None
	raw = account.get_order(order_id)
	so = (
		frappe.get_cached_doc("Sales Order", raw["name"])
		if frappe.db.exists("Sales Order", raw["name"])
		else None
	)
	is_digital_only = not needs_shipping(so) if so else bool(raw.get("is_digital_only"))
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
				"is_gift_card": bool(item.get("is_gift_card")),
				"amount": item["amount"],
				"attributes": item.get("attributes") or {},
			}
			for item in raw["items"]
		],
		"total": raw["total"] + sum(item.get("discount") or 0 for item in raw["items"]),
		"discounts": raw["discounts"],
		"shipping": raw["shipping"],
		"is_digital_only": is_digital_only,
		"is_store_pickup": bool(raw.get("is_store_pickup")),
		"pickup_store": raw.get("pickup_store"),
		"plugin_fees": raw["plugin_fees"],
		"taxes": raw["taxes"],
		"cod_charge": raw["cod_charge"],
		"rounding_adjustment": raw["rounding_adjustment"],
		"payment_mode": _("Pay at pickup")
		if raw.get("is_store_pickup") and raw["payment_mode"] == COD_PAYMENT_MODE
		else describe_payment_method(raw["payment_mode"]),
		"payment_state": raw.get("payment_state"),
		"payment_receipt": raw.get("payment_receipt"),
		"payment_receipt_label": raw.get("payment_receipt_label"),
		"gift_card_amount": raw.get("gift_card_amount") or 0,
		"applied_gift_cards": raw.get("applied_gift_cards") or [],
		"rounded_total": raw["rounded_total"],
		"grand_total": raw["grand_total"],
		"currency": raw["currency"],
	}
	return order, details
