# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils.data import flt

from commera.gift_cards.queries import get_currency_precision

VALID_STATUSES = ("Active", "Scheduled", "Frozen", "Exhausted", "Expired", "Disabled")
VALID_SOURCES = ("Purchased", "Manual", "Refund", "Bulk Import", "Automation")


class CommeraGiftCard(Document):
	def validate(self):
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

	def on_trash(self):
		if frappe.db.exists("Commera Gift Card Transaction", {"gift_card": self.name}):
			frappe.throw(
				_("Gift cards with transaction history cannot be deleted. Disable the gift card instead.")
			)

	@property
	def available_balance(self) -> float:
		precision = get_currency_precision(self.currency)
		return max(flt(flt(self.balance) - flt(self.reserved_amount), precision), 0.0)
