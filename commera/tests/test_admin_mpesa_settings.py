# Copyright (c) 2026, company@bwhstudios.com and Contributors

from datetime import datetime
from unittest.mock import patch

import frappe
from bwh_payments_core.connectors import GatewayUnavailableError
from bwh_payments_core.connectors.mpesa.base import MpesaCredentialsError
from bwh_payments_core.connectors.mpesa.stub import StubMpesaClient
from frappe.tests import IntegrationTestCase
from frappe.utils import get_datetime
from frappe.utils.password import get_decrypted_password

from commera.api.admin.payments import (
	get_payment_integrations,
	save_payment_integration,
	test_payment_integration,
)
from commera.api.admin.shipping import get_shipping_integrations
from commera.commera_payment_gateways.readiness import get_mpesa_readiness
from commera.platform.roles import COMMERA_ADMIN
from commera.tests.test_admin_markets import make_user
from commera.tests.test_market_prices import make_price_list
from commera.tests.test_markets import make_market, use_markets

MPESA = "Mpesa Gateway Settings"
SLUG = "m_pesa"
GATEWAY = "M-Pesa"
STORED_KEY = "zz_stored_key"
STORED_SECRET = "zz_stored_secret"
SECURITY_CREDENTIAL = "A" * 342 + "=="


def get_stored(fieldname):
	if fieldname == "consumer_secret":
		return get_decrypted_password(MPESA, MPESA, fieldname, raise_exception=False)
	return frappe.db.get_single_value(MPESA, fieldname)


class MpesaSettingsTestCase(IntegrationTestCase):
	def setUp(self):
		self.addCleanup(frappe.clear_document_cache, MPESA, MPESA)
		self.addCleanup(frappe.db.rollback)
		self.addCleanup(StubMpesaClient.reset)
		StubMpesaClient.reset()
		if frappe.db.exists("Payment Gateway Profile", GATEWAY):
			frappe.db.set_value("Payment Gateway Profile", GATEWAY, "enabled", 0)
		settings = frappe.get_single(MPESA)
		settings.update(
			{
				"enabled": 0,
				"consumer_key": STORED_KEY,
				"consumer_secret": STORED_SECRET,
				"online_passkey": "zz_mpesa_passkey",
				"business_shortcode": "600123",
				"transaction_type": "Pay Bill",
				"till_number": "",
				"test_mode": 1,
			}
		)
		settings.save()
		frappe.clear_document_cache(MPESA, MPESA)

	def accept(self, *credentials):
		StubMpesaClient.accepted_credentials = set(credentials)

	def get_card(self, slug=SLUG):
		return next(card for card in get_payment_integrations() if card["slug"] == slug)

	def is_on(self):
		return bool(frappe.db.get_value("Payment Gateway Profile", GATEWAY, "enabled"))


class TestMpesaTestConnection(MpesaSettingsTestCase):
	def test_typed_keys_are_tested_and_nothing_is_saved(self):
		self.accept(("typed_key", "typed_secret", True))

		result = test_payment_integration(
			SLUG, {"consumer_key": "typed_key", "consumer_secret": "typed_secret", "test_mode": 1}
		)

		self.assertEqual(result["environment"], "Sandbox")
		self.assertEqual(result["message"], "Connected to the Daraja sandbox.")
		self.assertTrue(result["note"])
		self.assertEqual(get_stored("consumer_key"), STORED_KEY)
		self.assertEqual(get_stored("consumer_secret"), STORED_SECRET)
		self.assertNotIn("typed_secret", frappe.as_json(result))

	def test_a_blank_secret_tests_the_stored_secret(self):
		self.accept((STORED_KEY, STORED_SECRET, False))

		result = test_payment_integration(SLUG, {"consumer_secret": "", "test_mode": 0})

		self.assertEqual(result["message"], "Connected to Safaricom Production.")
		self.assertNotIn(STORED_SECRET, frappe.as_json(result))

	def test_a_security_credential_is_refused_without_calling_safaricom(self):
		with self.assertRaises(MpesaCredentialsError) as raised:
			test_payment_integration(SLUG, {"consumer_secret": SECURITY_CREDENTIAL})

		self.assertIn("looks like a Security Credential", str(raised.exception))
		self.assertEqual(StubMpesaClient.token_requests, [])

	def test_production_keys_with_test_mode_on_name_the_mismatch(self):
		self.accept((STORED_KEY, STORED_SECRET, False))

		with self.assertRaises(MpesaCredentialsError) as raised:
			test_payment_integration(SLUG, {"test_mode": 1})

		self.assertIn("These keys belong to a Production app, but Test Mode is on.", str(raised.exception))

	def test_only_a_system_manager_can_test_the_keys(self):
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user(make_user(COMMERA_ADMIN))

		with self.assertRaises(frappe.PermissionError):
			test_payment_integration(SLUG, {})

	def test_only_payment_gateways_with_a_connection_test_offer_it(self):
		cards = {card["slug"]: card for card in get_payment_integrations()}
		shipping_cards = {card["slug"]: card for card in get_shipping_integrations()}

		self.assertTrue(cards["m_pesa"]["can_test_connection"])
		self.assertFalse(cards["stripe"]["can_test_connection"])
		self.assertTrue(shipping_cards["shiprocket"]["can_test_connection"])
		self.assertTrue(shipping_cards["aftership"]["can_test_connection"])
		self.assertFalse(
			any(
				card["can_test_connection"]
				for slug, card in shipping_cards.items()
				if slug not in {"shiprocket", "aftership"}
			)
		)
		with self.assertRaises(frappe.ValidationError):
			test_payment_integration("stripe", {})


class TestMpesaKeysCheckedOnSave(MpesaSettingsTestCase):
	def test_rejected_keys_keep_mpesa_off(self):
		self.accept()

		with self.assertRaises(MpesaCredentialsError) as raised:
			save_payment_integration(SLUG, 1, {})

		self.assertIn("M-Pesa is still off.", str(raised.exception))
		self.assertFalse(self.is_on())

	def test_accepted_keys_turn_mpesa_on(self):
		self.accept((STORED_KEY, STORED_SECRET, True))

		card = save_payment_integration(SLUG, 1, {})

		self.assertTrue(card["enabled"])
		self.assertNotIn("warning", card)
		self.assertEqual(StubMpesaClient.token_requests, ["Sandbox"])

	def test_mpesa_turns_on_with_a_warning_when_safaricom_does_not_answer(self):
		with patch.object(
			StubMpesaClient, "get_access_token", side_effect=GatewayUnavailableError("timeout")
		):
			card = save_payment_integration(SLUG, 1, {})

		self.assertTrue(card["enabled"])
		self.assertEqual(
			card["warning"], "M-Pesa did not answer, so the keys are not tested. Use Test connection later."
		)

	def test_new_keys_on_an_enabled_gateway_are_checked_and_other_edits_are_not(self):
		save_payment_integration(SLUG, 1, {})
		self.accept()
		StubMpesaClient.token_requests.clear()

		save_payment_integration(SLUG, 1, {"business_shortcode": "600124", "consumer_secret": ""})
		self.assertEqual(StubMpesaClient.token_requests, [])

		with self.assertRaises(MpesaCredentialsError) as raised:
			save_payment_integration(SLUG, 1, {"consumer_secret": "zz_new_secret"})

		self.assertIn("Your changes are not saved.", str(raised.exception))
		self.assertEqual(get_stored("consumer_secret"), STORED_SECRET)
		self.assertTrue(self.is_on())


class TestMpesaSettingsLayout(MpesaSettingsTestCase):
	def test_the_card_reports_test_mode(self):
		self.assertTrue(self.get_card()["test_mode"])

		card = save_payment_integration(SLUG, 0, {"test_mode": 0})

		self.assertFalse(card["test_mode"])
		self.assertEqual(card["kind"], "payment")

	def test_test_mode_comes_first_and_the_webhook_secret_is_not_offered(self):
		card = self.get_card()
		fieldnames = [field["fieldname"] for group in card["groups"] for field in group["fields"]]

		self.assertEqual(fieldnames[0], "test_mode")
		self.assertNotIn("webhook_secret", fieldnames)

	def test_a_shortcode_with_letters_is_refused(self):
		with self.assertRaises(frappe.ValidationError) as raised:
			save_payment_integration(SLUG, 0, {"business_shortcode": "60012A"})

		self.assertIn("The Business Shortcode must contain only digits.", str(raised.exception))

	def test_the_sandbox_shortcode_is_refused_without_test_mode(self):
		with self.assertRaises(frappe.ValidationError):
			save_payment_integration(SLUG, 0, {"business_shortcode": "174379", "test_mode": 0})

	def test_the_card_shows_the_last_callback_and_links_the_failed_logs(self):
		frappe.db.delete("Integration Request", {"integration_request_service": "M-Pesa Webhook"})
		self.assertIsNone(self.get_card()["last_callback_at"])
		callback = frappe.get_doc(
			{
				"doctype": "Integration Request",
				"integration_request_service": "M-Pesa Webhook",
				"status": "Completed",
				"data": "{}",
			}
		).insert(ignore_permissions=True)

		card = self.get_card()

		self.assertEqual(
			datetime.fromisoformat(card["last_callback_at"]).replace(tzinfo=None),
			get_datetime(callback.creation),
		)
		self.assertTrue(card["logs_url"].startswith("/app/integration-request?"))
		self.assertIn("status=Failed", card["logs_url"])
		self.assertNotIn(STORED_SECRET, frappe.as_json(card))


class TestMpesaReadiness(MpesaSettingsTestCase):
	def setUp(self):
		super().setUp()
		use_markets(self)

	def test_the_editor_warns_about_rounding_and_a_missing_kes_market(self):
		frappe.db.set_single_value("Global Defaults", "disable_rounded_total", 1)

		self.assertEqual(
			get_mpesa_readiness(),
			[
				{"title": "Turn on rounded totals.", "description": "M-Pesa takes whole shillings only."},
				{"title": "Add a market that sells in KES.", "description": "M-Pesa takes only KES."},
			],
		)

	def test_a_ready_store_has_no_warnings(self):
		frappe.db.set_single_value("Global Defaults", "disable_rounded_total", 0)
		make_market("Kenya", ["Kenya"], "en", ["en"], sale_price_list=make_price_list("Kenya", "KES"))

		self.assertEqual(get_mpesa_readiness(), [])
		self.assertEqual(self.get_card()["readiness"], [])

	def test_other_gateways_have_no_readiness(self):
		self.assertNotIn("readiness", self.get_card("stripe"))
