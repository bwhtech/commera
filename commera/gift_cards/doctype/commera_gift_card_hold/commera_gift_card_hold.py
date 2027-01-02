# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils.data import flt

VALID_HOLD_STATUSES = ("Active", "Captured", "Released", "Expired")


class CommeraGiftCardHold(Document):
	def validate(self):
		if not self.flags.get("_commera_hold_write"):
			frappe.throw(_("Gift card holds are managed automatically during checkout."))
		if self.status not in VALID_HOLD_STATUSES:
			frappe.throw(_("Invalid gift card hold status: {0}.").format(self.status))
		if flt(self.amount) <= 0:
			frappe.throw(_("Hold amount must be greater than zero."))
