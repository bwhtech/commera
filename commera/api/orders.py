import frappe
from bwh_payments_core.engine.payment_request import get_original_payment_entry
from erpnext.accounts.utils import unlink_ref_doc_from_payment_entries
from frappe import _
from frappe.utils import cstr, flt

from commera import telemetry
from commera.api.admin.fulfilment import (
	can_record_payment,
	read_orders_payments_batch,
	require_payment_permission,
)
from commera.api.payments import system_user_session
from commera.api.shipping import get_charge_amount
from commera.core import latest_committed_reads
from commera.doc_events.payment_entry import (
	is_manual_refund_gateway,
	read_gateway_requests,
)
from commera.order_access import is_shoppers_order
from commera.payment_gateways.doctype.gateway_payment_request.gateway_payment_request import (
	read_gateway_refunds,
)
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
			submit_refund_payment_entry(order_id, *refund)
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
	return submit_refund_payment_entry(order_id, payment_entry, refund_amount)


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
			frappe.throw(_("This order cannot be refunded."))

		refund_amount = resolve_refund_amount(
			refund_status["refundable_amount"], amount, refund_status["currency"]
		)

		payment_entry_doc = frappe.get_doc("Payment Entry", refund_status["receipt"], for_update=True)

	# ponytail: single-currency refunds only, revisit when a gateway settles in another currency.
	# The reversal swaps the accounts, so equal currencies are what makes received == paid below.
	if payment_entry_doc.paid_from_account_currency != payment_entry_doc.paid_to_account_currency:
		frappe.throw(_("This payment crossed currencies; refund it from the accounts desk instead."))

	return payment_entry_doc, refund_amount


def cancel_failed_refund_entries(reference_no, mode_of_payment):
	"""The gateway engine commits a payout's Pay entry before calling the gateway, so a failed payout
	leaves it submitted. Cancel it before a retry books the same money a second time."""
	if not reference_no:
		return
	entries = frappe.db.get_values(
		"Payment Entry",
		# A payout re-recorded under another mode was paid outside the gateway; keep it.
		{
			"payment_type": "Pay",
			"docstatus": 1,
			"reference_no": reference_no,
			"mode_of_payment": mode_of_payment,
		},
		["name", "amended_from"],
		as_dict=True,
		for_update=True,
	)
	# Gateway Refund rows hold the original entry name, which an amendment does not carry.
	by_original = {get_refund_entry_original(entry): entry.name for entry in entries}
	statuses = {}
	for row in frappe.get_all(
		"Gateway Refund",
		filters={"payment_entry": ["in", list(by_original) or [""]]},
		fields=["payment_entry", "status"],
	):
		statuses.setdefault(row.payment_entry, set()).add(row.status)
	for original in sorted(name for name, found in statuses.items() if found == {"Failed"}):
		frappe.get_doc("Payment Entry", by_original[original], for_update=True).cancel()


def get_refund_entry_original(entry):
	return get_original_payment_entry(entry.name) if entry.amended_from else cstr(entry.name)


def submit_refund_payment_entry(order_id: str, payment_entry_doc, refund_amount: float) -> str:
	with system_user_session():
		cancel_failed_refund_entries(payment_entry_doc.reference_no, payment_entry_doc.mode_of_payment)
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


def get_order_payments(order_id: str | int, *, for_update: bool = False) -> list:
	"""Submitted captures for one order, oldest first. Checkout books the payment against the Sales Invoice
	raised from the order, while a Desk advance references the Sales Order itself - both count."""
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

	if not payment_entry_names:
		return []

	return frappe.db.get_values(
		"Payment Entry",
		{
			"name": ["in", sorted(payment_entry_names)],
			"payment_type": "Receive",
			"docstatus": 1,
		},
		["name", "paid_amount", "reference_no", "mode_of_payment", "party_type", "party", "company"],
		as_dict=True,
		# Ordered so a second gateway attempt cannot change which entry a refund is modelled on.
		order_by="creation asc",
		for_update=for_update,
	)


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
	}


def refund_receipt_key(entry):
	"""Staff may pay a refund back by another mode, so the mode is not part of the match."""
	return tuple(cstr(entry[field]) for field in ("reference_no", "party_type", "party", "company"))


def read_refund_entries(receipts, *, for_update=False):
	references = sorted({cstr(receipt.reference_no) for receipt in receipts})
	if not references:
		return {}
	refunds = {}
	for refund in frappe.db.get_values(
		"Payment Entry",
		{"payment_type": "Pay", "docstatus": 1, "reference_no": ["in", references]},
		[
			"name",
			"reference_no",
			"party_type",
			"party",
			"company",
			"mode_of_payment",
			"paid_amount",
			"base_paid_amount",
			"posting_date",
			"amended_from",
			"remarks",
		],
		as_dict=True,
		for_update=for_update,
	):
		refund.original = get_refund_entry_original(refund)
		refunds.setdefault(refund_receipt_key(refund), []).append(refund)
	return refunds


def read_refund_orders(refunds: dict) -> dict:
	"""The order each refund names in its remarks, kept only when that order belongs to the refund's party."""
	entries = {
		entry.name: entry
		for group in refunds.values()
		for entry in group
		if cstr(entry.remarks).startswith(REFUND_ORDER_REMARK_PREFIX)
	}
	named = {name: cstr(entry.remarks)[len(REFUND_ORDER_REMARK_PREFIX) :] for name, entry in entries.items()}
	if not named:
		return {}
	orders = {
		row.name: row
		for row in frappe.get_all(
			"Sales Order",
			filters={"name": ["in", list(set(named.values()))]},
			fields=["name", "customer", "company"],
		)
	}
	return {
		name: order_name
		for name, order_name in named.items()
		if (order := orders.get(order_name))
		and order.customer == entries[name].party
		and order.company == entries[name].company
	}


def get_receipt_settlement(capture, refund_entries, gateway_requests, gateway_refunds):
	request = next(
		(
			row
			for row in gateway_requests
			if row.order_ref == capture.reference_no and row.gateway == capture.mode_of_payment
		),
		None,
	)
	entries = refund_entries.get(refund_receipt_key(capture), [])
	if not request:
		return sum(flt(entry.paid_amount) for entry in entries), 0.0, None, entries

	rows = gateway_refunds.get(request.name, ())
	reserved = sum(flt(row.amount) for row in rows if row.status == "Pending")
	settled = flt(request.refund_amount)
	# Older payouts were recorded on the request itself; migrated refund rows carry no entry link.
	legacy = {name for name in cstr(request.get("refund_payment_entries")).split(",") if name}
	processed = {row.payment_entry for row in rows if row.status == "Processed"} | legacy
	linked = {row.payment_entry for row in rows if row.payment_entry} | legacy
	if is_manual_refund_gateway(request.gateway):
		entries = [entry for entry in entries if entry.original not in linked or entry.original in processed]
		settled = max(settled, sum(flt(entry.paid_amount) for entry in entries))
	else:
		# A refund paid outside the gateway has no Gateway Refund row; it still settles the receipt.
		failed = linked - processed - {row.payment_entry for row in rows if row.status == "Pending"}
		offline = [
			entry
			for entry in entries
			if entry.original not in linked
			or (entry.original in failed and entry.mode_of_payment != request.gateway)
		]
		settled += sum(flt(entry.paid_amount) for entry in offline)
		entries = [entry for entry in entries if entry.original in processed] + offline

	return settled, reserved, flt(request.amount) - settled - reserved, entries


def read_refunds_by_request(requests, *, for_update=False):
	grouped = {}
	for row in read_gateway_refunds([request.name for request in requests], for_update=for_update):
		grouped.setdefault(row.payment_request, []).append(row)
	return grouped


def settle_receipt_group(group, refund_entries, requests, gateway_refunds):
	payment = group[0]["entry"]
	key = refund_receipt_key(payment)
	entries = refund_entries.get(key, [])
	modes = {row["entry"].mode_of_payment for row in group}
	matches = [
		request
		for request in requests
		if request.order_ref == payment.reference_no and request.gateway in modes
	]
	if not matches:
		return sum(flt(entry.paid_amount) for entry in entries), {}, None, entries, {}

	links = {
		request.name: {
			row.payment_entry for row in gateway_refunds.get(request.name, ()) if row.payment_entry
		}
		| set(cstr(request.refund_payment_entries).split(","))
		for request in matches
	}
	linked = set().union(*links.values())
	settled_entries, gateway_only = {}, {}
	reserved, gateway_limit = {}, None
	for index, request in enumerate(matches):
		# An offline payout belongs to the receipt once, even if several requests match it.
		candidates = [
			entry
			for entry in entries
			if entry.original in links[request.name] or (index == 0 and entry.original not in linked)
		]
		capture = frappe._dict(payment, mode_of_payment=request.gateway)
		settled, pending, limit, eligible = get_receipt_settlement(
			capture, {key: candidates}, [request], gateway_refunds
		)
		settled_entries.update((entry.name, entry) for entry in eligible)
		owner = cstr(request.ref_docname)
		gateway_only[owner] = gateway_only.get(owner, 0) + max(
			settled - sum(flt(entry.paid_amount) for entry in eligible), 0
		)
		reserved[owner] = reserved.get(owner, 0) + pending
		if gateway_limit is None and request.gateway == payment.mode_of_payment:
			gateway_limit = limit
	settled = sum(gateway_only.values()) + sum(flt(entry.paid_amount) for entry in settled_entries.values())
	return settled, reserved, gateway_limit, settled_entries.values(), gateway_only


def lock_receipt_gateway_requests(order_id):
	receipts = [payment.name for payment in get_order_payments(order_id)]
	return read_receipt_gateway_requests(order_id, receipts, for_update=True)


def read_receipt_gateway_requests(order_id, receipt_names, *, for_update=False):
	order_names = {cstr(order_id)}
	if receipt_names:
		references = frappe.db.get_values(
			"Payment Entry Reference",
			{"parent": ["in", receipt_names], "reference_doctype": ["in", ["Sales Order", "Sales Invoice"]]},
			["reference_doctype", "reference_name"],
			as_dict=True,
		)
		order_names.update(row.reference_name for row in references if row.reference_doctype == "Sales Order")
		invoices = {row.reference_name for row in references if row.reference_doctype == "Sales Invoice"}
		if invoices:
			order_names.update(
				frappe.db.get_values(
					"Sales Invoice Item", {"parent": ["in", sorted(invoices)]}, "sales_order", pluck=True
				)
			)
	return read_gateway_requests(sorted(name for name in order_names if name), for_update=for_update)


def get_refund_status(
	order_id: str | int, *, for_update=False, gateway_requests=None, permitted_payments=None
) -> dict:
	"""Refund math for one order. Callers must authorize access first."""
	from commera.api.admin.orders import read_permitted_refunds

	order = frappe.get_doc("Sales Order", order_id, for_update=for_update)
	allocation = read_orders_payments_batch([order_id], orders=[order], for_update=for_update).get(
		cstr(order_id)
	)
	payments = allocation.payments if allocation else []
	if not payments and order.custom_ecommerce_payment_mode == "COD":
		return get_refund_refusal(
			order, _("This order is paid on delivery, so it can be refunded once it has been delivered.")
		)
	if not payments:
		return get_refund_refusal(order, _("No payment has been captured for this order yet."))

	precision = frappe.get_precision("Sales Order", "grand_total", order.currency)
	payable_total = flt(get_charge_amount(order), precision)
	if gateway_requests is None:
		gateway_requests = read_receipt_gateway_requests(
			order_id, [row["id"] for row in payments], for_update=for_update
		)
	refund_entries = read_refund_entries([row["entry"] for row in payments], for_update=for_update)
	refund_orders = read_refund_orders(refund_entries)
	permitted = read_permitted_refunds(refund_entries, permitted_payments)
	gateway_refunds = read_refunds_by_request(gateway_requests, for_update=for_update)
	groups = {}
	for payment in payments:
		groups.setdefault(refund_receipt_key(payment["entry"]), []).append(payment)
	total_refunded = displayed_refunded = 0.0
	pending = False
	receipt, receipt_limit = None, 0.0
	for group in groups.values():
		payment = group[0]["entry"]
		cash = sum(flt(row["entry"].paid_amount) for row in group)
		allocated = sum(row["amount"] for row in group)
		settled, reserved, gateway_limit, entries, gateway_only = settle_receipt_group(
			group, refund_entries, gateway_requests, gateway_refunds
		)
		order_refunded = shown = gateway_only.get(cstr(order_id), 0.0)
		for entry in entries:
			owner = refund_orders.get(entry.name)
			share = int(owner == order.name) if owner else (allocated / cash if cash else 0)
			amount = flt(entry.paid_amount) * share
			order_refunded += amount
			if permitted is None or entry.name in permitted:
				shown += amount
		total_refunded += order_refunded
		displayed_refunded += shown
		receipt_reserved = sum(reserved.values())
		pending |= reserved.get(cstr(order_id), 0) > 0
		limit = min(
			cash - settled - receipt_reserved,
			allocated - order_refunded - reserved.get(cstr(order_id), 0),
		)
		if gateway_limit is not None:
			limit = min(limit, gateway_limit)
		# The oldest receipt with money left is the one a reversal is modelled on.
		if receipt is None and flt(limit, precision) > 0:
			receipt, receipt_limit = payment.entry_name, limit

	total_refunded = flt(total_refunded, precision)
	displayed_refunded = flt(displayed_refunded, precision)
	remaining_captured = flt(allocation.received - total_refunded, precision)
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
	}


@frappe.whitelist(methods=["GET", "POST"])
def get_sales_order_refund_status(order_id: str):
	validate_document_access("Sales Order", order_id)
	if frappe.has_permission("Payment Entry", ptype="read"):
		permitted = frappe.qb.get_query("Payment Entry", fields=["name"], ignore_permissions=False)
	else:
		payment = frappe.qb.DocType("Payment Entry")
		permitted = frappe.qb.from_(payment).select(payment.name).where(payment.name.isnull())
	status = get_refund_status(order_id, permitted_payments=permitted)
	for key in ("fully_refunded", "pending", "remaining_captured", "receipt"):
		del status[key]
	return {**status, "can_record_payment": can_record_payment(order_id)}
