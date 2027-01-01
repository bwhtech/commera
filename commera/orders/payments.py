# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

from collections import defaultdict

import frappe
from frappe import _
from frappe.query_builder import Case
from frappe.query_builder.functions import Coalesce, Max, NullIf, Sum
from frappe.utils.data import cint, cstr, flt, getdate
from pypika import Table
from pypika.terms import Criterion, ExistsCriterion, Function, Term

from commera.checkout.cod import COD_PAYMENT_MODE
from commera.commera_payment_gateways.doctype.gateway_payment_request.gateway_payment_request import (
	read_gateway_refunds,
)
from commera.commera_payment_gateways.payment_entry import is_manual_refund_gateway, read_gateway_requests
from commera.orders.packages import locking_reads, payable_total
from commera.orders.pickup import is_store_pickup
from commera.platform.roles import is_commera_admin

PAYMENT_REMARK_PREFIX = "Commera payment · "
REFUND_ORDER_REMARK_PREFIX = "Refund for Sales Order "


def can_record_payment(sales_order: str) -> bool:
	return bool(
		frappe.has_permission("Sales Order", doc=sales_order, ptype="write")
		and (frappe.has_permission("Payment Entry", ptype="create") or is_commera_admin())
	)


def require_payment_permission(sales_order: str):
	if not can_record_payment(sales_order):
		frappe.throw(
			_("You do not have permission to record payments for this order."), frappe.PermissionError
		)


def payment_read_scope():
	if frappe.has_permission("Payment Entry", ptype="read"):
		return frappe.qb.get_query("Payment Entry", fields=["name"], ignore_permissions=False)
	payment = frappe.qb.DocType("Payment Entry")
	return frappe.qb.from_(payment).select(payment.name).where(payment.name.isnull())


def read_orders_payments_batch(
	order_names: list[str],
	orders: dict | list | None = None,
	*,
	for_update: bool = False,
	permitted_payments=None,
	invoices_out: dict[str, list[str]] | None = None,
) -> dict[str, frappe._dict]:
	"""Batch allocated receipts attributable to each order in a constant number of queries.
	`for_update` locks the invoice and payment rows; wrap it in latest_committed_reads."""
	names = [cstr(name) for name in order_names if name]
	if not names:
		return {}

	orders_by_name = {}
	if orders:
		rows = orders.values() if isinstance(orders, dict) else orders
		candidate = {cstr(row.name): row for row in rows if row.get("name")}
		if all(
			name in candidate
			and candidate[name].get("currency") is not None
			and candidate[name].get("conversion_rate") is not None
			for name in names
		):
			orders_by_name = {name: candidate[name] for name in names}
	if not orders_by_name:
		orders_by_name = {
			cstr(row.name): row
			for row in frappe.get_all(
				"Sales Order",
				filters={"name": ["in", names]},
				fields=["name", "currency", "conversion_rate"],
			)
		}
	if not orders_by_name:
		return {}

	found_names = list(orders_by_name)
	sii_match = frappe.qb.DocType("Sales Invoice Item").as_("sii_match")
	si_match = frappe.qb.DocType("Sales Invoice").as_("si_match")
	matching_invoices = (
		frappe.qb.from_(sii_match)
		.join(si_match)
		.on(si_match.name == sii_match.parent)
		.select(si_match.name)
		.where(sii_match.sales_order.isin(found_names))
		.where(si_match.docstatus == 1)
		.where(si_match.is_return == 0)
	)
	if for_update:
		matching_invoices = list({row[0] for row in matching_invoices.for_update().run()})
	sii = frappe.qb.DocType("Sales Invoice Item")
	si = frappe.qb.DocType("Sales Invoice")
	inv_item_query = (
		frappe.qb.from_(sii)
		.join(si)
		.on(si.name == sii.parent)
		.select(
			si.name,
			si.creation,
			si.currency,
			si.party_account_currency,
			si.conversion_rate,
			sii.sales_order,
			sii.base_net_amount,
		)
		.where(sii.parent.isin(matching_invoices))
	)
	if for_update:
		inv_item_query = inv_item_query.for_update()
	inv_item_rows = inv_item_query.run(as_dict=True) if matching_invoices else []

	invoices = {}
	invoice_totals: dict[str, float] = {}
	invoice_order_shares: dict[str, dict[str, float]] = {}
	order_invoice_dates: dict[str, dict[str, object]] = {}
	for item in inv_item_rows:
		inv_name = cstr(item.name)
		invoices.setdefault(inv_name, item)
		net = abs(flt(item.base_net_amount))
		invoice_totals[inv_name] = invoice_totals.get(inv_name, 0.0) + net
		if item.sales_order:
			so_name = cstr(item.sales_order)
			shares = invoice_order_shares.setdefault(inv_name, {})
			shares[so_name] = shares.get(so_name, 0.0) + net
			if invoices_out is not None:
				order_invoice_dates.setdefault(so_name, {})[inv_name] = item.creation
	if invoices_out is not None:
		for so_name in found_names:
			dates = order_invoice_dates.get(so_name, {})
			invoices_out[so_name] = [
				inv for inv, _ in sorted(dates.items(), key=lambda pair: pair[1], reverse=True)
			]

	per = frappe.qb.DocType("Payment Entry Reference")
	pe = frappe.qb.DocType("Payment Entry")
	so_match = (per.reference_doctype == "Sales Order") & per.reference_name.isin(found_names)
	ref_cond = (
		so_match | ((per.reference_doctype == "Sales Invoice") & per.reference_name.isin(list(invoices)))
		if invoices
		else so_match
	)
	refs_query = (
		frappe.qb.from_(per)
		.join(pe)
		.on(pe.name == per.parent)
		.select(
			pe.name.as_("entry_name"),
			pe.paid_from_account_currency,
			pe.source_exchange_rate,
			pe.base_paid_amount,
			pe.paid_amount,
			pe.mode_of_payment,
			pe.reference_no,
			pe.party_type,
			pe.party,
			pe.company,
			pe.posting_date,
			pe.creation,
			pe.remarks,
			per.reference_doctype,
			per.reference_name,
			per.allocated_amount,
		)
		.where(pe.docstatus == 1)
		.where(pe.payment_type == "Receive")
		.where(ref_cond)
	)
	if for_update:
		refs_query = refs_query.for_update()
	if permitted_payments is not None:
		refs_query = refs_query.where(pe.name.isin(permitted_payments))
	refs = refs_query.run(as_dict=True)

	entries_meta: dict[str, frappe._dict] = {}
	per_order_entries: dict[str, dict[str, list[float]]] = {}
	for ref in refs:
		entry_name = cstr(ref.entry_name)
		entries_meta.setdefault(entry_name, ref)
		allocated = flt(ref.allocated_amount)
		if ref.reference_doctype == "Sales Invoice":
			inv_name = cstr(ref.reference_name)
			invoice = invoices.get(inv_name)
			total = invoice_totals.get(inv_name, 0.0)
			if not invoice or not total:
				continue
			base_allocated = allocated * (
				flt(invoice.conversion_rate or 1)
				if invoice.party_account_currency == invoice.currency
				else 1.0
			)
			for so_name, share in invoice_order_shares.get(inv_name, {}).items():
				order_row = orders_by_name.get(so_name)
				if not order_row:
					continue
				ratio = share / total
				base_amt = base_allocated * ratio
				order_amt = (
					allocated * ratio
					if invoice.party_account_currency == order_row.currency
					else base_amt / flt(order_row.conversion_rate or 1)
				)
				bucket = per_order_entries.setdefault(so_name, {}).setdefault(entry_name, [0.0, 0.0])
				bucket[0] += order_amt
				bucket[1] += base_amt
		else:
			so_name = cstr(ref.reference_name)
			order_row = orders_by_name.get(so_name)
			if not order_row:
				continue
			base_amt = allocated * flt(ref.source_exchange_rate or 1)
			order_amt = (
				allocated
				if ref.paid_from_account_currency == order_row.currency
				else base_amt / flt(order_row.conversion_rate or 1)
			)
			bucket = per_order_entries.setdefault(so_name, {}).setdefault(entry_name, [0.0, 0.0])
			bucket[0] += order_amt
			bucket[1] += base_amt

	result: dict[str, frappe._dict] = {}
	for so_name, entry_map in per_order_entries.items():
		order_row = orders_by_name[so_name]
		precision = frappe.get_precision("Sales Order", "grand_total", order_row.currency)
		payments = []
		received = 0.0
		base_received = 0.0
		for entry_name, (order_amt, base_amt) in entry_map.items():
			meta = entries_meta[entry_name]
			rounded_amt = flt(order_amt, precision)
			received += rounded_amt
			base_received += base_amt
			payments.append(
				{
					"id": entry_name,
					"entry": meta,
					"amount": rounded_amt,
					"base_amount": base_amt,
					"at": cstr(meta.creation or meta.posting_date),
					"reference": meta.reference_no
					if meta.reference_no and meta.reference_no != so_name
					else "",
				}
			)
		payments.sort(key=lambda row: row["at"])
		result[so_name] = frappe._dict(
			received=flt(received, precision),
			precision=precision,
			conversion_rate=flt(order_row.conversion_rate) or 1,
			currency=order_row.currency,
			base_received=flt(base_received),
			payments=payments,
		)
	return result


def format_order_payments_detail(batch, fallback_method: str | None = None) -> list[dict]:
	if not batch:
		return []
	return [
		{
			"id": row["id"],
			"method": extract_payment_method(row["entry"], fallback_method),
			"amount": row["amount"],
			"at": row["at"],
			"reference": row["reference"],
		}
		for row in batch.payments
	]


def read_order_payments_detail(
	sales_order: str,
	fallback_method: str | None = None,
	*,
	for_update: bool = False,
	permitted_payments=None,
) -> list[dict]:
	"""Read only allocated receipts attributable to this order, in its currency."""
	with locking_reads(for_update):
		batch = read_orders_payments_batch(
			[sales_order], for_update=for_update, permitted_payments=permitted_payments
		).get(cstr(sales_order))
	return format_order_payments_detail(batch, fallback_method)


def extract_payment_method(entry, fallback_method: str | None = None) -> str:
	remarks = cstr(entry.remarks or "").strip()
	if remarks.startswith(PAYMENT_REMARK_PREFIX):
		return remarks[len(PAYMENT_REMARK_PREFIX) :].splitlines()[0].strip()
	mode = cstr(entry.mode_of_payment or "")
	if mode == COD_PAYMENT_MODE:
		return _("Cash on delivery")
	return mode or fallback_method or _("Payment")


def zero_due_orders_query():
	"""A submitted zero invoice settles a zero order without a Payment Entry."""
	order = frappe.qb.DocType("Sales Order")
	line = frappe.qb.DocType("Sales Invoice Item")
	invoice = frappe.qb.DocType("Sales Invoice")

	def zero_due(doc):
		return (doc.grand_total == 0) | (
			(doc.disable_rounded_total == 0) & (doc.rounded_total == 0) & (doc.rounding_adjustment != 0)
		)

	return (
		frappe.qb.from_(order)
		.join(line)
		.on(line.sales_order == order.name)
		.join(invoice)
		.on(invoice.name == line.parent)
		.select(order.name)
		.distinct()
		.where(order.docstatus == 1)
		.where(zero_due(order))
		.where(invoice.docstatus == 1)
		.where(invoice.is_return == 0)
		.where(invoice.outstanding_amount == 0)
		.where(zero_due(invoice))
	)


def read_zero_due_orders(order_names, orders):
	if orders:
		rows = orders.values() if isinstance(orders, dict) else orders
		if all(row.get("grand_total") is not None and payable_total(row) != 0 for row in rows):
			return set()
	order = frappe.qb.DocType("Sales Order")
	names = zero_due_orders_query().where(order.name.isin(order_names)).run(pluck=True)
	return {cstr(name) for name in names}


def read_paid_orders(
	order_names: list,
	orders: dict | list | None = None,
	*,
	permitted_payments=None,
	allocated_by_order: dict | None = None,
) -> dict:
	"""What each paid order on a page received and had refunded, in constant queries however long the page.
	Includes invoiced zero-balance orders, which need no receipt."""
	if not order_names:
		return {}
	if allocated_by_order is None:
		allocated_by_order = read_orders_payments_batch(
			order_names, orders=orders, permitted_payments=permitted_payments
		)
	receipts = [
		payment["entry"]
		for allocated in allocated_by_order.values()
		if allocated.received > 0
		for payment in allocated.payments
	]
	refunds = read_refund_entries(receipts, permitted_payments=permitted_payments)
	references = {receipt.reference_no for receipt in receipts if receipt.reference_no}
	requests = read_gateway_requests((), references=references) if references else ()
	gateway_refunds = read_refunds_by_request(requests)
	requests_by_ref = {request.order_ref: request for request in requests}
	paid_orders = {}
	zero_due = read_zero_due_orders(order_names, orders)
	for order_name in order_names:
		key = cstr(order_name)
		allocated = allocated_by_order.get(key)
		if not allocated or allocated.received <= 0:
			if key in zero_due:
				paid_orders[key] = frappe._dict(
					received=0.0,
					base_received=0.0,
					refunded=0.0,
					base_refunded=0.0,
					refunded_on=None,
					refunds=[],
					zero_due=True,
				)
			continue
		totals = frappe._dict(
			received=allocated.received,
			base_received=allocated.base_received,
			refunded=0.0,
			base_refunded=0.0,
			refunded_on=None,
			refunds=[],
		)
		for group_key, payments in group_receipt_payments(allocated.payments).items():
			balance = settle_receipt_group(
				payments,
				refunds.get(group_key, ()),
				requests_by_ref.get(group_key[0]),
				gateway_refunds,
				key,
				allocated.conversion_rate,
				allocated.currency,
			)
			totals.base_refunded += balance.order_gateway_only * balance.gateway_rate
			totals.refunded += balance.gateway_refunded_in_order
			for entry, base, amount in balance.entries:
				if not entry.get("visible", True):
					continue
				date = getdate(entry.posting_date)
				totals.refunded += amount
				totals.base_refunded += base
				totals.refunded_on = max(date, totals.refunded_on or date)
				totals.refunds.append({"name": entry.name, "amount": amount, "date": date})
		totals.refunded = flt(totals.refunded, allocated.precision)
		paid_orders[key] = totals
	missing = [cstr(name) for name in order_names if cstr(name) not in paid_orders]
	return paid_orders | read_cancelled_order_refunds(
		missing, orders=orders, permitted_payments=permitted_payments
	)


def read_cancelled_order_refunds(
	order_names: list[str], *, orders: dict | list | None = None, permitted_payments=None
) -> dict:
	rows = orders.values() if isinstance(orders, dict) else orders or ()
	docstatus_by_order = {cstr(row.name): row.get("docstatus") for row in rows}
	cancelled = [name for name in order_names if docstatus_by_order.get(name) == 2]
	unknown = [name for name in order_names if docstatus_by_order.get(name) is None]
	if unknown:
		cancelled += frappe.get_all("Sales Order", {"name": ["in", unknown], "docstatus": 2}, pluck="name")
	if not cancelled:
		return {}
	order = frappe.qb.DocType("Sales Order")
	payout = frappe.qb.DocType("Payment Entry")
	query = (
		frappe.qb.from_(order)
		.join(payout)
		.on((payout.party_type == "Customer") & refund_order_match(order, payout))
		.select(
			order.name.as_("order_name"),
			order.currency,
			order.conversion_rate,
			payout.name,
			payout.posting_date,
			payout.paid_amount,
			payout.base_paid_amount,
			payout.paid_from_account_currency,
			Case().when(is_settled_refund(payout), 1).else_(0).as_("settled"),
		)
		.where(order.name.isin(cancelled))
		.where(payout.payment_type == "Pay")
		.where(payout.docstatus == 1)
	)
	if permitted_payments is not None:
		query = query.where(payout.name.isin(permitted_payments))
	refunded_orders = defaultdict(
		lambda: frappe._dict(
			received=0.0, base_received=0.0, refunded=0.0, base_refunded=0.0, refunded_on=None, refunds=[]
		)
	)
	for row in query.run(as_dict=True):
		totals = refunded_orders[cstr(row.order_name)]
		amount = flt(
			payment_amount_in(row, row.currency, flt(row.conversion_rate) or 1),
			frappe.get_precision("Sales Order", "grand_total", row.currency),
		)
		totals.received += amount
		totals.base_received += flt(row.base_paid_amount)
		if row.settled:
			date = getdate(row.posting_date)
			totals.refunded += amount
			totals.base_refunded += flt(row.base_paid_amount)
			totals.refunded_on = max(date, totals.refunded_on or date)
			totals.refunds.append({"name": row.name, "amount": amount, "date": date})
	for request in read_gateway_requests(cancelled):
		if flt(request.refund_amount) > 0 and cstr(request.ref_docname) not in refunded_orders:
			rate = flt(request.order_conversion_rate) or 1
			refunded_orders[cstr(request.ref_docname)].update(
				received=flt(request.amount),
				base_received=flt(request.amount) * rate,
				refunded=flt(request.refund_amount),
				base_refunded=flt(request.refund_amount) * rate,
			)
	return dict(refunded_orders)


def describe_payment_state(order, paid_orders: dict) -> dict:
	"""paid | cod | pending | not_charged | refunded | partially_refunded, the one payment wording for
	the list and the order. `paid_orders` comes from read_paid_orders."""
	totals = paid_orders.get(cstr(order.name))
	if not (totals and totals.received) and cint(order.docstatus) == 2:
		return {"key": "not_charged", "label": _("Not charged")}
	if totals and totals.get("zero_due"):
		return {"key": "paid", "label": _("Paid")}
	if not (totals and totals.received) and order.custom_ecommerce_payment_mode == "COD":
		return {
			"key": "cod",
			"label": _("Pay at pickup") if is_store_pickup(order) else _("Cash on delivery"),
		}
	if not (totals and totals.received):
		return {"key": "pending", "label": _("Payment pending")}
	if totals.refunded >= totals.received:
		return {"key": "refunded", "label": _("Refunded")}
	if totals.refunded > 0:
		return {"key": "partially_refunded", "label": _("Partly refunded")}
	order_total = payable_total(order)
	if order_total > 0 and flt(totals.received) < order_total - 0.01:
		return {"key": "partially_paid", "label": _("Partly paid")}
	return {"key": "paid", "label": _("Paid")}


def describe_payment_method(payment_mode: str | None) -> str | None:
	"""The shopper's way of paying in the owner's words: COD is spelled out."""
	if payment_mode == "COD":
		return _("Cash on delivery")
	return _(payment_mode) if payment_mode else None


def describe_payment(order) -> dict:
	"""describe_payment_state for one order."""
	return describe_payment_state(order, read_paid_orders([order.name], orders={cstr(order.name): order}))


def get_refund_entry_original(entry, *, for_update=False):
	name, amended_from = entry.name, entry.amended_from
	while amended_from:
		name = amended_from
		amended_from = frappe.db.get_value("Payment Entry", name, "amended_from", for_update=for_update)
	return cstr(name)


def refund_receipt_key(entry):
	"""Staff may pay a refund back by another mode, so the mode is not part of the match."""
	return tuple(cstr(entry[field]) for field in ("reference_no", "party_type", "party", "company"))


def refund_receipt_match(receipt, payout):
	return (
		(receipt.reference_no == payout.reference_no)
		& (receipt.party_type == payout.party_type)
		& (receipt.party == payout.party)
		& (receipt.company == payout.company)
	)


def refund_receipt_groups(entry, receipts):
	return Criterion.any(
		(entry.reference_no == reference)
		& (entry.party_type == party_type)
		& (entry.party == party)
		& (entry.company == company)
		for reference, party_type, party, company in sorted({refund_receipt_key(row) for row in receipts})
	)


def build_receipt_group_total(receipt):
	group = frappe.qb.DocType("Payment Entry").as_("group_receipt")
	return (
		frappe.qb.from_(group)
		.select(Sum(group.base_paid_amount))
		.where(group.docstatus == 1)
		.where(group.payment_type == "Receive")
		.where(refund_receipt_match(group, receipt))
	)


def refund_order_match(order, payout):
	order_name = Function("SUBSTRING", payout.remarks, len(REFUND_ORDER_REMARK_PREFIX) + 1)
	return (
		payout.remarks.like(f"{REFUND_ORDER_REMARK_PREFIX}%")
		& (order.name == order_name)
		& (order.customer == payout.party)
		& (order.company == payout.company)
	)


def refund_allocation(amount, allocation, group_total, *, owner, matches_owner, owner_cash=1, owner_total=1):
	"""Use the full capture group for unmarked payouts and the named order's captures for marked payouts."""
	if isinstance(amount, Term):
		return (
			Case()
			.when(owner.isnull(), Coalesce(amount * allocation / NullIf(group_total, 0), 0))
			.when(matches_owner, Coalesce(amount * owner_cash / NullIf(owner_total, 0), 0))
			.else_(0)
		)
	if owner:
		return amount * owner_cash / owner_total if matches_owner and owner_total else 0
	return amount * allocation / group_total if group_total else 0


def gateway_only_refund(settled, mirrored):
	difference = settled - mirrored
	return Function("GREATEST", difference, 0) if isinstance(difference, Term) else max(difference, 0)


def gateway_base_rate(currency_code, order_rate, receipt_currency, receipt_rate):
	if isinstance(receipt_rate, Term):
		return (
			Case()
			.when(
				NullIf(currency_code, "").notnull() & (currency_code != receipt_currency),
				Coalesce(NullIf(order_rate, 0), NullIf(receipt_rate, 0), 1),
			)
			.else_(Coalesce(NullIf(receipt_rate, 0), 1))
		)
	if currency_code and currency_code != receipt_currency and order_rate:
		return flt(order_rate)
	return flt(receipt_rate) or 1


def attach_refund_order(query, payout):
	order = frappe.qb.DocType("Sales Order").as_("refund_order")
	return query.left_join(order).on(refund_order_match(order, payout))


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
		query = root.get_sql().replace("WITH ", "WITH RECURSIVE ", 1)
		if frappe.db.db_type == "mariadb":
			# Visit parents by primary key, starting from the small set produced by each iteration.
			query = query.replace("FROM `refund_amendments` JOIN ", "FROM `refund_amendments` STRAIGHT_JOIN ")
		payout = self.payout.name.get_sql(**{**kwargs, "with_namespace": True})
		amended_from = self.payout.amended_from.get_sql(**{**kwargs, "with_namespace": True})
		payout_col = chain.payout.get_sql(quote_char=kwargs.get("quote_char"))
		return (
			f"CASE WHEN NULLIF({amended_from},'') IS NULL THEN {payout} "
			f"ELSE COALESCE(({query} AND {payout_col}={payout}),{payout}) END"
		)


def legacy_has_payout(request, original):
	if frappe.db.db_type == "postgres":
		return NullIf(request.refund_payment_entries, "").notnull() & (
			Function(
				"ARRAY_POSITION", Function("STRING_TO_ARRAY", request.refund_payment_entries, ","), original
			).notnull()
		)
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


def lock_receipt_groups(receipts):
	"""Lock Receive Payment Entries in name order before summing receipt groups."""
	group = frappe.qb.DocType("Payment Entry").as_("group_receipt")
	(
		frappe.qb.from_(group)
		.select(group.name)
		.where(group.docstatus == 1)
		.where(group.payment_type == "Receive")
		.where(refund_receipt_groups(group, receipts))
		.orderby(group.name)
		.for_update()
		.run()
	)


def read_refund_entries(receipts, *, for_update=False, permitted_payments=None):
	if not receipts:
		return {}
	payout = frappe.qb.DocType("Payment Entry")
	receipt_groups = refund_receipt_groups(payout, receipts)
	if not for_update and not (
		frappe.qb.from_(payout)
		.select(payout.name)
		.where(payout.payment_type == "Pay")
		.where(payout.docstatus == 1)
		.where(receipt_groups)
		.limit(1)
		.run()
	):
		return {}
	owner = frappe.qb.DocType("Sales Order").as_("refund_order")
	group_total = build_receipt_group_total(payout)
	if for_update:
		lock_receipt_groups(receipts)
		# Keep the MariaDB locking subquery so InnoDB sums the latest committed Receive rows.
		if frappe.db.db_type != "postgres":
			group_total = group_total.for_update()
	query = (
		frappe.qb.from_(payout)
		.select(
			payout.name,
			payout.reference_no,
			payout.party_type,
			payout.party,
			payout.company,
			payout.mode_of_payment,
			payout.paid_amount,
			payout.base_paid_amount,
			payout.posting_date,
			payout.amended_from,
			payout.paid_from_account_currency,
			frappe.qb.from_(owner)
			.select(owner.name)
			.where(refund_order_match(owner, payout))
			.as_("owner_order"),
			group_total.as_("group_base_paid"),
		)
		.where(payout.payment_type == "Pay")
		.where(payout.docstatus == 1)
		.where(receipt_groups)
	)
	if permitted_payments is not None:
		query = query.select(payout.name.isin(permitted_payments).as_("visible"))
	if for_update:
		query = query.for_update()
	else:
		request = frappe.qb.DocType("Gateway Payment Request")
		profile = frappe.qb.DocType("Payment Gateway Profile")
		query = (
			query.left_join(request)
			.on((request.order_ref == payout.reference_no) & (request.ref_doctype == "Sales Order"))
			.left_join(profile)
			.on(profile.name == request.gateway)
			.select(
				Coalesce(OriginalPaymentEntry(payout), payout.name).as_("original_entry"),
				Case().when(is_settled_refund(payout), 1).else_(0).as_("settled"),
				Case().when(is_mirrored_payout(request, profile, payout), 1).else_(0).as_("mirrored"),
			)
		)
	refunds = {}
	for refund in query.run(as_dict=True):
		refund.original = (
			get_refund_entry_original(refund, for_update=True) if for_update else refund.original_entry
		)
		refunds.setdefault(refund_receipt_key(refund), []).append(refund)
	return refunds


def gateway_receipt_match(request, receipt, order_name):
	return (
		(request.ref_docname == order_name)
		& (request.order_ref == receipt.reference_no)
		& (request.gateway == receipt.mode_of_payment)
	)


def read_refunds_by_request(requests, *, for_update=False):
	grouped = {}
	for row in read_gateway_refunds([request.name for request in requests], for_update=for_update):
		grouped.setdefault(row.payment_request, []).append(row)
	return grouped


def group_receipt_payments(payments):
	groups = {}
	for payment in payments:
		groups.setdefault(refund_receipt_key(payment["entry"]), []).append(payment)
	return groups


def convert_amount(amount, currency, rate, target_currency, target_rate):
	return amount if currency == target_currency else amount * rate / target_rate


def payment_amount_in(payment, currency, rate):
	if payment.paid_from_account_currency == currency:
		return flt(payment.paid_amount)
	return flt(payment.base_paid_amount) / rate


def settle_receipt_group(
	group, payouts, request, gateway_refunds, order_name, conversion_rate, currency, *, captures=None
):
	if captures is None:
		captures = [row["entry"] for row in group]

	gateway_only = reserved = 0.0
	gateway_limit = None
	gateway_currency, gateway_rate = currency, 1.0
	owner = gateway = None
	if request:
		owner, gateway = cstr(request.ref_docname), request.gateway
		rows = gateway_refunds.get(request.name, ())
		legacy = set(cstr(request.refund_payment_entries).split(",")) - {""}
		processed_amounts = defaultdict(float)
		for row in rows:
			if row.payment_entry and row.status == "Processed":
				processed_amounts[row.payment_entry] += flt(row.amount)
		processed = processed_amounts.keys() | legacy
		linked = {row.payment_entry for row in rows if row.payment_entry} | legacy
		pending = {row.payment_entry for row in rows if row.status == "Pending"}
		manual = is_manual_refund_gateway(gateway) if any("settled" not in p for p in payouts) else False
		entries = [
			p
			for p in payouts
			if p.get(
				"settled",
				p.original in processed
				or (
					p.original not in pending
					and (p.original not in linked or (not manual and p.mode_of_payment != gateway))
				),
			)
		]
		mirrored = {
			p.name
			for p in entries
			if p.get("mirrored", p.original in processed or (manual and p.original not in linked))
		}
		if receipt := next((row for row in captures if row.mode_of_payment == gateway), None):
			rate = gateway_base_rate(
				request.currency_code,
				request.order_conversion_rate,
				receipt.paid_from_account_currency,
				receipt.source_exchange_rate,
			)
			gateway_currency = request.currency_code or receipt.paid_from_account_currency
			gateway_rate = rate
			booked = sum(
				processed_amounts[p.original]
				if p.original in processed_amounts
				else payment_amount_in(p, gateway_currency, gateway_rate)
				for p in entries
				if p.name in mirrored
			)
			gateway_only = gateway_only_refund(flt(request.refund_amount), booked)
			reserved = sum(flt(row.amount) for row in rows if row.status == "Pending")
			gateway_limit = flt(request.amount) - max(flt(request.refund_amount), booked) - reserved
	else:
		entries = [p for p in payouts if p.get("settled", True)]

	allocated = sum(row["base_amount"] for row in group)
	order_entries = []
	for payout in entries:
		base = refund_allocation(
			flt(payout.base_paid_amount),
			allocated,
			flt(payout.group_base_paid),
			owner=payout.owner_order,
			matches_owner=cstr(payout.owner_order) == order_name,
		)
		if base:
			order_amount = base / conversion_rate
			if payout.paid_from_account_currency == currency:
				order_amount = flt(payout.paid_amount) * base / flt(payout.base_paid_amount)
			order_entries.append((payout, base, order_amount))

	return frappe._dict(
		payouts=entries,
		mirrored=mirrored if request else set(),
		reserved=reserved,
		gateway=gateway,
		gateway_currency=gateway_currency,
		gateway_rate=gateway_rate,
		gateway_limit=gateway_limit,
		entries=order_entries,
		gateway_only=gateway_only,
		order_gateway_only=gateway_only if owner == order_name else 0,
		order_reserved=reserved if owner == order_name else 0,
		gateway_refunded_in_order=convert_amount(
			gateway_only if owner == order_name else 0,
			gateway_currency,
			gateway_rate,
			currency,
			conversion_rate,
		),
	)
