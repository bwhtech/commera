# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import frappe
from frappe.query_builder.functions import Coalesce, Count, NullIf, Sum
from frappe.utils.data import flt
from pypika import Case, Table
from pypika.terms import ExistsCriterion, Function, Term

from commera.api.admin.orders import (
	attach_refund_order,
	build_order_receipts_query,
	get_permitted_orders_query,
	is_webshop_order,
)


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
	received = build_customer_receipts_query(customer).select(Sum(Table("customer_allocations").base_amount))
	refunded = build_customer_refunds_query(customer).select(Sum(customer_refund_amount()))
	gateway_refunded = build_customer_gateway_refunds_query(customer).select(Sum(gateway_refund_amount()))
	return Coalesce(received, 0) - Coalesce(refunded, 0) - Coalesce(gateway_refunded, 0)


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
	receipt = frappe.qb.DocType("Payment Entry")
	refund = receipt.as_("refund")
	allocations = build_customer_allocations_query(by_order=True)
	refund_order = Table("refund_order")
	refunded = (
		attach_refund_order(frappe.qb.from_(refund), refund)
		.select(
			Coalesce(
				Sum(
					refund_amount(
						refund, allocations.base_amount, refund_order.name == allocations.order_name
					)
				),
				0,
			)
		)
		.where(refund.name.isin(get_permitted_payment_names()))
		.where(refund.docstatus == 1)
		.where(refund.payment_type == "Pay")
		.where(is_settled_refund(refund))
		.where(refund.reference_no == receipt.reference_no)
		.where(refund.party_type == receipt.party_type)
		.where(refund.party == receipt.party)
		.where(refund.company == receipt.company)
	)
	return (
		frappe.qb.from_(receipt)
		.join(allocations)
		.on(allocations.receipt == receipt.name)
		.select(
			allocations.order_name,
			allocations.base_amount.as_("received"),
			(
				Coalesce(refunded, 0)
				+ Coalesce(
					build_gateway_refunds_query(receipt, allocations.order_name).select(
						Sum(gateway_refund_amount())
					),
					0,
				)
			).as_("refunded"),
		)
		.where(allocations.base_amount > 0)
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


def build_customer_allocations_query(*, by_order=False):
	"""One allocation per receipt reference, weighted by the invoice lines the reader can see."""
	reference = frappe.qb.DocType("Payment Entry Reference")
	item = frappe.qb.DocType("Sales Invoice Item")
	invoice = frappe.qb.DocType("Sales Invoice")
	visible_lines = Sum(item.base_net_amount)
	base_amount = reference.allocated_amount * (
		Case()
		.when(
			invoice.party_account_currency == invoice.currency,
			Coalesce(NullIf(invoice.conversion_rate, 0), 1),
		)
		.else_(1)
	)
	allocations = (
		build_webshop_order_receipts_query()
		.select(
			reference.parent.as_("receipt"),
			(base_amount * visible_lines / NullIf(invoice.base_net_total, 0)).as_("base_amount"),
		)
		.groupby(
			reference.name,
			reference.parent,
			reference.allocated_amount,
			invoice.base_net_total,
			invoice.party_account_currency,
			invoice.currency,
			invoice.conversion_rate,
		)
	)
	if by_order:
		allocations = allocations.select(item.sales_order.as_("order_name")).groupby(item.sales_order)
	fields = [allocations.receipt, allocations.order_name] if by_order else [allocations.receipt]
	return (
		frappe.qb.from_(allocations)
		.select(*fields, Sum(allocations.base_amount).as_("base_amount"))
		.groupby(*fields)
		.as_("customer_allocations")
	)


def build_customer_receipts_query(customer, allocations=None):
	payment_entry = frappe.qb.DocType("Payment Entry")
	if allocations is None:
		allocations = build_customer_allocations_query()
	return (
		frappe.qb.from_(payment_entry)
		.join(allocations)
		.on(allocations.receipt == payment_entry.name)
		.where(payment_entry.party_type == "Customer")
		.where(payment_entry.party == customer)
	)


def build_customer_refunds_query(customer):
	"""Match refunds to the original receipt by its gateway reference, customer and company."""
	payment_entry = frappe.qb.DocType("Payment Entry")
	refund = payment_entry.as_("customer_refund")
	query = (
		build_customer_receipts_query(customer)
		.join(refund)
		.on(
			(refund.reference_no == payment_entry.reference_no)
			& (refund.company == payment_entry.company)
			& (refund.party_type == payment_entry.party_type)
			& (refund.party == payment_entry.party)
		)
	)
	return (
		attach_refund_order(query, refund)
		.where(refund.name.isin(get_permitted_payment_names()))
		.where(refund.docstatus == 1)
		.where(refund.payment_type == "Pay")
		.where(is_settled_refund(refund))
	)


class OriginalPaymentEntry(Term):
	"""Resolve the root of an amendment chain, including cancelled intermediate entries."""

	def __init__(self, payout):
		super().__init__()
		self.payout = payout

	def get_sql(self, **kwargs):
		payment = frappe.qb.DocType("Payment Entry").as_("refund_ancestor")
		chain = Table("refund_amendments")
		seed = (
			frappe.qb.from_(payment)
			.select(payment.name.as_("payout"), payment.name, payment.amended_from)
			.where(payment.docstatus == 1)
			.where(payment.payment_type == "Pay")
			.where(NullIf(payment.amended_from, "").notnull())
		)
		parents = (
			frappe.qb.from_(payment)
			.join(chain)
			.on(chain.amended_from == payment.name)
			.select(chain.payout, payment.name, payment.amended_from)
		)
		root = (
			frappe.qb.with_(seed.union_all(parents), chain.get_table_name())
			.from_(chain)
			.select(chain.name)
			.where(NullIf(chain.amended_from, "").isnull())
		)
		# PyPika can build a recursive CTE but emits the ordinary WITH keyword.
		query = root.get_sql().replace("WITH ", "WITH RECURSIVE ", 1)
		payout = self.payout.name.get_sql(**{**kwargs, "with_namespace": True})
		return f"COALESCE(({query} AND `payout`={payout}),{payout})"


def legacy_has_payout(request, original):
	return (
		Function(
			"FIND_IN_SET",
			Function("BINARY", original),
			Function("BINARY", Coalesce(request.refund_payment_entries, "")),
		)
		> 0
	)


def is_settled_refund(refund):
	"""Leave out a gateway payout that is pending or failed, as orders.get_receipt_settlement does."""
	gateway_refund = frappe.qb.DocType("Gateway Refund")
	request = frappe.qb.DocType("Gateway Payment Request")
	profile = frappe.qb.DocType("Payment Gateway Profile").as_("refund_gateway_profile")
	original = OriginalPaymentEntry(refund)
	processed = (
		frappe.qb.from_(gateway_refund)
		.select(gateway_refund.name)
		.where(gateway_refund.payment_entry == original)
		.where(gateway_refund.status == "Processed")
	)
	unsettled = (
		frappe.qb.from_(gateway_refund)
		.join(request)
		.on(request.name == gateway_refund.payment_request)
		.left_join(profile)
		.on(profile.name == request.gateway)
		.select(gateway_refund.name)
		.where(gateway_refund.payment_entry == original)
		.where(
			(gateway_refund.status == "Pending")
			| (
				(gateway_refund.status == "Failed")
				& (
					(request.gateway == refund.mode_of_payment)
					| (profile.gateway_settings == "Mpesa Gateway Settings")
				)
			)
		)
	)
	legacy = (
		frappe.qb.from_(request)
		.select(request.name)
		.where(request.order_ref == refund.reference_no)
		.where(legacy_has_payout(request, original))
	)
	return ExistsCriterion(processed) | ExistsCriterion(legacy) | ExistsCriterion(unsettled).negate()


def customer_refund_amount():
	return refund_amount(
		frappe.qb.DocType("Payment Entry").as_("customer_refund"),
		Table("customer_allocations").base_amount,
		Table("refund_order").name.isin(get_permitted_orders_query(["name"])),
	)


def refund_amount(refund, allocation, matches_order):
	"""A refund matches every receipt that shares its reference, so each receipt takes its part of it."""
	receipt = frappe.qb.DocType("Payment Entry")
	receipts_total = NullIf(build_receipt_group_total(receipt), 0)
	prorated_amount = Coalesce(refund.base_paid_amount * allocation / receipts_total, 0)
	order_amount = Coalesce(refund.base_paid_amount * receipt.base_paid_amount / receipts_total, 0)
	return (
		Case()
		.when(Table("refund_order").name.isnull(), prorated_amount)
		.when(matches_order, order_amount)
		.else_(0)
	)


def gateway_request():
	return frappe.qb.DocType("Gateway Payment Request").as_("gateway_request")


def gateway_refund_amount():
	receipt = frappe.qb.DocType("Payment Entry")
	request = gateway_request()
	group_receipt = receipt.as_("gateway_group_receipt")
	eligible = build_customer_allocations_query(by_order=True).as_("gateway_group_allocations")
	receipts_total = (
		frappe.qb.from_(group_receipt)
		.join(eligible)
		.on(eligible.receipt == group_receipt.name)
		.select(Sum(group_receipt.base_paid_amount))
		.where(eligible.order_name == request.ref_docname)
		.where(eligible.base_amount > 0)
		.where(group_receipt.reference_no == request.order_ref)
		.where(group_receipt.mode_of_payment == request.gateway)
		.where(group_receipt.party_type == receipt.party_type)
		.where(group_receipt.party == receipt.party)
		.where(group_receipt.company == receipt.company)
	)
	in_base = receipt.base_paid_amount / NullIf(receipt.paid_amount, 0)
	return gateway_only_amount(receipt) * in_base * receipt.base_paid_amount / NullIf(receipts_total, 0)


def matches_gateway_request(receipt, order_name):
	request = gateway_request()
	return (
		(request.ref_doctype == "Sales Order")
		& (request.ref_docname == order_name)
		& (request.order_ref == receipt.reference_no)
		& (request.gateway == receipt.mode_of_payment)
		& (request.refund_amount > 0)
	)


def build_gateway_refunds_query(receipt, order_name):
	request = gateway_request()
	profile = frappe.qb.DocType("Payment Gateway Profile").as_("gateway_profile")
	return (
		frappe.qb.from_(request)
		.left_join(profile)
		.on(profile.name == request.gateway)
		.where(matches_gateway_request(receipt, order_name))
	)


def build_customer_gateway_refunds_query(customer):
	receipt = frappe.qb.DocType("Payment Entry")
	request = gateway_request()
	profile = frappe.qb.DocType("Payment Gateway Profile").as_("gateway_profile")
	allocations = build_customer_allocations_query(by_order=True)
	return (
		build_customer_receipts_query(customer, allocations)
		.join(request)
		.on(matches_gateway_request(receipt, allocations.order_name))
		.left_join(profile)
		.on(profile.name == request.gateway)
		.where(allocations.base_amount > 0)
	)


def gateway_only_amount(receipt):
	"""The request's settled refund less the payouts it already counts, which carry a Payment Entry."""
	request = gateway_request()
	profile = frappe.qb.DocType("Payment Gateway Profile").as_("gateway_profile")
	payout = frappe.qb.DocType("Payment Entry").as_("gateway_payout")
	row = frappe.qb.DocType("Gateway Refund").as_("gateway_payout_row")
	original = OriginalPaymentEntry(payout)
	legacy = legacy_has_payout(request, original)
	rows = frappe.qb.from_(row).select(row.name).where(row.payment_request == request.name)
	rows = rows.where(row.payment_entry == original)
	processed = ExistsCriterion(rows.where(row.status == "Processed")) | legacy
	unlinked = ExistsCriterion(rows).negate() & legacy.negate()
	manual = profile.gateway_settings == "Mpesa Gateway Settings"
	payouts = (
		frappe.qb.from_(payout)
		.select(Sum(payout.paid_amount))
		.where(payout.docstatus == 1)
		.where(payout.payment_type == "Pay")
		.where(payout.reference_no == receipt.reference_no)
		.where(payout.party_type == receipt.party_type)
		.where(payout.party == receipt.party)
		.where(payout.company == receipt.company)
		.where(processed | (manual & unlinked))
	)
	return Function("GREATEST", request.refund_amount - Coalesce(payouts, 0), 0)


def build_receipt_group_total(receipt):
	group_receipt = frappe.qb.DocType("Payment Entry").as_("group_receipt")
	return (
		frappe.qb.from_(group_receipt)
		.select(Sum(group_receipt.base_paid_amount))
		.where(group_receipt.docstatus == 1)
		.where(group_receipt.payment_type == "Receive")
		.where(group_receipt.reference_no == receipt.reference_no)
		.where(group_receipt.party_type == receipt.party_type)
		.where(group_receipt.party == receipt.party)
		.where(group_receipt.company == receipt.company)
	)


def read_customer_payments(customer: str) -> list:
	"""Each receipt and refund of one customer's orders, a refund as a negative amount."""
	payment_entry = frappe.qb.DocType("Payment Entry")
	refund = payment_entry.as_("customer_refund")
	receipts = (
		build_customer_receipts_query(customer)
		.select(payment_entry.posting_date, Table("customer_allocations").base_amount.as_("amount"))
		.run(as_dict=True)
	)
	refunds = (
		build_customer_refunds_query(customer)
		.select(refund.posting_date, customer_refund_amount().as_("amount"))
		.run(as_dict=True)
	)
	refunds += read_customer_gateway_refund_events(customer)
	for row in refunds:
		row.amount = -flt(row.amount)
	return receipts + refunds


def read_customer_gateway_refund_events(customer):
	receipt = frappe.qb.DocType("Payment Entry")
	request = gateway_request()
	event = frappe.qb.DocType("Gateway Refund").as_("gateway_event")
	amounts = build_customer_gateway_refunds_query(customer).select(
		request.name.as_("request_name"),
		receipt.name.as_("receipt_name"),
		request.creation.as_("fallback_date"),
		gateway_only_amount(receipt).as_("gateway_only"),
		gateway_refund_amount().as_("amount"),
	)
	rows = (
		frappe.qb.from_(amounts)
		.left_join(event)
		.on(
			(event.payment_request == amounts.request_name)
			& (event.status == "Processed")
			& NullIf(event.payment_entry, "").isnull()
			& (event.amount > 0)
		)
		.select(amounts.star, event.creation.as_("event_date"), event.amount.as_("event_amount"))
		.where(amounts.amount > 0)
		.orderby(event.creation, event.name)
		.run(as_dict=True)
	)
	events, balances = [], {}
	for row in rows:
		key = (row.request_name, row.receipt_name)
		remaining = balances.get(key, flt(row.gateway_only))
		amount = min(remaining, flt(row.event_amount))
		ratio = flt(row.amount) / flt(row.gateway_only)
		if amount:
			events.append(frappe._dict(posting_date=row.event_date, amount=amount * ratio))
		balances[key] = remaining - amount
	fallbacks = {(row.request_name, row.receipt_name): row for row in rows}
	for key, remaining in balances.items():
		if remaining:
			row = fallbacks[key]
			amount = remaining * flt(row.amount) / flt(row.gateway_only)
			events.append(frappe._dict(posting_date=row.fallback_date, amount=amount))
	return events


def get_permitted_payment_names():
	return frappe.qb.get_query("Payment Entry", fields=["name"], ignore_permissions=False)
