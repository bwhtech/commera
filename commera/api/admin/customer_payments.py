# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import frappe
from frappe.query_builder.functions import Coalesce, Count, Sum
from frappe.utils.data import flt
from pypika.terms import Tuple

from commera.api.admin.orders import build_order_receipts_query, get_permitted_orders_query, is_webshop_order


def build_order_count_term(customer):
	"""A customer's webshop orders, as a subquery on `customer` (a column or a customer name)."""
	sales_order = frappe.qb.DocType("Sales Order")
	return (
		get_permitted_orders_query([Count(sales_order.name)])
		.where(is_webshop_order(sales_order))
		.where(sales_order.customer == customer)
	)


def build_spent_term(customer):
	"""What a customer has paid for their orders, less refunds, as a subquery on `customer`."""
	payment_entry = frappe.qb.DocType("Payment Entry")
	received = build_customer_receipts_query(customer).select(Sum(payment_entry.base_paid_amount))
	refunded = build_customer_refunds_query(customer).select(Sum(payment_entry.base_paid_amount))
	return Coalesce(received, 0) - Coalesce(refunded, 0)


def build_paid_order_count_term(customer):
	"""How many of a customer's orders are paid, as a subquery on `customer`."""
	return build_order_count_among(customer, build_paid_orders_query())


def build_refunded_order_count_term(customer):
	"""How many of a customer's orders took money and gave it all back, as a subquery on `customer`."""
	return build_order_count_among(customer, build_refunded_orders_query())


def build_order_count_among(customer, order_names_query):
	sales_order = frappe.qb.DocType("Sales Order")
	return (
		get_permitted_orders_query([Count(sales_order.name)])
		.where(sales_order.customer == customer)
		.where(sales_order.name.isin(order_names_query))
	)


def build_paid_orders_query():
	"""Webshop orders whose payments, less their refunds, come to more than nothing, as a subquery of
	order names. A fully refunded order is not a paid order."""
	receipts = build_net_receipts_query()
	return build_receipts_by_order_query(receipts).having(Sum(receipts.received) > Sum(receipts.refunded))


def build_refunded_orders_query():
	"""Webshop orders that took payments and refunded all of them, as a subquery of order names."""
	receipts = build_net_receipts_query()
	return build_receipts_by_order_query(receipts).having(Sum(receipts.received) <= Sum(receipts.refunded))


def build_receipts_by_order_query(receipts):
	return frappe.qb.from_(receipts).select(receipts.order_name).groupby(receipts.order_name)


def build_net_receipts_query():
	"""One row per webshop order and receipt: what the receipt brought in and what was refunded from it."""
	sales_invoice_item = frappe.qb.DocType("Sales Invoice Item")
	payment_entry = frappe.qb.DocType("Payment Entry")
	refund = frappe.qb.DocType("Payment Entry").as_("refund")
	# A refund carries no reference row, so it is matched to its receipt as orders.read_refunds does.
	refunded = (
		frappe.qb.from_(refund)
		.select(Coalesce(Sum(refund.base_paid_amount), 0))
		.where(refund.name.isin(get_permitted_payment_names()))
		.where(refund.docstatus == 1)
		.where(refund.payment_type == "Pay")
		.where(refund.reference_no == payment_entry.reference_no)
		.where(refund.party_type == payment_entry.party_type)
		.where(refund.party == payment_entry.party)
		.where(refund.company == payment_entry.company)
	)
	return (
		build_webshop_order_receipts_query()
		.select(
			sales_invoice_item.sales_order.as_("order_name"),
			payment_entry.name.as_("receipt"),
			payment_entry.base_paid_amount.as_("received"),
			refunded.as_("refunded"),
		)
		.distinct()
	)


def build_webshop_order_receipts_query():
	"""orders.build_order_receipts_query narrowed to webshop orders; nothing selected yet."""
	sales_invoice_item = frappe.qb.DocType("Sales Invoice Item")
	sales_order = frappe.qb.DocType("Sales Order")
	return (
		build_order_receipts_query()
		.where(frappe.qb.DocType("Payment Entry").name.isin(get_permitted_payment_names()))
		.join(sales_order)
		.on(sales_invoice_item.sales_order == sales_order.name)
		.where(sales_order.name.isin(get_permitted_orders_query(["name"])))
		.where(is_webshop_order(sales_order))
	)


def build_customer_receipts_query(customer):
	"""Submitted payments booked against the invoice of one of the customer's webshop orders; nothing
	selected yet."""
	payment_entry = frappe.qb.DocType("Payment Entry")
	webshop_receipts = build_webshop_order_receipts_query().select(payment_entry.name).distinct()
	return (
		frappe.qb.from_(payment_entry)
		.where(payment_entry.docstatus == 1)
		.where(payment_entry.payment_type == "Receive")
		.where(payment_entry.party_type == "Customer")
		.where(payment_entry.party == customer)
		.where(payment_entry.name.isin(webshop_receipts))
	)


def build_customer_refunds_query(customer):
	"""Submitted refunds of the customer's receipts; nothing selected yet. A refund carries no reference
	row, so it is matched to its receipt by reference_no, as orders.read_payment_totals does."""
	payment_entry = frappe.qb.DocType("Payment Entry")
	receipt_references = build_customer_receipts_query(customer).select(
		payment_entry.reference_no, payment_entry.company
	)
	return (
		frappe.qb.from_(payment_entry)
		.where(payment_entry.name.isin(get_permitted_payment_names()))
		.where(payment_entry.docstatus == 1)
		.where(payment_entry.payment_type == "Pay")
		.where(payment_entry.party_type == "Customer")
		.where(payment_entry.party == customer)
		.where(Tuple(payment_entry.reference_no, payment_entry.company).isin(receipt_references))
	)


def read_customer_payments(customer: str) -> list:
	"""Each receipt and refund of one customer's orders, a refund as a negative amount."""
	payment_entry = frappe.qb.DocType("Payment Entry")
	fields = (payment_entry.posting_date, payment_entry.base_paid_amount.as_("amount"))
	receipts = build_customer_receipts_query(customer).select(*fields).run(as_dict=True)
	refunds = build_customer_refunds_query(customer).select(*fields).run(as_dict=True)
	for row in refunds:
		row.amount = -flt(row.amount)
	return receipts + refunds


def get_permitted_payment_names():
	return frappe.qb.get_query("Payment Entry", fields=["name"], ignore_permissions=False)
