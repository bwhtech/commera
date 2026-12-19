# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import frappe
from frappe.query_builder.functions import Coalesce, Count, Max, NullIf, Sum
from frappe.utils.data import flt
from pypika import Case, Table
from pypika.terms import ExistsCriterion, Function, Term

from commera.api.admin.orders import build_order_receipts_query
from commera.orders.payments import (
	attach_refund_order,
	build_receipt_group_total,
	gateway_base_rate,
	gateway_only_refund,
	gateway_receipt_match,
	refund_allocation,
	refund_receipt_match,
)
from commera.orders.queries import get_permitted_orders_query, is_webshop_order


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


def build_refunded_order_count_term(customer, *, customers=None):
	"""How many of a customer's orders took money and gave it all back, as a subquery on `customer`."""
	return build_order_count_among(customer, build_refunded_orders_query(customers=customers))


def build_order_count_among(customer, order_names_query):
	sales_order = frappe.qb.DocType("Sales Order")
	return (
		get_permitted_orders_query([Count(sales_order.name)])
		.where(sales_order.customer == customer)
		.where(sales_order.name.isin(order_names_query))
	)


def build_paid_orders_query(*, customers=None):
	"""Webshop orders whose payments, less their refunds, come to more than nothing, as a subquery of
	order names. A fully refunded order is not a paid order."""
	receipts = build_net_receipts_query(customers=customers)
	return build_receipts_by_order_query(receipts).having(Sum(receipts.received) > Sum(receipts.refunded))


def build_refunded_orders_query(*, customers=None):
	"""Webshop orders that took payments and refunded all of them, as a subquery of order names."""
	receipts = build_net_receipts_query(customers=customers)
	return build_receipts_by_order_query(receipts).having(Sum(receipts.received) <= Sum(receipts.refunded))


def build_receipts_by_order_query(receipts):
	return frappe.qb.from_(receipts).select(receipts.order_name).groupby(receipts.order_name)


def build_net_receipts_query(*, customers=None):
	"""One row per webshop order and receipt: what the receipt brought in and what was refunded from it."""
	receipt = frappe.qb.DocType("Payment Entry")
	refund = receipt.as_("refund")
	allocations = build_customer_allocations_query(by_order=True, customers=customers)
	refunded = (
		attach_refund_order(frappe.qb.from_(refund), refund)
		.select(
			Coalesce(
				Sum(
					refund_amount(
						refund, allocations.base_amount, allocations.order_name, customers=customers
					)
				),
				0,
			)
		)
		.where(refund.name.isin(get_permitted_payment_names()))
		.where(refund.docstatus == 1)
		.where(refund.payment_type == "Pay")
		.where(is_settled_refund(refund))
		.where(refund_receipt_match(receipt, refund))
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
						Sum(gateway_refund_amount(customers=customers))
					),
					0,
				)
			).as_("refunded"),
		)
		.where(allocations.base_amount > 0)
	)


def build_webshop_order_receipts_query(*, customers=None):
	"""orders.build_order_receipts_query narrowed to webshop orders; nothing selected yet."""
	sales_invoice_item = frappe.qb.DocType("Sales Invoice Item")
	sales_order = frappe.qb.DocType("Sales Order")
	payment_entry = frappe.qb.DocType("Payment Entry")
	query = (
		build_order_receipts_query()
		.where(payment_entry.name.isin(get_permitted_payment_names()))
		.join(sales_order)
		.on(sales_invoice_item.sales_order == sales_order.name)
		.where(sales_order.name.isin(get_permitted_orders_query(["name"])))
		.where(is_webshop_order(sales_order))
	)
	if customers:
		query = query.where(payment_entry.party_type == "Customer").where(payment_entry.party.isin(customers))
	return query


def build_customer_allocations_query(*, by_order=False, customers=None):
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
		build_webshop_order_receipts_query(customers=customers)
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


def build_customer_receipts_query(customer, allocations=None, *, customers=None):
	payment_entry = frappe.qb.DocType("Payment Entry")
	if allocations is None:
		allocations = build_customer_allocations_query(customers=customers)
	return (
		frappe.qb.from_(payment_entry)
		.join(allocations)
		.on(allocations.receipt == payment_entry.name)
		.where(payment_entry.party_type == "Customer")
		.where(payment_entry.party == customer)
	)


def build_customer_refunds_query(customer, *, customers=None):
	"""Match refunds to the original receipt by its gateway reference, customer and company."""
	payment_entry = frappe.qb.DocType("Payment Entry")
	refund = payment_entry.as_("customer_refund")
	query = (
		build_customer_receipts_query(
			customer, build_customer_allocations_query(by_order=True, customers=customers)
		)
		.join(refund)
		.on(refund_receipt_match(payment_entry, refund))
	)
	return (
		attach_refund_order(query, refund)
		.where(Table("customer_allocations").base_amount > 0)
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
		request = frappe.qb.DocType("Gateway Payment Request").as_("refund_candidate_request")
		candidates = (
			frappe.qb.from_(request)
			.select(request.name)
			.where(request.order_ref == payment.reference_no)
			.where(request.ref_doctype == "Sales Order")
		)
		seed = (
			frappe.qb.from_(payment)
			.select(payment.name.as_("payout"), payment.amended_from.as_("name"))
			.where(payment.docstatus == 1)
			.where(payment.payment_type == "Pay")
			.where(payment.amended_from > "")
			.where(ExistsCriterion(candidates))
		)
		parents = (
			frappe.qb.from_(chain)
			.join(payment)
			.on(chain.name == payment.name)
			.select(chain.payout, payment.amended_from)
			.where(payment.amended_from > "")
		)
		root = (
			frappe.qb.with_(seed.union_all(parents), chain.get_table_name())
			.from_(chain)
			.select(chain.name)
			.join(payment)
			.on(chain.name == payment.name)
			.where(NullIf(payment.amended_from, "").isnull())
		)
		# Visit parents by primary key, starting from the small set produced by each iteration.
		query = root.get_sql().replace("WITH ", "WITH RECURSIVE ", 1)
		query = query.replace("FROM `refund_amendments` JOIN ", "FROM `refund_amendments` STRAIGHT_JOIN ")
		payout = self.payout.name.get_sql(**{**kwargs, "with_namespace": True})
		amended_from = self.payout.amended_from.get_sql(**{**kwargs, "with_namespace": True})
		return f"IF(NULLIF({amended_from},'') IS NULL,{payout},COALESCE(({query} AND `payout`={payout}),{payout}))"


def legacy_has_payout(request, original):
	return NullIf(request.refund_payment_entries, "").notnull() & (
		Function(
			"FIND_IN_SET",
			Function("BINARY", original),
			Function("BINARY", request.refund_payment_entries),
		)
		> 0
	)


def is_settled_refund(refund):
	"""A processed or legacy link takes precedence over pending and failed links."""
	gateway_refund = frappe.qb.DocType("Gateway Refund")
	request = frappe.qb.DocType("Gateway Payment Request")
	profile = frappe.qb.DocType("Payment Gateway Profile").as_("refund_gateway_profile")
	original = OriginalPaymentEntry(refund)
	blocked = (gateway_refund.status == "Pending") | (
		(gateway_refund.status == "Failed")
		& (
			(request.gateway == refund.mode_of_payment)
			| (profile.gateway_settings == "Mpesa Gateway Settings")
		)
	)
	state = (
		frappe.qb.from_(gateway_refund)
		.left_join(request)
		.on(request.name == gateway_refund.payment_request)
		.left_join(profile)
		.on(profile.name == request.gateway)
		.select(Max(Case().when(gateway_refund.status == "Processed", 2).when(blocked, 1).else_(0)))
		.where(gateway_refund.payment_entry == original)
	)
	legacy = (
		frappe.qb.from_(request)
		.select(request.name)
		.where(request.order_ref == refund.reference_no)
		.where(legacy_has_payout(request, original))
	)
	return (Coalesce(state, 0) != 1) | ExistsCriterion(legacy)


def customer_refund_amount(*, customers=None):
	return refund_amount(
		frappe.qb.DocType("Payment Entry").as_("customer_refund"),
		Table("customer_allocations").base_amount,
		Table("customer_allocations").order_name,
		customers=customers,
	)


def refund_amount(refund, allocation, order_name, *, customers=None):
	receipt = frappe.qb.DocType("Payment Entry")
	group = receipt.as_("owner_receipt")
	owner_receipts = build_customer_allocations_query(by_order=True, customers=customers).as_(
		"owner_allocations"
	)
	owner_total = (
		frappe.qb.from_(group)
		.join(owner_receipts)
		.on(owner_receipts.receipt == group.name)
		.select(Sum(group.base_paid_amount))
		.where(refund_receipt_match(group, receipt))
		.where(owner_receipts.order_name == order_name)
		.where(owner_receipts.base_amount > 0)
	)
	return refund_allocation(
		refund.base_paid_amount,
		allocation,
		build_receipt_group_total(receipt),
		owner=Table("refund_order").name,
		matches_owner=Table("refund_order").name == order_name,
		owner_cash=receipt.base_paid_amount,
		owner_total=owner_total,
	)


def gateway_request():
	return frappe.qb.DocType("Gateway Payment Request").as_("gateway_request")


def gateway_refund_amount(*, customers=None):
	receipt = frappe.qb.DocType("Payment Entry")
	request = gateway_request()
	group_receipt = receipt.as_("gateway_group_receipt")
	eligible = build_customer_allocations_query(by_order=True, customers=customers).as_(
		"gateway_group_allocations"
	)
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
	return (
		gateway_only_amount(receipt)
		* request_base_rate(receipt)
		* receipt.base_paid_amount
		/ NullIf(receipts_total, 0)
	)


def request_base_rate(receipt):
	request = gateway_request()
	order = frappe.qb.DocType("Sales Order").as_("gateway_order")
	order_rate = (
		frappe.qb.from_(order)
		.select(order.conversion_rate)
		.where((order.name == request.ref_docname) & (order.currency == request.currency_code))
	)
	return gateway_base_rate(
		request.currency_code,
		order_rate,
		receipt.paid_from_account_currency,
		receipt.source_exchange_rate,
	)


def matches_gateway_request(receipt, order_name):
	request = gateway_request()
	return (
		(request.ref_doctype == "Sales Order")
		& gateway_receipt_match(request, receipt, order_name)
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


def build_customer_gateway_refunds_query(customer, *, customers=None):
	receipt = frappe.qb.DocType("Payment Entry")
	request = gateway_request()
	profile = frappe.qb.DocType("Payment Gateway Profile").as_("gateway_profile")
	allocations = build_customer_allocations_query(by_order=True, customers=customers)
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
	row = frappe.qb.DocType("Gateway Refund").as_("gateway_processed_refund")
	original = OriginalPaymentEntry(payout)
	processed_amount = (
		frappe.qb.from_(row)
		.select(Sum(row.amount))
		.where(row.payment_request == request.name)
		.where(row.status == "Processed")
		.where(row.payment_entry == original)
	)
	legacy_amount = (
		Case()
		.when(
			Coalesce(NullIf(request.currency_code, ""), receipt.paid_from_account_currency)
			== payout.paid_from_account_currency,
			payout.paid_amount,
		)
		.else_(payout.base_paid_amount / request_base_rate(receipt))
	)
	payouts = (
		frappe.qb.from_(payout)
		.select(Sum(Coalesce(processed_amount, legacy_amount)))
		.where(payout.docstatus == 1)
		.where(payout.payment_type == "Pay")
		.where(refund_receipt_match(receipt, payout))
		.where(is_mirrored_payout(request, profile, payout))
	)
	return gateway_only_refund(request.refund_amount, Coalesce(payouts, 0))


def is_mirrored_payout(request, profile, payout):
	row = frappe.qb.DocType("Gateway Refund").as_("gateway_payout_row")
	original = OriginalPaymentEntry(payout)
	legacy = legacy_has_payout(request, original)
	mirrored = (
		frappe.qb.from_(row)
		.select(Max(Case().when(row.status == "Processed", 1).else_(0)))
		.where(row.payment_request == request.name)
		.where(row.payment_entry == original)
	)
	manual = Case().when(profile.gateway_settings == "Mpesa Gateway Settings", 1).else_(0)
	return (Coalesce(mirrored, manual) == 1) | legacy


def get_customers_with_pay_entries(customer_names: list[str]) -> set[str]:
	if not customer_names:
		return set()
	payment = frappe.qb.DocType("Payment Entry")
	rows = (
		frappe.qb.from_(payment)
		.select(payment.party)
		.distinct()
		.where(payment.docstatus == 1)
		.where(payment.payment_type == "Pay")
		.where(payment.party_type == "Customer")
		.where(payment.party.isin(customer_names))
		.run()
	)
	return {row[0] for row in rows if row[0]}


def get_orders_with_gateway_refunds(order_names: list[str]) -> set[str]:
	if not order_names:
		return set()
	request = frappe.qb.DocType("Gateway Payment Request")
	rows = (
		frappe.qb.from_(request)
		.select(request.ref_docname)
		.distinct()
		.where(request.ref_doctype == "Sales Order")
		.where(request.ref_docname.isin(order_names))
		.where(request.refund_amount > 0)
		.run()
	)
	return {row[0] for row in rows if row[0]}


def has_gateway_refund_for_references(references: list[str]) -> bool:
	if not references:
		return False
	request = frappe.qb.DocType("Gateway Payment Request")
	return bool(
		frappe.qb.from_(request)
		.select(request.name)
		.where(request.ref_doctype == "Sales Order")
		.where(request.order_ref.isin(references))
		.where(request.refund_amount > 0)
		.limit(1)
		.run()
	)


def read_customer_payment_metrics_batch(customer_names: list[str]) -> dict[str, tuple[float, int]]:
	"""Batch `(spent, refunded_order_count)` for a page of customers, skipping refund SQL when none exist."""
	names = list(dict.fromkeys(name for name in customer_names if name))
	metrics = {name: [0.0, 0] for name in names}
	if not names:
		return {}

	payment_entry = frappe.qb.DocType("Payment Entry")
	allocations = build_customer_allocations_query(by_order=True, customers=names)
	receipt_rows = (
		frappe.qb.from_(payment_entry)
		.join(allocations)
		.on(allocations.receipt == payment_entry.name)
		.select(
			payment_entry.party.as_("customer"),
			allocations.order_name,
			allocations.base_amount,
		)
		.where(payment_entry.party_type == "Customer")
		.where(payment_entry.party.isin(names))
		.run(as_dict=True)
	)
	if not receipt_rows:
		return {name: (0.0, 0) for name in names}

	customers_with_receipts: set[str] = set()
	orders_to_customer: dict[str, set[str]] = {}
	for row in receipt_rows:
		customer = row.customer
		amount = flt(row.base_amount)
		if customer in metrics:
			metrics[customer][0] += amount
			if amount > 0:
				customers_with_receipts.add(customer)
				if row.order_name:
					orders_to_customer.setdefault(row.order_name, set()).add(customer)

	if not customers_with_receipts:
		return {name: (val[0], 0) for name, val in metrics.items()}

	pay_customers = sorted(get_customers_with_pay_entries(list(customers_with_receipts)))
	if pay_customers:
		refund = payment_entry.as_("customer_refund")
		pay_allocs = build_customer_allocations_query(by_order=True, customers=pay_customers)
		pay_query = (
			frappe.qb.from_(payment_entry)
			.join(pay_allocs)
			.on(pay_allocs.receipt == payment_entry.name)
			.join(refund)
			.on(refund_receipt_match(payment_entry, refund))
			.where(payment_entry.party_type == "Customer")
			.where(payment_entry.party.isin(pay_customers))
		)
		pay_rows = (
			attach_refund_order(pay_query, refund)
			.select(
				payment_entry.party.as_("customer"),
				Sum(customer_refund_amount(customers=pay_customers)).as_("refunded"),
			)
			.where(Table("customer_allocations").base_amount > 0)
			.where(refund.name.isin(get_permitted_payment_names()))
			.where(refund.docstatus == 1)
			.where(refund.payment_type == "Pay")
			.where(is_settled_refund(refund))
			.groupby(payment_entry.party)
			.run(as_dict=True)
		)
		for row in pay_rows:
			if row.customer in metrics:
				metrics[row.customer][0] -= flt(row.refunded)

	gw_orders = get_orders_with_gateway_refunds(list(orders_to_customer))
	gw_customers = sorted({c for order_name in gw_orders for c in orders_to_customer.get(order_name, ())})
	if gw_customers:
		request = gateway_request()
		profile = frappe.qb.DocType("Payment Gateway Profile").as_("gateway_profile")
		gw_allocs = build_customer_allocations_query(by_order=True, customers=gw_customers)
		gw_rows = (
			frappe.qb.from_(payment_entry)
			.join(gw_allocs)
			.on(gw_allocs.receipt == payment_entry.name)
			.join(request)
			.on(matches_gateway_request(payment_entry, gw_allocs.order_name))
			.left_join(profile)
			.on(profile.name == request.gateway)
			.select(
				payment_entry.party.as_("customer"),
				Sum(gateway_refund_amount(customers=gw_customers)).as_("refunded"),
			)
			.where(payment_entry.party_type == "Customer")
			.where(payment_entry.party.isin(gw_customers))
			.where(gw_allocs.base_amount > 0)
			.groupby(payment_entry.party)
			.run(as_dict=True)
		)
		for row in gw_rows:
			if row.customer in metrics:
				metrics[row.customer][0] -= flt(row.refunded)

	refund_customers = sorted(set(pay_customers) | set(gw_customers))
	if refund_customers:
		sales_order = frappe.qb.DocType("Sales Order")
		refunded_rows = (
			get_permitted_orders_query([sales_order.customer, Count(sales_order.name).as_("count")])
			.where(sales_order.customer.isin(refund_customers))
			.where(sales_order.name.isin(build_refunded_orders_query(customers=refund_customers)))
			.groupby(sales_order.customer)
			.run(as_dict=True)
		)
		for row in refunded_rows:
			if row.customer in metrics:
				metrics[row.customer][1] = int(row.count or 0)

	return {name: (val[0], val[1]) for name, val in metrics.items()}


def read_customer_payments(customer: str) -> list:
	"""Each receipt and refund of one customer's orders, a refund as a negative amount."""
	payment_entry = frappe.qb.DocType("Payment Entry")
	refund = payment_entry.as_("customer_refund")
	customers = [customer]
	receipts = (
		build_customer_receipts_query(customer, customers=customers)
		.select(
			payment_entry.posting_date,
			payment_entry.reference_no,
			Table("customer_allocations").base_amount.as_("amount"),
		)
		.run(as_dict=True)
	)
	if not receipts:
		return []
	refunds = []
	if get_customers_with_pay_entries(customers):
		refunds = (
			build_customer_refunds_query(customer, customers=customers)
			.select(refund.posting_date, customer_refund_amount(customers=customers).as_("amount"))
			.run(as_dict=True)
		)
	references = list({row.reference_no for row in receipts if row.reference_no})
	if has_gateway_refund_for_references(references):
		refunds += read_customer_gateway_refund_events(customer, customers=customers)
	for row in refunds:
		row.amount = -flt(row.amount)
	return receipts + refunds


def read_customer_gateway_refund_events(customer, *, customers=None):
	receipt = frappe.qb.DocType("Payment Entry")
	request = gateway_request()
	event = frappe.qb.DocType("Gateway Refund").as_("gateway_event")
	amounts = build_customer_gateway_refunds_query(customer, customers=customers).select(
		request.name.as_("request_name"),
		receipt.name.as_("receipt_name"),
		request.creation.as_("fallback_date"),
		gateway_only_amount(receipt).as_("gateway_only"),
		gateway_refund_amount(customers=customers).as_("amount"),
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
