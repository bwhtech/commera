"""Commera domain events registered with Frappe's automation_engine."""

import frappe
from frappe.utils import cstr

SALES_ORDER_CORRELATION_OPTIONS = [
	{"label": "This order", "value": "{{ doc.name }}"},
	{"label": "Customer", "value": "{{ doc.customer }}"},
]

ABANDONED_CHECKOUT_CORRELATION_OPTIONS = [
	{"label": "This abandoned checkout", "value": "{{ doc.name }}"},
	{"label": "Shopper email", "value": "{{ doc.email }}"},
]

# Maps Commera Event bus names (commera/plugin_events.py) to automation_engine event names.
COMMERA_EVENT_BRIDGE: dict[str, str] = {
	"order_placed": "commera.store_order_placed",
	"order_paid": "commera.order_paid",
	"order_shipment_dispatched": "commera.order_shipped",
	"order_delivered": "commera.order_delivered",
	"order_cancelled": "commera.order_cancelled",
	"order_refunded": "commera.order_refunded",
	"order_returned": "commera.order_returned",
}

AUTOMATION_EVENTS = {
	"commera.checkout_abandoned": {
		"label": "Checkout Abandoned",
		"description": "Fired after a shopper leaves checkout idle with an email address.",
		"subject": {"doctype": "Commera Abandoned Checkout", "name_key": "abandoned_checkout"},
		"correlation_options": ABANDONED_CHECKOUT_CORRELATION_OPTIONS,
	},
	"commera.order_placed": {
		"label": "Order Placed (Abandoned Checkout)",
		"description": "Fired when a storefront order matches an open abandoned checkout.",
		"subject": {"doctype": "Commera Abandoned Checkout", "name_key": "abandoned_checkout"},
		"correlation_options": ABANDONED_CHECKOUT_CORRELATION_OPTIONS,
	},
	"commera.checkout_recovered": {
		"label": "Checkout Recovered",
		"description": "Fired when an abandoned checkout converts into a storefront order.",
		"subject": {"doctype": "Commera Abandoned Checkout", "name_key": "abandoned_checkout"},
		"correlation_options": ABANDONED_CHECKOUT_CORRELATION_OPTIONS,
	},
	"commera.store_order_placed": {
		"label": "Store Order Placed",
		"description": "Fired when a shopper places a storefront order.",
		"subject": {"doctype": "Sales Order", "name_key": "sales_order"},
		"correlation_options": SALES_ORDER_CORRELATION_OPTIONS,
	},
	"commera.order_paid": {
		"label": "Order Paid",
		"description": "Fired when a storefront order is paid in full.",
		"subject": {"doctype": "Sales Order", "name_key": "sales_order"},
		"correlation_options": SALES_ORDER_CORRELATION_OPTIONS,
	},
	"commera.order_shipped": {
		"label": "Order Shipped",
		"description": "Fired when a shipment leaves the store for a storefront order.",
		"subject": {"doctype": "Sales Order", "name_key": "sales_order"},
		"correlation_options": SALES_ORDER_CORRELATION_OPTIONS,
	},
	"commera.order_delivered": {
		"label": "Order Delivered",
		"description": "Fired when delivery is confirmed for a storefront order.",
		"subject": {"doctype": "Sales Order", "name_key": "sales_order"},
		"correlation_options": SALES_ORDER_CORRELATION_OPTIONS,
	},
	"commera.order_cancelled": {
		"label": "Order Cancelled",
		"description": "Fired when a storefront order is cancelled.",
		"subject": {"doctype": "Sales Order", "name_key": "sales_order"},
		"correlation_options": SALES_ORDER_CORRELATION_OPTIONS,
	},
	"commera.order_refunded": {
		"label": "Order Refunded",
		"description": "Fired when a refund is issued on a storefront order.",
		"subject": {"doctype": "Sales Order", "name_key": "sales_order"},
		"correlation_options": SALES_ORDER_CORRELATION_OPTIONS,
	},
	"commera.order_returned": {
		"label": "Order Returned",
		"description": "Fired when returned items are received for a storefront order.",
		"subject": {"doctype": "Sales Order", "name_key": "sales_order"},
		"correlation_options": SALES_ORDER_CORRELATION_OPTIONS,
	},
}


def emit_commerce_event(
	event: str,
	reference_doctype: str,
	reference_name: str | int,
	data: dict | None = None,
) -> None:
	"""Bridge deduplicated Commera Event lifecycle signals into Frappe's automation_engine."""
	automation_event = COMMERA_EVENT_BRIDGE.get(event)
	if not automation_event or reference_doctype != "Sales Order":
		return
	if frappe.flags.in_install or frappe.flags.in_migrate:
		return

	from frappe.automation_engine import emit, is_enabled

	if not is_enabled():
		return

	order_name = cstr(reference_name)
	if not order_name or not frappe.db.exists("Sales Order", order_name):
		return

	doc = frappe.get_doc("Sales Order", order_name)
	customer = cstr((data or {}).get("customer") or doc.customer)
	payload = {
		"sales_order": order_name,
		"customer": customer,
		"currency": (data or {}).get("currency") or doc.currency,
		"grand_total": (data or {}).get("grand_total", doc.grand_total),
	}
	# Emit once per candidate correlation key (order, then customer) so both order-level
	# and customer-level waits (e.g. win-back) match; the outbox deduplicates trigger rows per doc.
	keys = list(dict.fromkeys(key for key in (order_name, customer) if key))
	for key in keys:
		emit(automation_event, doc=doc, payload=payload, correlation_key=key)
