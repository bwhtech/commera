# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt
"""Ecommerce order status computation, background recompute queueing, and status event dispatch."""

from functools import partial

import frappe
from frappe.query_builder import DocType
from frappe.utils import cint, cstr, flt
from frappe.utils.background_jobs import get_job_status
from rq.job import JobStatus

from commera.events.outbox import fire_event, get_event_handlers
from commera.orders.invoicing import invoice_cod_order
from commera.orders.snapshot import get_order_snapshot
from commera.platform.db import latest_committed_reads
from commera.sdk import STORE_ORDER_TYPE
from commera.shipping.shipment import get_shipment_sales_orders

SHIPMENT_STATUS_LADDER = {
	"Draft": "Preparing for Shipment",
	"Ready To Ship": "Preparing for Shipment",
	"Pickup Scheduled": "Shipped",
	"In Transit": "Shipped",
	"Out For Delivery": "Shipped",
	"Undelivered": "Shipped",
	"Lost": "Shipped",
	"Delivered": "Delivered",
	"RTO": "Returned",
}
# A parcel can skip Shipped (a Delivery Note with no carrier), so Delivered also announces it fulfilled first.
FULFILMENT_EVENTS = {
	"Shipped": ("order_fulfilled",),
	"Fulfilled": ("order_fulfilled",),
	"Delivered": ("order_fulfilled", "order_delivered"),
	"Partially Returned": ("order_fulfilled", "order_returned"),
	"Returned": ("order_fulfilled", "order_returned"),
}
FORWARD_STATUSES = (
	"Order Received",
	"Preparing for Shipment",
	"Partially Shipped",
	"Shipped",
	"Fulfilled",
	"Delivered",
)


def update_so_status_from_related_doc(doc, method):
	sales_orders = set()

	if doc.doctype == "Sales Order":
		sales_orders.add(doc.name)

	elif doc.doctype == "Sales Invoice":
		sales_orders.update([d.sales_order for d in doc.items if d.sales_order])

	elif doc.doctype == "Delivery Note":
		sales_orders.update([d.against_sales_order for d in doc.items if d.against_sales_order])

	elif doc.doctype == "Shipment":
		sales_orders.update(get_shipment_sales_orders(doc))
	for so in sales_orders:
		enqueue_ecommerce_status_update(so)


def update_so_status_when_closed(doc, method=None):
	if doc.has_value_changed("status") and "Closed" in (doc.status, doc.get_value_before_save("status")):
		update_so_status_from_related_doc(doc, method)


def enqueue_ecommerce_status_update(sales_order_name):
	# Decided after commit: a job already queued could otherwise run in between and miss this change.
	frappe.db.after_commit.add(partial(queue_ecommerce_status_update, sales_order_name))


def queue_ecommerce_status_update(sales_order_name):
	"""One waiting recompute per order is enough. A started one may have read the documents already,
	so a second job queues behind it instead of being dropped."""
	job_id = f"commera-order-status::{sales_order_name}"
	try:
		started = get_job_status(job_id) == JobStatus.STARTED
		frappe.enqueue(
			"commera.orders.status.update_sales_order_ecommerce_status",
			sales_order_name=sales_order_name,
			job_id=None if started else job_id,
			deduplicate=not started,
		)
	except Exception:
		# Runs after commit: a full queue must not fail a saved change or skip the other callbacks.
		frappe.log_error(
			title="Order status recompute not queued",
			reference_doctype="Sales Order",
			reference_name=sales_order_name,
		)


def update_sales_order_ecommerce_status(sales_order_name):
	# Locked first, before any other read: two recomputes then run one after the other, and the second
	# sees what the first committed instead of writing back a status derived from older documents.
	with latest_committed_reads():
		order = frappe.db.get_value(
			"Sales Order",
			sales_order_name,
			["docstatus", "custom_ecommerce_status", "order_type", "modified"],
			as_dict=True,
			for_update=True,
		)
		if not order:
			return

		if order.docstatus == 2:
			new_status = "Cancelled"
		elif order.docstatus == 0:
			new_status = "Waiting for Approval"
		else:
			new_status = get_fulfilment_status(sales_order_name)

		# Writing an unchanged status would bump modified and fail the next save from an open form.
		changed = new_status != order.custom_ecommerce_status
		if changed:
			frappe.db.set_value("Sales Order", sales_order_name, "custom_ecommerce_status", new_status)

	if changed and order.order_type == STORE_ORDER_TYPE:
		fire_status_events(sales_order_name, new_status, order.modified)

	if new_status == "Delivered":
		invoice_cod_order(sales_order_name)


def fire_status_events(sales_order_name, status: str, modified):
	events = list(FULFILMENT_EVENTS.get(status, ()))
	# Submitted returns announce each note individually. Carrier RTO has no return note.
	if "order_returned" in events and frappe.db.exists(
		"Delivery Note Item", {"against_sales_order": sales_order_name, "docstatus": 1, "qty": ["<", 0]}
	):
		events.remove("order_returned")
	if get_event_handlers("order_updated"):
		events.append("order_updated")
	if not events:
		return

	order_snapshot = get_order_snapshot(sales_order_name)
	for event in events:
		fire_event(
			event,
			"Sales Order",
			sales_order_name,
			order_snapshot=order_snapshot,
			**get_status_event_args(event, status, modified),
		)


def get_status_event_args(event: str, status: str, modified) -> dict:
	if event == "order_updated":
		# Overlapping recounts of one move read the same modified and fire once. A later move back fires again.
		return {"data": {"status": status}, "key": f"status-{frappe.scrub(status)}-{cstr(modified)}"}
	if event != "order_returned":
		return {}
	# A carrier may repeat the same return-to-origin status.
	return {
		"data": {"status": status, "partial": status == "Partially Returned"},
		"key": frappe.scrub(status),
	}


def get_fulfilment_status(sales_order_name) -> str:
	from commera.gift_cards.checkout import are_order_gift_cards_fulfilled

	lines = frappe.get_all(
		"Sales Order Item",
		filters={"parent": sales_order_name},
		fields=["name", "delivered_by_supplier", "commera_is_gift_card", "qty", "delivered_qty"],
	)
	gift_card_lines = [line for line in lines if cint(line.get("commera_is_gift_card"))]
	physical_lines = [line for line in lines if not cint(line.get("commera_is_gift_card"))]
	if gift_card_lines and not physical_lines:
		return (
			"Fulfilled"
			if are_order_gift_cards_fulfilled(sales_order_name, gift_card_lines)
			else "Order Received"
		)

	supplier_lines = [line for line in physical_lines if line.delivered_by_supplier]
	if not supplier_lines:
		return get_store_status(sales_order_name, physical_lines)

	supplier_status = get_supplier_status(sales_order_name, supplier_lines)
	if len(supplier_lines) == len(physical_lines):
		return supplier_status
	return get_earlier_status(
		get_store_status(sales_order_name, physical_lines, from_delivery_note=True), supplier_status
	)


def get_supplier_status(sales_order_name, supplier_lines) -> str:
	# ERPNext rolls the drop-ship Purchase Order's received qty into these lines' delivered_qty.
	if all(flt(line.delivered_qty) >= flt(line.qty) for line in supplier_lines):
		return "Delivered"
	return get_carrier_status(sales_order_name, from_delivery_note=False) or "Order Received"


def get_earlier_status(store_status: str, supplier_status: str) -> str:
	for status in (store_status, supplier_status):
		if status not in FORWARD_STATUSES:
			return status
	earlier, later = sorted((store_status, supplier_status), key=FORWARD_STATUSES.index)
	if earlier == "Order Received" and later != earlier:
		return "Preparing for Shipment"
	return earlier


def get_lines_the_store_ships(lines) -> list:
	"""Outstanding lines a Delivery Note can take. Excludes drop-ship and digital gift card lines."""
	return [
		line
		for line in lines
		if not cint(line.delivered_by_supplier)
		and not cint(line.get("commera_is_gift_card"))
		and flt(line.delivered_qty) < flt(line.qty)
	]


def get_store_status(sales_order_name, lines, from_delivery_note: bool | None = None) -> str:
	delivery_lines = get_delivery_note_lines(sales_order_name)
	submitted_lines = [line for line in delivery_lines if line.docstatus == 1]
	delivered_qty = sum(flt(line.qty) for line in submitted_lines if not line.is_return)
	returned_qty = abs(sum(flt(line.qty) for line in submitted_lines if line.is_return))

	ordered_qty = sum(
		flt(line.qty)
		for line in lines
		if not cint(line.delivered_by_supplier) and not cint(line.get("commera_is_gift_card"))
	)
	if delivered_qty and returned_qty >= max(delivered_qty, ordered_qty):
		return "Returned"
	if returned_qty:
		return "Partially Returned"

	carrier_status = get_carrier_status(sales_order_name, from_delivery_note)
	is_short_shipped = delivered_qty and get_lines_the_store_ships(lines)
	# A parcel still waiting at the store has shipped nothing, and one sent back ends that shipment.
	# A closed order ships nothing more, so what already left is the whole delivery.
	if (
		is_short_shipped
		and carrier_status in (None, "Shipped", "Delivered")
		and frappe.db.get_value("Sales Order", sales_order_name, "status") != "Closed"
	):
		return "Partially Shipped"

	if carrier_status:
		return carrier_status

	if delivered_qty:
		if any(
			not line.is_return and cstr(line.get("custom_fulfilment_status")) == "Fulfilled"
			for line in submitted_lines
		):
			return "Shipped"
		return "Delivered"

	if any(line.docstatus == 0 and not line.is_return for line in delivery_lines):
		return "Preparing for Shipment"

	return "Order Received"


def get_carrier_status(sales_order_name, from_delivery_note: bool | None = None) -> str | None:
	filters = [["custom_sales_order", "=", sales_order_name], ["docstatus", "<", 2]]
	if from_delivery_note is not None:
		filters.append(
			["Shipment Delivery Note", "delivery_note", "is", "set" if from_delivery_note else "not set"]
		)
	shipments = frappe.get_all(
		"Shipment",
		filters=filters,
		fields=["custom_shipment_status"],
		order_by="creation desc",
		limit=1,
	)
	if not shipments:
		return None
	return SHIPMENT_STATUS_LADDER.get(cstr(shipments[0].custom_shipment_status))


def get_delivery_note_lines(sales_order_name) -> list[dict]:
	delivery_note = DocType("Delivery Note")
	delivery_note_item = DocType("Delivery Note Item")
	return (
		frappe.qb.from_(delivery_note_item)
		.join(delivery_note)
		.on(delivery_note.name == delivery_note_item.parent)
		.select(
			delivery_note.name,
			delivery_note.docstatus,
			delivery_note.is_return,
			delivery_note.custom_fulfilment_status,
			delivery_note_item.qty,
		)
		.where((delivery_note_item.against_sales_order == sales_order_name) & (delivery_note.docstatus < 2))
	).run(as_dict=True)
