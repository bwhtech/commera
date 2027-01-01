import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils.data import cstr

from commera.commera_payment_gateways.connectors import PROFILE_DOCTYPE


class GatewaySettings(Document):
	"""What the settings of every built-in gateway share: when it may turn on, and what turning it off does."""

	def validate(self):
		if self.enabled and self.meta.has_field("webhook_secret") and not self.has_webhook_secret():
			frappe.throw(_("Fill in {0} before enabling {1}").format(_("Webhook Secret"), self.label))

	def on_update(self):
		if not self.enabled and self.has_value_changed("enabled"):
			self.disable_profiles()

	def has_webhook_secret(self) -> bool:
		secret = cstr(self.webhook_secret).strip()
		if secret and self.is_dummy_password(secret):
			return bool(self.get_password("webhook_secret", raise_exception=False))
		return bool(secret)

	def disable_profiles(self):
		"""Checkout offers a gateway by its profile, so turning off the settings alone would keep it on sale."""
		for name in frappe.get_all(
			PROFILE_DOCTYPE, filters={"gateway_settings": self.doctype, "enabled": 1}, pluck="name"
		):
			disable_profile(name)


def disable_profile(name: str):
	# Saved as a document: the profile's own hooks clear the gateways that checkout has cached.
	profile = frappe.get_doc(PROFILE_DOCTYPE, name)
	profile.enabled = 0
	profile.save()
