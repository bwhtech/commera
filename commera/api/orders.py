import frappe
from erpnext.accounts.utils import unlink_ref_doc_from_payment_entries
from frappe import _
from frappe.utils import flt

from commera import telemetry
from commera.api.admin.fulfilment import can_record_payment, require_payment_permission
from commera.api.payments import system_user_session
from commera.api.shipping import get_charge_amount
from commera.core import latest_committed_reads
from commera.doc_events.payment_entry import lock_order_gateway_requests, read_order_gateway_requests
from commera.order_access import is_shoppers_order
from commera.payment_gateways.doctype.gateway_payment_request.gateway_payment_request import (
	read_pending_refund_amount,
)
from commera.plugin_events import fire_order_refunded
from commera.utils import update_sales_order_ecommerce_status, validate_document_access


@frappe.whitelist()
def cancel_order(order_id: str):
	with latest_committed_reads():
		gateway_requests = lock_order_gateway_requests(order_id)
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
		gateway_requests = lock_order_gateway_requests(order_id)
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
		if not refund_status["can_refund"]:
			frappe.throw(_("This order cannot be refunded."))

		refund_amount = resolve_refund_amount(
			refund_status["refundable_amount"], amount, refund_status["currency"]
		)

		payments = get_order_payments(order_id, for_update=True)
		if not payments:
			frappe.throw(_("No Payment Entry found for this Sales Order."))
		payment_entry_doc = frappe.get_doc("Payment Entry", payments[0].name, for_update=True)

	# ponytail: single-currency refunds only, revisit when a gateway settles in another currency.
	# The reversal swaps the accounts, so equal currencies are what makes received == paid below.
	if payment_entry_doc.paid_from_account_currency != payment_entry_doc.paid_to_account_currency:
		frappe.throw(_("This payment crossed currencies; refund it from the accounts desk instead."))

	return payment_entry_doc, refund_amount


def submit_refund_payment_entry(order_id: str, payment_entry_doc, refund_amount: float) -> str:
	with system_user_session():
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
				"remarks": f"Refund for Sales Order {order_id}",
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
	}


def get_refund_status(order_id: str | int, *, for_update: bool = False, gateway_requests=None) -> dict:
	"""Refund math for one order. Callers must authorize access first."""
	order = frappe.get_doc("Sales Order", order_id, for_update=for_update)
	payments = get_order_payments(order_id, for_update=for_update)
	if not payments and order.custom_ecommerce_payment_mode == "COD":
		return get_refund_refusal(
			order, _("This order is paid on delivery, so it can be refunded once it has been delivered.")
		)
	if not payments:
		return get_refund_refusal(order, _("No payment has been captured for this order yet."))

	capture = payments[0]
	refund_payment_entries = frappe.db.get_values(
		"Payment Entry",
		{
			"payment_type": "Pay",
			"reference_no": capture.reference_no,
			# Gateways reuse reference numbers across parties; an unscoped match pulls in another's refund.
			"party_type": capture.party_type,
			"party": capture.party,
			"company": capture.company,
			"docstatus": 1,
		},
		"paid_amount",
		pluck=True,
		for_update=for_update,
	)

	# Rounded, or 1.13 + 8.04 + 21.83 sums to 30.999999999999996 and a full refund reads as partial.
	precision = frappe.get_precision("Sales Order", "grand_total", order.currency)
	total_refunded = sum(flt(amount) for amount in refund_payment_entries)
	payable_total = flt(get_charge_amount(order), precision)
	gateway_limit = payable_total
	pending = False
	if gateway_requests is None:
		gateway_requests = read_order_gateway_requests(order_id, for_update=for_update)
	for request in gateway_requests:
		if request.order_ref == capture.reference_no and request.gateway == capture.mode_of_payment:
			reserved = read_pending_refund_amount(request.name, for_update=for_update)
			pending |= reserved > 0
			settled = flt(request.refund_amount)
			# The gateway and ledger can report the same reversal.
			total_refunded = max(total_refunded, settled)
			gateway_limit = min(gateway_limit, flt(request.amount) - settled - reserved)
	total_refunded = flt(total_refunded, precision)
	refundable_amount = flt(min(payable_total - total_refunded, gateway_limit), precision)

	if total_refunded >= payable_total:
		return get_refund_refusal(
			order,
			_("This order has already been refunded in full."),
			total_refunded,
			fully_refunded=True,
			pending=pending,
		)
	if refundable_amount <= 0:
		return get_refund_refusal(order, _("This order cannot be refunded."), total_refunded, pending=pending)

	only_charges = total_refunded >= flt(order.net_total, precision)

	return {
		"can_refund": True,
		"fully_refunded": False,
		"pending": pending,
		"reason": None,
		"currency": order.currency,
		"only_charges": only_charges,
		"amount_refunded": total_refunded,
		"refundable_amount": refundable_amount,
	}


@frappe.whitelist(methods=["GET", "POST"])
def get_sales_order_refund_status(order_id: str):
	validate_document_access("Sales Order", order_id)
	status = get_refund_status(order_id)
	del status["fully_refunded"], status["pending"]
	return {**status, "can_record_payment": can_record_payment(order_id)}
