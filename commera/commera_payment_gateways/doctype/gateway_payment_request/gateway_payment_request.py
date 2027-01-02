# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

from contextlib import nullcontext

import frappe
from bwh_payments_core.engine.payment_request import GatewayPaymentRequestMixin
from frappe.model.document import Document
from frappe.utils import flt

from commera.platform.db import latest_committed_reads

RETURN_ENDPOINT = "/api/method/commera.commera_payment_gateways.api.return_from_gateway"


class GatewayPaymentRequest(Document, GatewayPaymentRequestMixin):
	return_endpoint = RETURN_ENDPOINT

	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		amount: DF.Currency
		cancel_url: DF.Data | None
		capture_payment_entry: DF.Link | None
		company: DF.Link | None
		currency_code: DF.Link
		customer_address: DF.Link | None
		customer_email: DF.Data | None
		customer_forenames: DF.Data | None
		customer_phone: DF.Data | None
		customer_ref: DF.Link | None
		customer_surname: DF.Data | None
		erpnext_payment_request: DF.Link | None
		failure_url: DF.Data | None
		gateway: DF.Link
		gateway_transaction_ref: DF.Data | None
		last_webhook_event_id: DF.Data | None
		order_ref: DF.Data | None
		order_url: DF.SmallText | None
		ref_docname: DF.DynamicLink
		ref_doctype: DF.Link
		refund_amount: DF.Currency
		refund_id: DF.SmallText | None
		refund_payment_entries: DF.SmallText | None
		status: DF.Literal[
			"Pending", "Paid", "Not Paid", "Cancelled", "Expired", "Partially Refunded", "Refunded"
		]
		status_reason: DF.SmallText | None
		status_reason_code: DF.Data | None
		success_url: DF.Data | None
	# end: auto-generated types

	@frappe.whitelist()
	def sync_status(self):
		# run_doc_method can build this document from values the browser sent, so read the saved ones.
		self.reload()
		return super().sync_status()

	@frappe.whitelist()
	def sync_refunds(self):
		"""Read access is enough: it only records what the gateway answers, as sync_status does."""
		self.reload()
		frappe.has_permission(self.doctype, "read", self, throw=True)
		self.update_pending_refunds()

	def refund(self, amount: float | None = None, payment_entry: str | None = None) -> dict:
		# The Payment Entry hook supplies the amount in account currency.
		if amount is not None and payment_entry and self.ref_doctype == "Sales Order":
			currency, exchange_rate = frappe.db.get_value(
				"Payment Entry", payment_entry, ["paid_from_account_currency", "source_exchange_rate"]
			) or (None, None)
			if currency and self.currency_code and currency != self.currency_code:
				order_rate = frappe.db.get_value(
					"Sales Order",
					{"name": self.ref_docname, "currency": self.currency_code},
					"conversion_rate",
				)
				if order_rate:
					amount = amount * flt(exchange_rate or 1) / flt(order_rate)
		return super().refund(amount, payment_entry=payment_entry)

	def lock_row(self):
		with latest_committed_reads():
			return super().lock_row()

	def get_pending_refund_amount(self):
		if self.flags.for_update:
			return read_pending_refund_amount(self.name, for_update=True)
		return super().get_pending_refund_amount()


def read_pending_refund_amount(payment_request: str, *, for_update: bool = False) -> float:
	return sum(
		flt(row.amount)
		for row in read_gateway_refunds([payment_request], pending_only=True, for_update=for_update)
	)


def read_gateway_refunds(payment_requests, *, pending_only=False, for_update=False):
	if not payment_requests:
		return ()
	filters = {"payment_request": ["in", payment_requests]}
	if pending_only:
		filters["status"] = "Pending"
	# Gateway callbacks can hold a refund row while waiting for the request row.
	with latest_committed_reads() if for_update else nullcontext():
		return frappe.db.get_values(
			"Gateway Refund",
			filters,
			["payment_request", "payment_entry", "status", "amount"],
			as_dict=True,
			for_update=for_update,
			wait=False,
		)
