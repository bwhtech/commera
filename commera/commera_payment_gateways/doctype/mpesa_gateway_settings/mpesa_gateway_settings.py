# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

from urllib.parse import parse_qs, urlsplit

import frappe
from bwh_payments_core.connectors.mpesa.gateway import MpesaGateway
from frappe import _
from frappe.model.document import Document
from frappe.utils.data import cstr


class MpesaGatewaySettings(Document, MpesaGateway):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		business_shortcode: DF.Data
		callback_url: DF.Data | None
		consumer_key: DF.Data
		consumer_secret: DF.Password
		enabled: DF.Check
		online_passkey: DF.Password
		success_url: DF.Data | None
		test_mode: DF.Check
		till_number: DF.Data | None
		transaction_type: DF.Literal["Pay Bill", "Buy Goods"]
		webhook_secret: DF.Password | None
	# end: auto-generated types

	def validate(self):
		if self.enabled and not self.has_webhook_secret():
			self.webhook_secret = frappe.generate_hash(length=32)
		self.validate_mpesa_settings()
		self.validate_callback_url()

	@frappe.whitelist()
	def test_connection(self) -> dict:
		"""Request one OAuth token with the values on the form. Nothing is saved."""
		frappe.only_for("System Manager")
		result = super().test_connection()
		if result["environment"] == "Production":
			message = _("Connected to Safaricom Production.")
		else:
			message = _("Connected to the Daraja sandbox.")
		return {**result, "message": message}

	def has_webhook_secret(self) -> bool:
		raw = cstr(self.webhook_secret).strip()
		if not raw:
			return False
		if set(raw) == {"*"}:
			return bool(self.get_password("webhook_secret", raise_exception=False))
		return True

	def validate_callback_url(self):
		callback_url = cstr(self.callback_url).strip()
		if not callback_url:
			return
		parts = urlsplit(callback_url)
		if parts.scheme not in ("https", "http") or not parts.netloc:
			frappe.throw(_("Callback URL must be a valid HTTP(S) URL."))
		if not self.test_mode and parts.scheme != "https":
			frappe.throw(_("Callback URL must use https:// when Test Mode is disabled."))
		query = parse_qs(parts.query)
		if "token" in query or "reference" in query:
			frappe.throw(_("Callback URL must not include token or reference query parameters."))
