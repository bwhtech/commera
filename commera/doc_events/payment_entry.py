import frappe
from bwh_payments_core.engine.payment_request import refund_on_payment_entry

from commera.core import latest_committed_reads
from commera.payment_gateways.connectors import PROFILE_DOCTYPE
from commera.plugin_events import on_payment_entry_submit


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


def read_order_gateway_requests(order_id, *, for_update=False):
	# Gateway Payment Request → Quotation → Sales Order → accounting rows.
	return read_gateway_requests([order_id], for_update=for_update)


def read_gateway_requests(order_ids, *, for_update=False):
	filters = {"ref_doctype": "Sales Order", "ref_docname": ["in", order_ids]}
	if for_update:
		names = frappe.db.get_values("Gateway Payment Request", filters, pluck=True)
		if not names:
			return ()
		filters = {"name": ["in", names]}
	return frappe.db.get_values(
		"Gateway Payment Request",
		filters,
		[
			"name",
			"ref_docname",
			"gateway",
			"order_ref",
			"amount",
			"refund_amount",
			"refund_payment_entries",
			"capture_payment_entry",
		],
		as_dict=True,
		for_update=for_update,
		order_by="name",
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
