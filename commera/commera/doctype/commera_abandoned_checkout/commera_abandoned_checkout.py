import frappe
from frappe.model.document import Document
from frappe.utils import cstr, now_datetime


class CommeraAbandonedCheckout(Document):
	def before_insert(self):
		if not self.recovery_token:
			self.recovery_token = frappe.generate_hash(length=32)
		if not self.last_activity_at:
			self.last_activity_at = now_datetime()

	def validate(self):
		if self.email:
			self.email = cstr(self.email).strip().lower()
