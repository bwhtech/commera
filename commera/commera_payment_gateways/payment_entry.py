import frappe
from bwh_payments_core.engine.payment_request import REFUNDABLE_STATUSES, refund_on_payment_entry

from commera.commera_payment_gateways.connectors import PROFILE_DOCTYPE
from commera.events.order_events import on_payment_entry_submit
from commera.platform.db import latest_committed_reads


def on_submit(doc, method=None):
	# M-Pesa reversals happen in the Daraja portal and are recorded as manual Payment Entries.
	if not is_manual_refund_gateway(doc.get("mode_of_payment")):
		refund_on_payment_entry(doc)
	on_payment_entry_submit(doc)


def is_manual_refund_gateway(mode_of_payment: str | None) -> bool:
	if not mode_of_payment:
		return False
	return (
		frappe.get_cached_value(PROFILE_DOCTYPE, mode_of_payment, "gateway_settings")
		== "Mpesa Gateway Settings"
	)


def refund_gateway(receipt, *, for_update=False):
	"""Match the request the payment engine will use on submission, even for an offline-labelled order."""
	if (
		not receipt.reference_no
		or not receipt.mode_of_payment
		or is_manual_refund_gateway(receipt.mode_of_payment)
	):
		return None
	name = frappe.db.get_value("Gateway Payment Request", {"order_ref": receipt.reference_no}, "name")
	if not name:
		return None
	request = frappe.db.get_value(
		"Gateway Payment Request",
		{"name": name, "status": ["in", REFUNDABLE_STATUSES]},
		["name", "gateway"],
		as_dict=True,
		for_update=for_update,
	)
	return request.name if request and request.gateway == receipt.mode_of_payment else None


def read_order_gateway_requests(order_id, *, for_update=False):
	# Gateway Payment Request → Quotation → Sales Order → accounting rows.
	return read_gateway_requests([order_id], for_update=for_update)


def read_gateway_requests(order_ids, *, for_update=False, references=()):
	request = frappe.qb.DocType("Gateway Payment Request")
	order = frappe.qb.DocType("Sales Order")
	order_rate = (
		frappe.qb.from_(order)
		.select(order.conversion_rate)
		.where((order.name == request.ref_docname) & (order.currency == request.currency_code))
	)
	query = frappe.qb.from_(request).where(request.ref_doctype == "Sales Order")
	if references:
		query = query.where(request.order_ref.isin(sorted(references)))
	else:
		query = query.where(request.ref_docname.isin(order_ids))
	if for_update:
		names = query.select(request.name).run(pluck=True)
		if not names:
			return ()
		query = frappe.qb.from_(request).where(request.name.isin(names)).for_update()
	return (
		query.select(
			request.name,
			request.ref_docname,
			request.gateway,
			request.order_ref,
			request.amount,
			request.refund_amount,
			request.refund_payment_entries,
			request.capture_payment_entry,
			request.currency_code,
			order_rate.as_("order_conversion_rate"),
		)
		.orderby(request.name)
		.run(as_dict=True)
	)


def lock_order_gateway_requests(order_id):
	return read_order_gateway_requests(order_id, for_update=True)


class OrderPaymentEntry:
	def load_doc_before_save(self, *, raise_exception=False):
		if self.docstatus in (1, 2):
			with latest_committed_reads():
				orders = sorted(payment_order_names(self))
				if self.payment_type == "Pay":
					for order_id in orders:
						lock_order_gateway_requests(order_id)
				for order_id in orders:
					frappe.db.get_value("Sales Order", order_id, "name", for_update=True)
				return super().load_doc_before_save(raise_exception=raise_exception)
		return super().load_doc_before_save(raise_exception=raise_exception)


def payment_order_names(payment):
	orders = {row.reference_name for row in payment.references if row.reference_doctype == "Sales Order"}
	invoices = {row.reference_name for row in payment.references if row.reference_doctype == "Sales Invoice"}
	if invoices:
		orders.update(
			frappe.db.get_values(
				"Sales Invoice Item",
				{"parent": ["in", sorted(invoices)]},
				"sales_order",
				pluck=True,
			)
		)
	if payment.payment_type == "Pay" and payment.reference_no and payment.mode_of_payment:
		orders.update(
			frappe.db.get_values(
				"Gateway Payment Request",
				{
					"order_ref": payment.reference_no,
					"gateway": payment.mode_of_payment,
					"ref_doctype": "Sales Order",
				},
				"ref_docname",
				pluck=True,
			)
		)
	return {name for name in orders if name}
