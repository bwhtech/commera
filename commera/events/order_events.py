"""Fires the order events that come from document changes and payments."""

from collections import defaultdict

import frappe
from bwh_payments_core.engine.payment_request import get_original_payment_entry
from frappe.query_builder import DocType
from frappe.query_builder.functions import Coalesce
from frappe.utils import add_days, cint, cstr, flt, now_datetime
from pypika.terms import ExistsCriterion

from commera.events.channels import CANCELLATION_REFUND_KEY, MANUAL_REFUND_EMAIL_FLAG
from commera.events.outbox import fire_event, get_event_handlers
from commera.sdk import STORE_ORDER_TYPE

COD_SWEEP_LOOKBACK_DAYS = 30


def get_settled_cod_orders_query():
	sales_order = DocType("Sales Order")
	unpaid_invoice = DocType("Sales Invoice").as_("unpaid_invoice")
	unpaid_invoice_item = DocType("Sales Invoice Item").as_("unpaid_invoice_item")
	unpaid_invoices = (
		frappe.qb.from_(unpaid_invoice_item)
		.join(unpaid_invoice)
		.on(unpaid_invoice.name == unpaid_invoice_item.parent)
		.select(unpaid_invoice_item.name)
		.where(
			(unpaid_invoice_item.sales_order == sales_order.name)
			& (unpaid_invoice.docstatus == 1)
			& (unpaid_invoice.outstanding_amount > 0)
		)
	)
	return (
		frappe.qb.from_(sales_order)
		.select(sales_order.name)
		.where(
			(sales_order.order_type == STORE_ORDER_TYPE)
			& (sales_order.custom_ecommerce_payment_mode == "COD")
			& (sales_order.docstatus == 1)
			& (sales_order.per_billed >= 100)
			& ExistsCriterion(unpaid_invoices).negate()
		)
	)


def on_payment_entry_submit(doc, method=None):
	"""Only COD orders are paid here: a gateway order fires order_paid at checkout."""
	if doc.payment_type == "Pay":
		fire_order_refunded(doc, get_refunded_orders(doc))
		return
	if doc.payment_type != "Receive":
		return

	invoice_names = [ref.reference_name for ref in doc.references if ref.reference_doctype == "Sales Invoice"]
	if not invoice_names:
		return

	sales_order = DocType("Sales Order")
	sales_invoice_item = DocType("Sales Invoice Item")
	invoiced_orders = (
		frappe.qb.from_(sales_invoice_item)
		.select(sales_invoice_item.sales_order)
		.where(sales_invoice_item.parent.isin(invoice_names))
	)
	paid_orders = get_settled_cod_orders_query().where(sales_order.name.isin(invoiced_orders)).run(pluck=True)
	for order_name in paid_orders:
		fire_order_paid(order_name)


def fire_order_paid(order_name: str):
	"""Emit order_paid at most once per order, independent of Commera Event log retention."""
	if cint(frappe.db.get_value("Sales Order", order_name, "commera_order_paid_recorded", for_update=True)):
		return
	fire_event("order_paid", "Sales Order", order_name)
	frappe.db.set_value("Sales Order", order_name, "commera_order_paid_recorded", 1, update_modified=False)


def on_refund_update(order, method, refund):
	"""A pending gateway refund can finish long after the Payment Entry was submitted."""
	if refund.status != "Processed":
		return
	if not refund.payment_entry:
		close_refunded_orders([order])
		return
	name = refund.payment_entry
	while name and frappe.db.get_value("Payment Entry", name, "docstatus") == 2:
		name = frappe.db.get_value("Payment Entry", {"amended_from": name}, "name")
	if not name or not frappe.db.exists("Payment Entry", name):
		return
	entry = frappe.get_doc("Payment Entry", name)
	if entry.docstatus != 1 or entry.payment_type != "Pay":
		return
	if order.order_type == STORE_ORDER_TYPE:
		target = frappe._dict(
			name=order.name,
			currency=order.currency,
			conversion_rate=order.conversion_rate,
			refunded_amount=entry.received_amount,
		)
		fire_order_refunded(entry, [target])


def gateway_refund_status(payment_entry):
	if not payment_entry:
		return None
	return frappe.db.get_value(
		"Gateway Refund",
		{"payment_entry": get_original_payment_entry(payment_entry)},
		"status",
		order_by="creation desc",
	)


def fire_order_refunded(payment_entry, orders: list):
	"""Each order needs name, currency, conversion_rate and refunded_amount, in the party account's currency."""
	if not orders:
		return
	if gateway_refund_status(payment_entry.name) in ("Pending", "Failed"):
		return
	for order in orders:
		data = {
			"payment_entry": payment_entry.name,
			"amount": get_amount_in_order_currency(payment_entry, order),
		}
		if should_email_manual_refund(payment_entry, order.name):
			data[MANUAL_REFUND_EMAIL_FLAG] = True
		fire_event("order_refunded", "Sales Order", order.name, data=data, key=payment_entry.name)
	close_refunded_orders(orders)


def close_refunded_orders(orders: list):
	from commera.orders.refunds import close_refunded_order

	for order in orders:
		close_refunded_order(order.name)


def should_email_manual_refund(payment_entry, order_name) -> bool:
	from commera.gift_cards.accounting import GIFT_CARD_PAYMENT_MODE

	return (
		payment_entry.mode_of_payment != GIFT_CARD_PAYMENT_MODE
		and not payment_entry.amended_from
		and cstr(payment_entry.flags.get("order_to_email", order_name)) == cstr(order_name)
		and gateway_refund_status(payment_entry.name) is None
	)


def get_amount_in_order_currency(payment_entry, order) -> float:
	if payment_entry.party_account_currency == order.currency:
		return flt(order.refunded_amount)
	base_amount = flt(order.refunded_amount) * flt(payment_entry.target_exchange_rate or 1)
	return flt(base_amount / flt(order.conversion_rate or 1))


def get_refunded_orders(payment_entry) -> list:
	sales_order = DocType("Sales Order")
	order_amounts = get_referenced_order_amounts(payment_entry)
	if order_amounts is not None:
		refunded_orders = sales_order.name.isin(list(order_amounts) or [""])
	else:
		refunded_orders = get_captured_orders(payment_entry, sales_order)
	if refunded_orders is None:
		return []

	orders = (
		frappe.qb.from_(sales_order)
		.select(sales_order.name, sales_order.currency, sales_order.conversion_rate)
		.where(refunded_orders & (sales_order.order_type == STORE_ORDER_TYPE))
		.run(as_dict=True)
	)
	for order in orders:
		order.refunded_amount = (
			order_amounts[order.name] if order_amounts is not None else flt(payment_entry.received_amount)
		)
	return orders


def get_referenced_order_amounts(payment_entry) -> dict | None:
	order_amounts = defaultdict(float)
	invoice_amounts = defaultdict(float)
	for reference in payment_entry.references:
		# A refund against a credit note allocates a negative amount.
		allocated_amount = abs(flt(reference.allocated_amount))
		if reference.reference_doctype == "Sales Order":
			order_amounts[reference.reference_name] += allocated_amount
		elif reference.reference_doctype == "Sales Invoice":
			invoice_amounts[reference.reference_name] += allocated_amount
	if not order_amounts and not invoice_amounts:
		return None

	if invoice_amounts:
		invoiced_orders = frappe.get_all(
			"Sales Invoice Item",
			filters={"parent": ["in", list(invoice_amounts)], "sales_order": ["is", "set"]},
			fields=["parent", "sales_order"],
			distinct=True,
		)
		for invoiced_order in invoiced_orders:
			order_amounts[invoiced_order.sales_order] += invoice_amounts[invoiced_order.parent]
	return order_amounts


def get_captured_orders(payment_entry, sales_order):
	if not payment_entry.reference_no:
		return None

	capture = DocType("Payment Entry")
	capture_reference = DocType("Payment Entry Reference")
	sales_invoice_item = DocType("Sales Invoice Item")
	captured_references = (
		frappe.qb.from_(capture_reference)
		.join(capture)
		.on(capture.name == capture_reference.parent)
		.select(capture_reference.reference_name)
		.where(
			(capture.payment_type == "Receive")
			& (capture.docstatus == 1)
			& (capture.reference_no == payment_entry.reference_no)
			& (capture.party_type == payment_entry.party_type)
			& (capture.party == payment_entry.party)
			& (capture.company == payment_entry.company)
		)
	)
	captured_orders = captured_references.where(capture_reference.reference_doctype == "Sales Order")
	captured_invoices = captured_references.where(capture_reference.reference_doctype == "Sales Invoice")
	invoiced_orders = (
		frappe.qb.from_(sales_invoice_item)
		.select(sales_invoice_item.sales_order)
		.where(sales_invoice_item.parent.isin(captured_invoices))
	)
	return sales_order.name.isin(captured_orders) | sales_order.name.isin(invoiced_orders)


def sweep_missed_cod_payments():
	sales_order = DocType("Sales Order")
	commera_event = DocType("Commera Event")
	paid_event = (
		frappe.qb.from_(commera_event)
		.select(commera_event.name)
		.where(
			(commera_event.reference_doctype == "Sales Order")
			& (commera_event.reference_name == sales_order.name)
			& (commera_event.event == "order_paid")
		)
	)
	missed_orders = (
		get_settled_cod_orders_query()
		.where(sales_order.modified >= add_days(now_datetime(), -COD_SWEEP_LOOKBACK_DAYS))
		.where(Coalesce(sales_order.commera_order_paid_recorded, 0) == 0)
		.where(ExistsCriterion(paid_event).negate())
		.run(pluck=True)
	)
	for order_name in missed_orders:
		fire_order_paid(order_name)


def on_sales_order_cancel(doc, method=None):
	if doc.get("order_type") == STORE_ORDER_TYPE:
		refund = doc.flags.cancellation_refund
		data = None if refund is None else {CANCELLATION_REFUND_KEY: refund}
		fire_event("order_cancelled", "Sales Order", doc.name, data=data)


def on_sales_order_update_after_submit(doc, method=None):
	if doc.get("order_type") == STORE_ORDER_TYPE and get_event_handlers("order_updated"):
		# Keyed on the save, so each save fires once and a retried hook never fires it twice.
		fire_event(
			"order_updated",
			"Sales Order",
			doc.name,
			data={"status": doc.get("custom_ecommerce_status")},
			key=cstr(doc.modified),
		)
