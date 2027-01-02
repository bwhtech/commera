# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils.data import flt

from commera.gift_cards.queries import get_currency_precision

VALID_STATUSES = ("Active", "Scheduled", "Frozen", "Exhausted", "Expired", "Disabled")
VALID_SOURCES = ("Purchased", "Manual", "Refund", "Bulk import", "Automation")
LEDGER_OWNED_FIELDS = (
	"last_characters",
	"status",
	"source",
	"company",
	"currency",
	"code_hash",
	"code_secret",
	"public_token",
	"initial_value",
	"balance",
	"reserved_amount",
	"expires_on",
	"frozen_at",
	"disabled_at",
	"status_reason",
	"customer",
	"purchaser_email",
	"send_to_recipient",
	"recipient_name",
	"recipient_email",
	"recipient_message",
	"send_on",
	"recipient_timezone_offset",
	"scheduled_send_at",
	"notification_sent_at",
	"notification_delivered_at",
	"notification_delivery_state",
	"sales_order",
	"sales_order_item",
	"item_code",
	"unit_index",
	"issue_journal_entry",
	"breakage_journal_entry",
)


class CommeraGiftCard(Document):
	def validate(self):
		self._validate_ledger_ownership()
		if self.status not in VALID_STATUSES:
			frappe.throw(_("Invalid gift card status: {0}.").format(self.status))
		if self.source not in VALID_SOURCES:
			frappe.throw(_("Invalid gift card source: {0}.").format(self.source))
		if flt(self.initial_value) <= 0:
			frappe.throw(_("Initial value must be greater than zero."))
		if flt(self.balance) < 0:
			frappe.throw(_("Gift card balance cannot be negative."))
		if flt(self.reserved_amount) < 0:
			frappe.throw(_("Reserved amount cannot be negative."))
		if flt(self.reserved_amount) > flt(self.balance):
			frappe.throw(_("Reserved amount cannot exceed the gift card balance."))

	def _validate_ledger_ownership(self):
		if self.flags.get("_commera_ledger_write"):
			return
		if self.is_new():
			frappe.throw(_("Gift cards must be created through the gift card ledger."))
		previous = self.get_doc_before_save()
		if not previous:
			frappe.throw(_("Gift cards must be updated through the gift card ledger."))
		if previous.status == "Disabled":
			frappe.throw(_("Disabled gift cards cannot be updated."))
		for fieldname in LEDGER_OWNED_FIELDS:
			if self.has_value_changed(fieldname):
				frappe.throw(
					_("Field {0} cannot be edited directly. Use the gift card actions instead.").format(
						fieldname
					)
				)

	def on_trash(self):
		if frappe.db.exists("Commera Gift Card Transaction", {"gift_card": self.name}):
			frappe.throw(
				_("Gift cards with transaction history cannot be deleted. Disable the gift card instead.")
			)

	@property
	def available_balance(self) -> float:
		precision = get_currency_precision(self.currency)
		return max(flt(flt(self.balance) - flt(self.reserved_amount), precision), 0.0)
