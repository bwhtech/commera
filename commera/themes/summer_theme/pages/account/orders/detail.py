no_cache = True

import frappe

from commera.api.admin.orders import describe_payment_method
from commera.api.shipping import get_order_charge_lines
from commera.order_access import LIMITED_ACCESS, OWNER_ACCESS
from commera.payment_gateways.shopper_payment import get_order_receipts
from commera.www.account.orders import detail


def get_context(context):
	detail.get_context(context)
	# Items arrive as a JSON_ARRAYAGG string; the theme jinja environment exposes no json global.
	context.order_items = frappe.parse_json(context.order.get("items")) or []
	# The invoice PDF carries the address and needs a login to download, so only the owner gets it.
	context.invoice_name = (
		get_invoice_name(context.order.name) if context.order_access == OWNER_ACCESS else None
	)
	context.charge_lines = get_order_charge_lines(context.order.name, context.order.shipping_rule)
	context.payment_method = describe_payment_method(context.order.custom_ecommerce_payment_mode)
	context.payment_receipt = (
		{}
		if context.order_access == LIMITED_ACCESS
		else get_order_receipts([context.order.name]).get(context.order.name, {})
	)
	context.print_format = (
		frappe.get_cached_value("Commera Settings", "Commera Settings", "print_format") or "Standard"
	)
	return context


def get_invoice_name(order_id):
	invoices = frappe.get_all("Sales Invoice", filters={"sales_order": order_id}, pluck="name", limit=1)
	return invoices[0] if invoices else None
