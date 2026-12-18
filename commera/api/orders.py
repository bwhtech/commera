from collections import defaultdict

import frappe
from bwh_payments_core.currency import get_minor_unit_exponent
from erpnext.accounts.utils import unlink_ref_doc_from_payment_entries
from frappe import _
from frappe.query_builder import Case
from frappe.query_builder.functions import Coalesce, NullIf, Sum
from frappe.utils import cstr, flt
from pypika.terms import Criterion, ExistsCriterion, Function, Term

from commera import telemetry
from commera.api.admin.fulfilment import (
	can_record_payment,
	read_orders_payments_batch,
	require_payment_permission,
)
from commera.api.payments import system_user_session
from commera.api.shipping import get_charge_amount
from commera.commera_payment_gateways.doctype.gateway_payment_request.gateway_payment_request import (
	read_gateway_refunds,
)
from commera.core import latest_committed_reads
from commera.doc_events.payment_entry import (
	is_manual_refund_gateway,
	read_gateway_requests,
	read_order_gateway_requests,
)
from commera.order_access import is_shoppers_order
from commera.plugin_events import fire_order_refunded
from commera.utils import update_sales_order_ecommerce_status, validate_document_access

REFUND_ORDER_REMARK_PREFIX = "Refund for Sales Order "


@frappe.whitelist()
def cancel_order(order_id: str):
	with latest_committed_reads():
		gateway_requests = lock_receipt_gateway_requests(order_id)
		quotations = frappe.db.get_values(
			"Sales Order Item", {"parent": order_id}, "prevdoc_docname", pluck=True
		)
		if names := sorted({name for name in quotations if name}):
			frappe.db.get_values("Quotation", {"name": ["in", names]}, "name", for_update=True)
		order_doc = frappe.get_doc("Sales Order", order_id, for_update=True)
		validate_can_cancel(order_doc)
		invoice_names = read_order_invoice_names(order_id, for_update=True)
		if invoice_names:
			# A cancellation of another order may already hold its invoice items.
			invoiced_orders = frappe.db.get_values(
				"Sales Invoice Item",
				{"parent": ["in", invoice_names]},
				"sales_order",
				pluck=True,
				for_update=True,
				wait=False,
			)
			if any(name and name != order_id for name in invoiced_orders):
				frappe.throw(
					_("This order shares an invoice with another order. Contact the store to cancel it.")
				)

	cancelling = False
	try:
		refund = None
		if order_doc.custom_ecommerce_payment_mode != "COD":
			refund = get_refund_plan(order_id, gateway_requests=gateway_requests, cancelling=True)

		if invoice_names:
			cancel_order_invoices(invoice_names)
			order_doc.reload()

		order_doc.flags.ignore_permissions = True
		cancelling = True
		# Ownership is checked above. ERPNext's get_item_details checks Item permission directly on
		# submit, which a shopper lacks and ignore_permissions does not reach.
		with system_user_session():
			if order_doc.docstatus == 1:
				order_doc.cancel()
			elif order_doc.docstatus == 0:
				order_doc.submit()
				order_doc.reload()
				order_doc.cancel()
		cancelling = False
		# The on_cancel hook only enqueues this, so the page would reload onto the old status.
		update_sales_order_ecommerce_status(order_id)

		if refund:
			submit_refund_payment_entry(order_id, *refund, gateway_requests=gateway_requests[2])
	except Exception as error:
		# A refusal from the order's own cancel (an app's before_cancel) is meant for the user, not a bug.
		if not (cancelling and isinstance(error, frappe.ValidationError)):
			frappe.log_error(
				title="Order cancellation failed", reference_doctype="Sales Order", reference_name=order_id
			)
		raise


def read_order_invoice_names(order_id, *, for_update=False):
	return sorted(
		set(
			frappe.db.get_values(
				"Sales Invoice Item",
				{"sales_order": order_id, "docstatus": 1},
				"parent",
				pluck=True,
				for_update=for_update,
			)
		)
	)


def cancel_order_invoices(invoice_names):
	with latest_committed_reads(), system_user_session():
		for invoice_name in invoice_names:
			sales_invoice = frappe.get_doc("Sales Invoice", invoice_name, for_update=True)
			unlink_ref_doc_from_payment_entries(sales_invoice)
			sales_invoice.flags.ignore_permissions = True
			sales_invoice.cancel()


def resolve_refund_amount(
	refundable_amount: float, amount: float | None, currency: str | None = None
) -> float:
	"""Clamp a requested refund to what the order still owes back. Only `None` means "the balance":
	a non-numeric post coerces to 0, and `or` would read that as unspecified and pay out the max."""
	precision = frappe.get_precision("Sales Order", "grand_total", currency)
	refundable_amount = flt(refundable_amount, precision)
	refund_amount = refundable_amount if amount is None else flt(amount, precision)

	if refund_amount <= 0 or refund_amount > refundable_amount:
		frappe.throw(_("Refund amount must be between 0 and {0}.").format(refundable_amount))

	return refund_amount


def make_refund_payment_entry(order_id: str, amount: float | None = None) -> str:
	"""Submit the Payment Entry that reverses a paid order. Callers must authorize access first."""
	with latest_committed_reads():
		gateway_requests = lock_receipt_gateway_requests(order_id)
		frappe.db.get_value("Sales Order", order_id, "name", for_update=True)
	payment_entry, refund_amount = get_refund_plan(order_id, amount, gateway_requests=gateway_requests)
	return submit_refund_payment_entry(
		order_id, payment_entry, refund_amount, gateway_requests=gateway_requests[2]
	)


def get_refund_plan(
	order_id: str, amount: float | None = None, *, gateway_requests, cancelling: bool = False
) -> tuple | None:
	"""Plan a reversal while holding the gateway request and Sales Order locks."""
	with latest_committed_reads():
		refund_status = get_refund_status(order_id, for_update=True, gateway_requests=gateway_requests)
		if cancelling:
			if refund_status["pending"]:
				frappe.throw(_("A refund is pending for this order. Try cancelling again when it settles."))
			if refund_status["fully_refunded"]:
				return None
			if refund_status["refundable_amount"] < refund_status["remaining_captured"]:
				frappe.throw(_("This order cannot be fully refunded online. Contact the store to cancel it."))
		if not refund_status["can_refund"]:
			frappe.throw(
				_("This order cannot be refunded. {0}").format(refund_status["reason"])
				if refund_status["reason"] != _("This order cannot be refunded.")
				else refund_status["reason"]
			)

		refund_amount = resolve_refund_amount(
			refund_status["refundable_amount"], amount, refund_status["currency"]
		)

		payment_entry_doc = frappe.get_doc("Payment Entry", refund_status["receipt"], for_update=True)

	# ponytail: single-currency refunds only, revisit when a gateway settles in another currency.
	# The reversal swaps the accounts, so equal currencies are what makes received == paid below.
	if payment_entry_doc.paid_from_account_currency != payment_entry_doc.paid_to_account_currency:
		frappe.throw(_("This payment crossed currencies; refund it from the accounts desk instead."))

	return payment_entry_doc, refund_amount * refund_status["receipt_conversion"]


@latest_committed_reads()
def cancel_failed_refund_entries(capture, gateway_requests):
	"""The gateway engine commits a payout's Pay entry before calling the gateway, so a failed payout
	leaves it submitted. Cancel it before a retry books the same money a second time."""
	requests = [
		row.name
		for row in gateway_requests
		if row.order_ref == capture.reference_no and row.gateway == capture.mode_of_payment
	]
	if not requests:
		return
	entries = frappe.db.get_values(
		"Payment Entry",
		# A payout re-recorded under another mode was paid outside the gateway; keep it.
		{
			"payment_type": "Pay",
			"docstatus": 1,
			"reference_no": capture.reference_no,
			"mode_of_payment": capture.mode_of_payment,
			"party_type": capture.party_type,
			"party": capture.party,
			"company": capture.company,
		},
		["name", "amended_from"],
		as_dict=True,
		for_update=True,
	)
	# Gateway Refund rows hold the original entry name, which an amendment does not carry.
	by_original = {get_refund_entry_original(entry, for_update=True): entry.name for entry in entries}
	statuses = {}
	if not by_original:
		return
	for row in read_gateway_refunds(requests, for_update=True):
		if row.payment_entry in by_original:
			statuses.setdefault(row.payment_entry, set()).add(row.status)
	for original in sorted(name for name, found in statuses.items() if found == {"Failed"}):
		frappe.get_doc("Payment Entry", by_original[original], for_update=True).cancel()


def get_refund_entry_original(entry, *, for_update=False):
	name, amended_from = entry.name, entry.amended_from
	while amended_from:
		name = amended_from
		amended_from = frappe.db.get_value("Payment Entry", name, "amended_from", for_update=for_update)
	return cstr(name)


def submit_refund_payment_entry(
	order_id: str, payment_entry_doc, refund_amount: float, *, gateway_requests=()
) -> str:
	with system_user_session():
		cancel_failed_refund_entries(payment_entry_doc, gateway_requests)
		new_payment_entry = frappe.get_doc(
			{
				"doctype": "Payment Entry",
				"payment_type": "Pay",
				"mode_of_payment": payment_entry_doc.mode_of_payment,
				"party_type": payment_entry_doc.party_type,
				"party": payment_entry_doc.party,
				"company": payment_entry_doc.company,
				"paid_from": payment_entry_doc.paid_to,
				"paid_to": payment_entry_doc.paid_from,
				"paid_amount": refund_amount,
				# validate_mandatory() runs before set_amounts(), so set_received_amount() never gets
				# to derive this and the entry cannot insert. Equal currencies make the two the same.
				"received_amount": refund_amount,
				"reference_no": payment_entry_doc.reference_no,
				"reference_date": frappe.utils.nowdate(),
				"custom_remarks": 1,
				"remarks": f"{REFUND_ORDER_REMARK_PREFIX}{order_id}",
			}
		)
		new_payment_entry.insert(ignore_permissions=True)
		new_payment_entry.submit()

	# Fired here too: cancel_order unlinks the capture first, so the Payment Entry hook can't find the order.
	order = frappe.db.get_value(
		"Sales Order", order_id, ["name", "currency", "conversion_rate"], as_dict=True
	)
	order.refunded_amount = new_payment_entry.received_amount
	fire_order_refunded(new_payment_entry, [order])
	telemetry.capture("refund_issued")
	return new_payment_entry.name


@frappe.whitelist(methods=["POST"])
def create_refund_payment_entry(order_id: str, amount: float | None = None) -> str:
	"""Refund an order from the Sales Order form. Staff who may record payments only."""
	# The Desk dialog's bound is browser-side only; make_refund_payment_entry clamps for real.
	require_payment_permission(order_id)

	return make_refund_payment_entry(order_id, amount)


def validate_can_cancel(order_doc):
	if order_doc.docstatus > 1:
		frappe.throw(_("Order already cancelled!"))

	if order_doc.status == "To Bill":
		frappe.throw(_("Order already shipped!"))

	if order_doc.status == "Completed":
		frappe.throw(_("Order already delivered!"))

	# Locking reads: under REPEATABLE READ a plain read can miss one committed while the order lock waited.
	live = {"against_sales_order": order_doc.name, "docstatus": ["<", 2]}
	if frappe.db.get_value("Delivery Note Item", live, "name", for_update=True):
		frappe.throw(_("This order is already being prepared for shipment."))

	# A carrier booking made straight from the order, with no Delivery Note, would stay live.
	if frappe.db.get_value(
		"Shipment", {"custom_sales_order": order_doc.name, "docstatus": ["<", 2]}, "name", for_update=True
	):
		frappe.throw(_("This order is already being prepared for shipment."))

	if not is_shoppers_order(order_doc):
		frappe.throw(_("Action not allowed"))


def get_order_payments(
	order_id: str | int, *, for_update: bool = False, gateway_requests=None, order=None
) -> list:
	"""Submitted captures for one order, oldest first: those booked against its invoice or the order itself,
	and its gateway captures, which a cancelled invoice no longer references."""
	invoice_names = read_order_invoice_names(order_id, for_update=for_update)

	reference_filters = [{"reference_doctype": "Sales Order", "reference_name": order_id}]
	if invoice_names:
		reference_filters.append(
			{"reference_doctype": "Sales Invoice", "reference_name": ["in", invoice_names]}
		)

	payment_entry_names = set()
	for filters in reference_filters:
		payment_entry_names.update(
			frappe.db.get_values(
				"Payment Entry Reference", filters, "parent", pluck=True, for_update=for_update
			)
		)
	return read_gateway_captures(
		order_id, payment_entry_names, for_update=for_update, gateway_requests=gateway_requests, order=order
	)


def read_gateway_captures(
	order_id, payment_entry_names, *, for_update=False, gateway_requests=None, order=None
):
	if gateway_requests is None:
		gateway_requests = read_order_gateway_requests(order_id, for_update=for_update)
	recorded = {row.capture_payment_entry: row for row in gateway_requests if row.capture_payment_entry}
	payments = read_capture_entries(payment_entry_names | recorded.keys(), for_update=for_update)
	submitted = {entry.name: entry for entry in payments if entry.docstatus == 1}
	for entry in payments:
		if entry.docstatus == 2 and (request := recorded.get(entry.name)):
			if replacement := read_capture_amendment(entry, request, for_update=for_update):
				submitted[replacement.name] = replacement

	matched = {(entry.reference_no, entry.mode_of_payment) for entry in submitted.values()}
	legacy_requests = [
		row
		for row in gateway_requests
		if row.order_ref and not row.capture_payment_entry and (row.order_ref, row.gateway) not in matched
	]
	if legacy_requests:
		order = order or frappe.db.get_value(
			"Sales Order", order_id, ["name", "customer", "company", "docstatus"], as_dict=True
		)
		if order and order.docstatus == 2:
			for entry in read_legacy_gateway_captures(order, legacy_requests, for_update=for_update):
				submitted[entry.name] = entry

	return sorted(submitted.values(), key=lambda entry: (entry.creation, entry.name))


CAPTURE_FIELDS = [
	"name",
	"creation",
	"docstatus",
	"paid_amount",
	"base_paid_amount",
	"paid_from_account_currency",
	"source_exchange_rate",
	"reference_no",
	"mode_of_payment",
	"party_type",
	"party",
	"company",
	"paid_from",
	"paid_to",
]


def read_capture_entries(names, *, for_update=False):
	if not names:
		return []
	return frappe.db.get_values(
		"Payment Entry",
		{"name": ["in", sorted(names)], "payment_type": "Receive", "docstatus": ["in", [1, 2]]},
		CAPTURE_FIELDS,
		as_dict=True,
		order_by="name",
		for_update=for_update,
	)


def read_capture_amendment(original, request, *, for_update=False):
	frontier = [original.name]
	submitted = []
	while frontier:
		children = frappe.db.get_values(
			"Payment Entry",
			{"amended_from": ["in", frontier], "docstatus": ["in", [1, 2]]},
			[*CAPTURE_FIELDS, "payment_type"],
			as_dict=True,
			for_update=for_update,
		)
		frontier = [child.name for child in children if child.docstatus == 2]
		submitted.extend(child for child in children if child.docstatus == 1)

	if len(submitted) != 1:
		return None
	replacement = submitted[0]
	receipt_rate = flt(original.source_exchange_rate) or 1
	request_rate = gateway_base_rate(
		request.currency_code,
		request.order_conversion_rate,
		original.paid_from_account_currency,
		receipt_rate,
	)
	request_remaining = convert_amount(
		flt(request.amount) - flt(request.refund_amount),
		request.currency_code or original.paid_from_account_currency,
		request_rate,
		original.paid_from_account_currency,
		receipt_rate,
	)
	required = min(flt(original.paid_amount), request_remaining)
	if (
		replacement.payment_type == "Receive"
		and refund_receipt_key(replacement) == refund_receipt_key(original)
		and replacement.reference_no == request.order_ref
		and replacement.mode_of_payment == request.gateway
		and (replacement.paid_from, replacement.paid_to) == (original.paid_from, original.paid_to)
		and flt(replacement.paid_amount) >= required
	):
		return replacement
	return None


def verified_refund_amount(payout, request):
	if not request.currency_code or not request.order_conversion_rate:
		return payout.paid_amount
	converted = payout.paid_amount * Coalesce(NullIf(payout.source_exchange_rate, 0), 1)
	return (
		Case()
		.when(
			NullIf(payout.paid_from_account_currency, "").notnull()
			& (payout.paid_from_account_currency != request.currency_code),
			Function(
				"ROUND",
				converted / request.order_conversion_rate,
				get_minor_unit_exponent(request.currency_code),
			),
		)
		.else_(payout.paid_amount)
	)


def read_legacy_gateway_captures(order, requests, *, for_update=False):
	entry = frappe.qb.DocType("Payment Entry")
	payout = frappe.qb.DocType("Payment Entry").as_("payout")
	refund = frappe.qb.DocType("Gateway Refund")
	reference = frappe.qb.DocType("Payment Entry Reference")
	references = frappe.qb.from_(reference).select(reference.name).where(reference.parent == entry.name)
	sessions = Criterion.any(
		(refund.payment_request == request.name)
		& (payout.reference_no == request.order_ref)
		& (payout.mode_of_payment == request.gateway)
		& (refund.amount == verified_refund_amount(payout, request))
		for request in requests
	)
	# Historical payouts store the Pay entry, whose reversal fields identify the original receipt.
	matches = (
		frappe.qb.from_(refund)
		.join(payout)
		.on(payout.name == refund.payment_entry)
		.join(entry)
		.on(
			(entry.reference_no == payout.reference_no)
			& (entry.mode_of_payment == payout.mode_of_payment)
			& (entry.party_type == payout.party_type)
			& (entry.party == payout.party)
			& (entry.company == payout.company)
			& (entry.paid_from == payout.paid_to)
			& (entry.paid_to == payout.paid_from)
		)
		.select(
			refund.payment_request,
			entry.name,
			entry.docstatus,
			Case().when(ExistsCriterion(references), 1).else_(0).as_("allocated"),
		)
		.where(
			sessions
			& (refund.status == "Failed")
			& (payout.payment_type == "Pay")
			& payout.docstatus.isin([1, 2])
			& (payout.remarks == f"{REFUND_ORDER_REMARK_PREFIX}{order.name}")
			& (refund.amount > 0)
			& (entry.creation < payout.creation)
			& (entry.party_type == "Customer")
			& (entry.party == order.customer)
			& (entry.company == order.company)
			& (entry.payment_type == "Receive")
			& entry.docstatus.isin([1, 2])
			& (entry.paid_amount >= payout.paid_amount)
		)
		.run(as_dict=True)
	)
	by_request = {}
	for match in matches:
		by_request.setdefault(match.payment_request, {})[match.name] = match
	names = set()
	for candidates in by_request.values():
		if len(candidates) == 1:
			[capture] = candidates.values()
			if capture.docstatus == 1 and not capture.allocated:
				names.add(capture.name)
	return [entry for entry in read_capture_entries(names, for_update=for_update) if entry.docstatus == 1]


def get_refund_refusal(
	order, reason: str, total_refunded: float = 0.0, *, fully_refunded=False, pending=False
) -> dict:
	"""Carries the same keys as a refundable order, so callers never branch on which shape they got."""
	return {
		"can_refund": False,
		"fully_refunded": fully_refunded,
		"pending": pending,
		"reason": reason,
		"currency": order.currency,
		"only_charges": False,
		"amount_refunded": total_refunded,
		"refundable_amount": 0.0,
		"remaining_captured": 0.0,
		"receipt": None,
		"receipt_conversion": None,
	}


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
		from commera.api.admin.customer_payments import (
			OriginalPaymentEntry,
			is_mirrored_payout,
			is_settled_refund,
		)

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


def payment_read_scope():
	if frappe.has_permission("Payment Entry", ptype="read"):
		return frappe.qb.get_query("Payment Entry", fields=["name"], ignore_permissions=False)
	payment = frappe.qb.DocType("Payment Entry")
	return frappe.qb.from_(payment).select(payment.name).where(payment.name.isnull())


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


def read_matching_receipts(receipts, *, for_update=False):
	if not receipts:
		return {}
	entry = frappe.qb.DocType("Payment Entry")
	with_reference = [row for row in receipts if row.reference_no]
	without_reference = [row.name or row.entry_name for row in receipts if not row.reference_no]
	matches = refund_receipt_groups(entry, with_reference) if with_reference else None
	if without_reference:
		matches = (
			entry.name.isin(without_reference)
			if matches is None
			else matches | entry.name.isin(without_reference)
		)
	query = (
		frappe.qb.from_(entry)
		.select(
			entry.name,
			entry.reference_no,
			entry.party_type,
			entry.party,
			entry.company,
			entry.mode_of_payment,
			entry.source_exchange_rate,
			entry.paid_amount,
			entry.paid_from_account_currency,
			entry.base_paid_amount,
		)
		.where(entry.payment_type == "Receive")
		.where(entry.docstatus == 1)
		.where(matches)
		.orderby(entry.creation, entry.name)
	)
	if for_update:
		query = query.for_update()
	groups = {}
	for row in query.run(as_dict=True):
		groups.setdefault(refund_receipt_key(row), []).append(row)
	return groups


def lock_receipt_gateway_requests(order_id):
	groups = read_matching_receipts(get_order_payments(order_id))
	receipt_names = {row.name for group in groups.values() for row in group}
	order_names = read_receipt_orders(order_id, receipt_names)
	requests = {row.name: row for row in read_gateway_requests(sorted(order_names), for_update=True)}
	references = {key[0] for key in groups if key[0]}
	if references:
		requests.update(
			(row.name, row) for row in read_gateway_requests((), for_update=True, references=references)
		)
	return groups, order_names, list(requests.values())


def read_receipt_orders(order_id, receipt_names, *, for_update=False):
	order_names = {cstr(order_id)}
	if receipt_names:
		references = frappe.db.get_values(
			"Payment Entry Reference",
			{
				"parent": ["in", sorted(receipt_names)],
				"reference_doctype": ["in", ["Sales Order", "Sales Invoice"]],
			},
			["reference_doctype", "reference_name"],
			as_dict=True,
			for_update=for_update,
		)
		order_names.update(row.reference_name for row in references if row.reference_doctype == "Sales Order")
		invoices = {row.reference_name for row in references if row.reference_doctype == "Sales Invoice"}
		if invoices:
			order_names.update(
				frappe.db.get_values(
					"Sales Invoice Item",
					{"parent": ["in", sorted(invoices)]},
					"sales_order",
					pluck=True,
					for_update=for_update,
					wait=False,
				)
			)
	return order_names - {"", None}


def refund_payments(order, allocation, requests, *, for_update=False):
	payments = list(allocation.payments) if allocation else []
	if not requests:
		return payments
	allocated_ids = {row["id"] for row in payments}
	captures = read_gateway_captures(
		order.name, allocated_ids, for_update=for_update, gateway_requests=requests, order=order
	)
	recovered = {row.name: row for row in captures if row.name not in allocated_ids}
	if recovered:
		# A verified capture can replace a missing reference after cancellation or amendment.
		# Existing allocations remain authoritative, including allocations to other orders.
		allocated_elsewhere = frappe.db.get_values(
			"Payment Entry Reference",
			{"parent": ["in", sorted(recovered)]},
			"parent",
			pluck=True,
			for_update=for_update,
		)
		for name in allocated_elsewhere:
			recovered.pop(name, None)
		rate = flt(order.conversion_rate) or 1
		for row in recovered.values():
			base = flt(row.base_paid_amount)
			amount = flt(row.paid_amount) if row.paid_from_account_currency == order.currency else base / rate
			row.entry_name = row.name
			payments.append(
				{
					"id": row.name,
					"entry": row,
					"base_amount": base,
					"amount": amount,
					"at": cstr(row.creation),
				}
			)
		payments.sort(key=lambda row: (row["at"], row["id"]))
	return payments


def receipt_refund_limit(payment, captures, balance, order_currency, order_rate):
	"""Cap a reversal in the receipt currency, then express its limit in order currency."""
	mode = payment.mode_of_payment
	currency = payment.paid_from_account_currency
	rate = flt(payment.source_exchange_rate) or 1
	conversion = convert_amount(1, order_currency, order_rate, currency, rate)
	cash = sum(payment_amount_in(row, currency, rate) for row in captures)
	mode_cash = sum(payment_amount_in(row, currency, rate) for row in captures if row.mode_of_payment == mode)
	used = sum(payment_amount_in(row, currency, rate) for row in balance.payouts)
	mode_used = sum(
		payment_amount_in(row, currency, rate)
		for row in balance.payouts
		if (balance.gateway if row.name in balance.mirrored else row.mode_of_payment) == mode
	)
	gateway_used = convert_amount(
		balance.gateway_only + balance.reserved,
		balance.gateway_currency,
		balance.gateway_rate,
		currency,
		rate,
	)
	mode_remaining = mode_cash - mode_used
	if mode == balance.gateway and balance.gateway_limit is not None:
		gateway_remaining = convert_amount(
			balance.gateway_limit, balance.gateway_currency, balance.gateway_rate, currency, rate
		)
		mode_remaining = min(mode_remaining - gateway_used, gateway_remaining)
	return min(cash - used - gateway_used, mode_remaining) / conversion, conversion


def get_refund_status(
	order_id: str | int, *, for_update=False, gateway_requests=None, permitted_payments=None
) -> dict:
	"""Refund math for one order. Callers must authorize access first."""
	order = frappe.get_doc("Sales Order", order_id, for_update=for_update)
	captures = None
	if gateway_requests is None:
		requests = read_order_gateway_requests(order_id, for_update=for_update)
	else:
		locked_groups, locked_orders, requests = gateway_requests
		discovered = [row for group in locked_groups.values() for row in group]
		# Two orders sharing a reference should lock the same receipt rows before allocating their own.
		captures = read_matching_receipts(discovered, for_update=for_update)
	allocation = read_orders_payments_batch([order_id], orders=[order], for_update=for_update).get(
		cstr(order_id)
	)
	order_requests = [row for row in requests if cstr(row.ref_docname) == cstr(order_id)]
	payments = refund_payments(order, allocation, order_requests, for_update=for_update)
	if not payments and order.custom_ecommerce_payment_mode == "COD":
		return get_refund_refusal(
			order, _("This order is paid on delivery, so it can be refunded once it has been delivered.")
		)
	if not payments:
		if any(row.capture_payment_entry for row in order_requests):
			return get_refund_refusal(
				order, _("The recorded gateway receipt has no verified submitted replacement.")
			)
		if order.docstatus == 2 and any(row.order_ref for row in order_requests):
			return get_refund_refusal(
				order, _("The gateway receipt for this cancelled order could not be verified.")
			)
		return get_refund_refusal(order, _("No payment has been captured for this order yet."))

	precision = frappe.get_precision("Sales Order", "grand_total", order.currency)
	payable_total = flt(get_charge_amount(order), precision)
	if captures is None:
		captures = read_matching_receipts([row["entry"] for row in payments])
		references = {key[0] for key in captures if key[0]}
		requests = read_gateway_requests((), references=references) if references else ()
	else:
		receipt_names = {row.name for group in captures.values() for row in group}
		locked_receipts = {row.name for row in discovered}
		order_names = read_receipt_orders(order_id, receipt_names, for_update=for_update)
		if (
			receipt_names - locked_receipts
			or order_names - locked_orders
			or any(row["id"] not in receipt_names for row in payments)
		):
			frappe.throw(_("Payments changed while preparing the refund. Please try again."))
	refund_entries = read_refund_entries(
		[row["entry"] for row in payments], for_update=for_update, permitted_payments=permitted_payments
	)
	gateway_refunds = read_refunds_by_request(requests, for_update=for_update)
	requests_by_ref = {row.order_ref: row for row in requests}
	rate = flt(order.conversion_rate) or 1
	total_refunded = displayed_refunded = 0.0
	pending = False
	receipt, receipt_limit, receipt_conversion = None, 0.0, None
	for key, group in group_receipt_payments(payments).items():
		payouts = refund_entries.get(key, ())
		group_captures = captures.get(key) or [row["entry"] for row in group]
		balance = settle_receipt_group(
			group,
			payouts,
			requests_by_ref.get(key[0]),
			gateway_refunds,
			cstr(order_id),
			rate,
			order.currency,
			captures=group_captures,
		)
		group_refunded = balance.gateway_refunded_in_order + sum(amount for _, _, amount in balance.entries)
		total_refunded += group_refunded
		displayed_refunded += balance.gateway_refunded_in_order + sum(
			amount for entry, _, amount in balance.entries if entry.get("visible", True)
		)
		pending |= balance.order_reserved > 0
		order_pending = convert_amount(
			balance.order_reserved, balance.gateway_currency, balance.gateway_rate, order.currency, rate
		)
		group_remaining = sum(row["amount"] for row in group) - group_refunded - order_pending
		if receipt is not None:
			continue
		for row in group:
			payment = row["entry"]
			limit, conversion = receipt_refund_limit(payment, group_captures, balance, order.currency, rate)
			if flt(min(limit, group_remaining), precision) > 0:
				receipt, receipt_limit = payment.entry_name, min(limit, group_remaining)
				receipt_conversion = conversion
				break

	total_refunded = flt(total_refunded, precision)
	displayed_refunded = flt(displayed_refunded, precision)
	remaining_captured = flt(sum(row["amount"] for row in payments) - total_refunded, precision)
	refundable_amount = flt(min(payable_total - total_refunded, remaining_captured, receipt_limit), precision)

	if remaining_captured <= 0:
		return get_refund_refusal(
			order,
			_("This order has already been refunded in full."),
			displayed_refunded,
			fully_refunded=True,
			pending=pending,
		)
	if refundable_amount <= 0:
		refusal = get_refund_refusal(
			order, _("This order cannot be refunded."), displayed_refunded, pending=pending
		)
		return {**refusal, "remaining_captured": remaining_captured}

	only_charges = total_refunded >= flt(order.net_total, precision)

	return {
		"can_refund": True,
		"fully_refunded": False,
		"pending": pending,
		"reason": None,
		"currency": order.currency,
		"only_charges": only_charges,
		"amount_refunded": displayed_refunded,
		"refundable_amount": refundable_amount,
		"remaining_captured": remaining_captured,
		"receipt": receipt,
		"receipt_conversion": receipt_conversion,
	}


@frappe.whitelist(methods=["GET", "POST"])
def get_sales_order_refund_status(order_id: str):
	validate_document_access("Sales Order", order_id)
	status = get_refund_status(order_id, permitted_payments=payment_read_scope())
	for key in ("fully_refunded", "pending", "remaining_captured", "receipt", "receipt_conversion"):
		del status[key]
	return {**status, "can_record_payment": can_record_payment(order_id)}
