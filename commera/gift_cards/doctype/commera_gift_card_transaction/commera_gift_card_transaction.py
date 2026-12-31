# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils.data import cstr, flt, now_datetime

VALID_TRANSACTION_TYPES = (
	"Issue",
	"Redeem",
	"Refund",
	"Credit",
	"Debit",
	"Expire",
	"Disable",
	"Unredeemed balance",
)


class CommeraGiftCardTransaction(Document):
	def before_validate(self):
		# Keep empty idempotency keys NULL so MariaDB unique indexes allow multiple unkeyed rows.
		if not cstr(self.idempotency_key).strip():
			self.idempotency_key = None
		if not self.processed_at:
			self.processed_at = now_datetime()

	def before_save(self):
		if not self.is_new():
			frappe.throw(_("Gift card transactions are immutable and cannot be modified."))

	def validate(self):
		if self.transaction_type not in VALID_TRANSACTION_TYPES:
			frappe.throw(_("Invalid gift card transaction type: {0}.").format(self.transaction_type))
		if flt(self.balance_after) < 0:
			frappe.throw(_("Balance after transaction cannot be negative."))

	def on_trash(self):
		frappe.throw(_("Gift card transactions are immutable and cannot be deleted."))
