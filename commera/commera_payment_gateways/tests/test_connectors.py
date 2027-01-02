from unittest.mock import patch

import frappe
from frappe.handler import run_doc_method
from frappe.model.base_document import get_controller
from frappe.tests import IntegrationTestCase

from commera.commera_payment_gateways import connectors
from commera.plugins.providers import ProviderNotRegisteredError
from commera.tests.test_order_access import make_staff_user

GATEWAY_SETTINGS = [
	"Razorpay Gateway Settings",
	"Stripe Gateway Settings",
	"Telr Gateway Settings",
	"Tabby Gateway Settings",
	"Mpesa Gateway Settings",
]


class TestPaymentConnectors(IntegrationTestCase):
	def test_commera_offers_its_built_in_gateways(self):
		self.assertEqual(connectors.get_connector_doctypes(), GATEWAY_SETTINGS)

	def test_each_single_declares_every_field_its_connector_reads(self):
		for doctype in GATEWAY_SETTINGS:
			missing = [
				field
				for field in get_controller(doctype).credential_fields
				if not frappe.get_meta(doctype).has_field(field)
			]
			self.assertEqual(missing, [], doctype)

	def test_a_registered_doctype_that_is_not_a_gateway_stops_the_migrate(self):
		get_hooks = frappe.get_hooks

		def get_hooks_with(hook=None, *args, **kwargs):
			if hook == "commera_hooks":
				return {
					**get_hooks(hook, *args, **kwargs),
					connectors.KIND: [*GATEWAY_SETTINGS, "Commera Settings"],
				}
			return get_hooks(hook, *args, **kwargs)

		with (
			patch.object(frappe, "get_hooks", side_effect=get_hooks_with),
			self.assertRaises(ProviderNotRegisteredError),
		):
			connectors.validate_connectors()

	def test_bwh_payments_cannot_be_installed_alongside_commera(self):
		self.assertIn(
			"commera.commera_payment_gateways.connectors.refuse_bwh_payments",
			frappe.get_hooks("before_app_install"),
		)
		with self.assertRaises(frappe.ValidationError):
			connectors.refuse_bwh_payments("bwh_payments")
		connectors.refuse_bwh_payments("hrms")

	def test_a_user_who_can_only_read_the_settings_cannot_call_the_gateway(self):
		telr = "Telr Gateway Settings"
		user = make_staff_user("Accounts User")
		self.addCleanup(frappe.db.rollback)
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.share.add(telr, telr, user, read=1)
		frappe.set_user(user)

		with self.assertRaises(frappe.PermissionError):
			run_doc_method("get_account_information", dt=telr)
