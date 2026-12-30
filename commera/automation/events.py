"""Commera domain events registered with Frappe's automation_engine."""

import frappe
from frappe.utils import cstr, flt

SALES_ORDER_CORRELATION_OPTIONS = [
	{"label": "This order", "value": "{{ doc.name }}"},
	{"label": "Customer", "value": "{{ doc.customer }}"},
]

ABANDONED_CHECKOUT_CORRELATION_OPTIONS = [
	{"label": "This abandoned checkout", "value": "{{ doc.name }}"},
	{"label": "Shopper email", "value": "{{ doc.email }}"},
]

GIFT_CARD_CORRELATION_OPTIONS = [
	{"label": "This gift card", "value": "{{ doc.name }}"},
	{"label": "Customer", "value": "{{ doc.customer }}"},
]

# Maps Commera Event bus names (commera/events/plugin_events.py) to automation_engine event names.
# Note: commera.order_placed belongs to Commera Abandoned Checkout; Sales Order uses store_order_placed.
COMMERA_EVENT_BRIDGE: dict[str, str] = {
	"order_placed": "commera.store_order_placed",
	"order_paid": "commera.order_paid",
	"order_shipment_dispatched": "commera.order_shipped",
	"order_delivered": "commera.order_delivered",
	"order_cancelled": "commera.order_cancelled",
	"order_refunded": "commera.order_refunded",
	"order_returned": "commera.order_returned",
	"gift_card_issued": "commera.gift_card_issued",
	"gift_card_redeemed": "commera.gift_card_redeemed",
	"gift_card_expired": "commera.gift_card_expired",
}

AUTOMATION_EVENTS = {
	"commera.checkout_abandoned": {
		"label": "Checkout abandoned",
		"description": "After a shopper leaves checkout idle with an email address.",
		"subject": {"doctype": "Commera Abandoned Checkout", "name_key": "abandoned_checkout"},
		"correlation_options": ABANDONED_CHECKOUT_CORRELATION_OPTIONS,
	},
	"commera.order_placed": {
		"label": "Order placed from abandoned checkout",
		"description": "When a store order matches an open abandoned checkout.",
		"subject": {"doctype": "Commera Abandoned Checkout", "name_key": "abandoned_checkout"},
		"correlation_options": ABANDONED_CHECKOUT_CORRELATION_OPTIONS,
	},
	"commera.checkout_recovered": {
		"label": "Checkout recovered",
		"description": "When an abandoned checkout converts into a store order.",
		"subject": {"doctype": "Commera Abandoned Checkout", "name_key": "abandoned_checkout"},
		"correlation_options": ABANDONED_CHECKOUT_CORRELATION_OPTIONS,
	},
	"commera.store_order_placed": {
		"label": "Order placed",
		"description": "When a shopper places a store order.",
		"subject": {"doctype": "Sales Order", "name_key": "sales_order"},
		"correlation_options": SALES_ORDER_CORRELATION_OPTIONS,
	},
	"commera.order_paid": {
		"label": "Order paid",
		"description": "When a store order is paid in full.",
		"subject": {"doctype": "Sales Order", "name_key": "sales_order"},
		"correlation_options": SALES_ORDER_CORRELATION_OPTIONS,
	},
	"commera.order_shipped": {
		"label": "Order shipped",
		"description": "When a shipment leaves the store for an order.",
		"subject": {"doctype": "Sales Order", "name_key": "sales_order"},
		"correlation_options": SALES_ORDER_CORRELATION_OPTIONS,
	},
	"commera.order_delivered": {
		"label": "Order delivered",
		"description": "When delivery is confirmed for a store order.",
		"subject": {"doctype": "Sales Order", "name_key": "sales_order"},
		"correlation_options": SALES_ORDER_CORRELATION_OPTIONS,
	},
	"commera.order_cancelled": {
		"label": "Order cancelled",
		"description": "When a store order is cancelled.",
		"subject": {"doctype": "Sales Order", "name_key": "sales_order"},
		"correlation_options": SALES_ORDER_CORRELATION_OPTIONS,
	},
	"commera.order_refunded": {
		"label": "Order refunded",
		"description": "When a refund is issued on a store order.",
		"subject": {"doctype": "Sales Order", "name_key": "sales_order"},
		"correlation_options": SALES_ORDER_CORRELATION_OPTIONS,
	},
	"commera.order_returned": {
		"label": "Order returned",
		"description": "When returned items are received for a store order.",
		"subject": {"doctype": "Sales Order", "name_key": "sales_order"},
		"correlation_options": SALES_ORDER_CORRELATION_OPTIONS,
	},
	"commera.gift_card_issued": {
		"label": "Gift card issued",
		"description": "When a gift card is issued or activated for use.",
		"subject": {"doctype": "Commera Gift Card", "name_key": "gift_card"},
		"correlation_options": GIFT_CARD_CORRELATION_OPTIONS,
	},
	"commera.gift_card_redeemed": {
		"label": "Gift card redeemed",
		"description": "When a gift card balance is redeemed toward an order.",
		"subject": {"doctype": "Commera Gift Card", "name_key": "gift_card"},
		"correlation_options": GIFT_CARD_CORRELATION_OPTIONS,
	},
	"commera.gift_card_expired": {
		"label": "Gift card expired",
		"description": "When a gift card expires after its expiry date.",
		"subject": {"doctype": "Commera Gift Card", "name_key": "gift_card"},
		"correlation_options": GIFT_CARD_CORRELATION_OPTIONS,
	},
}


SCALAR_EVENT_PAYLOAD_KEYS = (
	"payment_entry",
	"amount",
	"shipment",
	"delivery_note",
	"tracking_number",
	"credit_note",
	"status",
)
GIFT_CARD_SCALAR_EVENT_KEYS = (
	"amount",
	"balance_after",
	"remaining_balance",
	"sales_order",
	"transaction",
	"reason",
	"note",
)


def emit_commerce_event(
	event: str,
	reference_doctype: str,
	reference_name: str | int,
	data: dict | None = None,
	event_key: str | None = None,
) -> None:
	"""Bridge deduplicated Commera Event lifecycle signals into Frappe's automation_engine."""
	automation_event = COMMERA_EVENT_BRIDGE.get(event)
	if not automation_event:
		return
	expected_doctype = (AUTOMATION_EVENTS.get(automation_event) or {}).get("subject", {}).get("doctype")
	if reference_doctype != expected_doctype or reference_doctype not in ("Sales Order", "Commera Gift Card"):
		return
	if frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch:
		return

	doc_name = cstr(reference_name)
	if not doc_name:
		return

	savepoint_name = None
	prior_message_count = len(frappe.local.message_log or [])
	# Guard bridge setup and isolate writes in a savepoint so failures never abort checkout or deliveries.
	try:
		from frappe.automation_engine import emit, is_enabled
		from frappe.automation_engine.registry import get_custom_event_map

		if not is_enabled():
			return

		has_rules = bool(get_custom_event_map().get(automation_event))
		has_waiting_subs = bool(
			frappe.db.exists(
				"Automation Event Subscription",
				{"event_name": automation_event, "status": "Waiting"},
			)
		)
		if not has_rules and not has_waiting_subs:
			return
		if not frappe.db.exists(reference_doctype, doc_name):
			return

		savepoint_name = f"commera_automation_emit_{frappe.generate_hash(length=8)}"
		frappe.db.savepoint(savepoint_name)

		doc = frappe.get_doc(reference_doctype, doc_name)
		raw = data or {}
		customer = cstr(raw.get("customer") or doc.get("customer"))
		if reference_doctype == "Sales Order":
			payload = build_commerce_event_payload(doc_name, customer, doc, raw, event_key)
		else:
			payload = build_gift_card_automation_payload(doc_name, customer, doc, raw, event_key)

		has_doc_sub = has_waiting_subs and bool(
			frappe.db.exists(
				"Automation Event Subscription",
				{"event_name": automation_event, "correlation_key": doc_name, "status": "Waiting"},
			)
		)
		has_customer_sub = (
			has_waiting_subs
			and bool(customer)
			and customer != doc_name
			and bool(
				frappe.db.exists(
					"Automation Event Subscription",
					{"event_name": automation_event, "correlation_key": customer, "status": "Waiting"},
				)
			)
		)

		if has_rules or has_doc_sub:
			emit(automation_event, doc=doc, payload=payload, correlation_key=doc_name)
		if has_customer_sub:
			emit(automation_event, doc=doc, payload=payload, correlation_key=customer)
		frappe.db.release_savepoint(savepoint_name)
	except Exception:
		if savepoint_name:
			frappe.db.rollback(save_point=savepoint_name)
		if frappe.local.message_log and len(frappe.local.message_log) > prior_message_count:
			del frappe.local.message_log[prior_message_count:]
		frappe.log_error(
			title=f"Commera automation emit failed: {automation_event}",
			message=frappe.get_traceback(),
		)


def build_commerce_event_payload(
	order_name: str, customer: str, doc, raw: dict, event_key: str | None
) -> dict:
	payload = {
		"sales_order": order_name,
		"customer": customer,
		"currency": raw.get("currency") or doc.currency,
		"grand_total": raw.get("grand_total", doc.grand_total),
	}
	if event_key:
		payload["event_key"] = cstr(event_key)
	for key in SCALAR_EVENT_PAYLOAD_KEYS:
		value = raw.get(key)
		if isinstance(value, str | int | float | bool) and value != "":
			payload[key] = value
	return payload


def build_gift_card_automation_payload(
	card_name: str, customer: str, doc, raw: dict, event_key: str | None
) -> dict:
	from commera.gift_cards.codes import mask_gift_card_code

	last_characters = cstr(raw.get("last_characters") or doc.last_characters)
	payload = {
		"gift_card": card_name,
		"masked_code": cstr(raw.get("masked_code") or mask_gift_card_code(last_characters)),
		"last_characters": last_characters,
		"status": cstr(raw.get("status") or doc.status),
		"source": cstr(raw.get("source") or doc.source),
		"initial_value": flt(raw.get("initial_value", doc.initial_value), 2),
		"balance": flt(raw.get("balance", doc.balance), 2),
		"currency": cstr(raw.get("currency") or doc.currency),
		"customer": customer or None,
		"sales_order": raw.get("sales_order") or doc.sales_order or None,
		"expires_on": cstr(raw.get("expires_on") or doc.expires_on)
		if (raw.get("expires_on") or doc.expires_on)
		else None,
		"recipient_email": raw.get("recipient_email") or doc.recipient_email or None,
	}
	if event_key:
		payload["event_key"] = cstr(event_key)
	for key in GIFT_CARD_SCALAR_EVENT_KEYS:
		value = raw.get(key)
		if isinstance(value, str | int | float | bool) and value != "":
			payload[key] = value
	return payload
