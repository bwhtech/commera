# Copyright (c) 2027, company@bwhstudios.com and Contributors

from html import unescape
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from commera.api.admin import b2b as admin_b2b
from commera.api.admin import customer_emails
from commera.api.storefront import wholesale
from commera.customers.party import get_party
from commera.emails import notifications
from commera.localization import StorefrontLanguages
from commera.tests import test_cart_checkout
from commera.tests.test_market_prices import make_price_list


class TestWholesaleApprovalEmail(IntegrationTestCase):
	create_shopper = test_cart_checkout.TestCartCheckout.create_shopper

	def setUp(self):
		self.addCleanup(frappe.clear_document_cache, "Commera Settings", "Commera Settings")
		self.addCleanup(frappe.db.rollback)
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(setattr, frappe.flags, "mute_emails", frappe.flags.mute_emails)
		frappe.flags.mute_emails = True
		currency = frappe.db.get_value("Company", {}, "default_currency")
		self.price_list = make_price_list(f"ZZ Approval {frappe.generate_hash(length=6)}", currency)
		frappe.db.set_single_value(
			"Commera Settings",
			{"b2b_enabled": 1, "b2b_default_price_list": self.price_list, "store_name": "Loom & Co"},
		)
		notifications.seed_customer_emails()
		self.clear_settings_cache()
		self.buyer = self.create_shopper()
		frappe.set_user(self.buyer)
		wholesale.apply_for_b2b("Loom Studio", "Trade")
		self.customer = get_party().name
		frappe.set_user("Administrator")

	def clear_settings_cache(self):
		frappe.clear_document_cache("Commera Settings", "Commera Settings")

	def save(self, status: str | None = None, **values):
		return admin_b2b.save_customer_b2b(self.customer, status, **values)

	def get_emails(self) -> list:
		return frappe.get_all(
			"Email Queue",
			filters={"reference_doctype": "Customer", "reference_name": self.customer},
			fields=["name", "message"],
			order_by="creation asc",
		)

	def get_recipients(self) -> list[str]:
		return frappe.get_all(
			"Email Queue Recipient",
			filters={"parent": ("in", [row.name for row in self.get_emails()] or [""])},
			pluck="recipient",
		)

	def test_approval_emails_the_buyer_once(self):
		self.assertEqual(self.save("Approved")["emailed_to"], self.buyer)
		self.assertEqual(self.get_recipients(), [self.buyer])
		for values in ({"status": "Approved"}, {"price_list": self.price_list}):
			self.assertIsNone(self.save(**values)["emailed_to"])
		frappe.get_doc("Customer", self.customer).save()
		self.assertEqual(self.get_recipients(), [self.buyer])

	def test_declining_or_removing_access_sends_nothing(self):
		self.assertIsNone(self.save("Rejected")["emailed_to"])
		self.assertEqual(self.get_emails(), [])
		self.save("Approved")
		self.save("Rejected")
		self.assertEqual(len(self.get_emails()), 1)

	def test_the_email_names_the_store_and_links_to_the_wholesale_page_without_prices(self):
		with patch.object(notifications, "deliver_customer_email") as deliver:
			self.save("Approved")
		email, _recipients, context = deliver.call_args.args[:3]
		content = notifications.render_customer_email(email, context)
		html = unescape(content["html"])
		language = StorefrontLanguages.load().default.code.lower()
		self.assertEqual(content["subject"], "Your Loom & Co wholesale account is approved")
		self.assertIn(f"Sign in at Loom & Co with {self.buyer} to see wholesale prices.", html)
		self.assertIn(f"/{language}/b2b/apply", html)
		self.assertNotIn(self.price_list, html)

	def test_the_email_uses_the_customers_store_language(self):
		languages = StorefrontLanguages("en", [("ar", True)])
		frappe.db.set_value("Customer", self.customer, "language", "ar")
		with (
			patch.object(StorefrontLanguages, "load", return_value=languages),
			patch.object(notifications, "deliver_customer_email") as deliver,
		):
			self.save("Approved")
		self.assertTrue(deliver.call_args.args[2]["wholesale_url"].endswith("/ar/b2b/apply"))
		self.assertEqual(deliver.call_args.args[4], "ar")

	def test_a_customer_without_a_login_uses_their_own_address_or_is_skipped(self):
		frappe.db.delete("Portal User", {"parent": self.customer})
		frappe.db.set_value("Customer", self.customer, "email_id", None)
		saved = self.save("Approved")
		self.assertEqual((saved["b2b_status"], saved["emailed_to"]), ("Approved", None))
		self.assertEqual(self.get_emails(), [])
		self.save("Rejected")
		frappe.db.set_value("Customer", self.customer, "email_id", "trade@example.com")
		with patch.object(notifications, "deliver_customer_email") as deliver:
			notifications.send_wholesale_approved_email(frappe.get_doc("Customer", self.customer))
		self.assertEqual(deliver.call_args.args[1], ["trade@example.com"])

	def test_a_turned_off_email_or_a_store_without_an_email_account_sends_nothing(self):
		customer_emails.set_email_enabled("wholesale_approved", False)
		self.clear_settings_cache()
		self.assertIsNone(self.save("Approved")["emailed_to"])
		customer_emails.set_email_enabled("wholesale_approved", True)
		self.clear_settings_cache()
		self.save("Rejected")
		frappe.flags.mute_emails = False
		with patch.object(notifications.EmailAccount, "find_outgoing", return_value=None):
			self.assertIsNone(self.save("Approved")["emailed_to"])
		self.assertEqual(self.get_emails(), [])

	def test_a_failed_email_keeps_the_approval(self):
		with patch.object(notifications, "deliver_customer_email", side_effect=ValueError("broken template")):
			saved = self.save("Approved")
		self.assertEqual((saved["b2b_status"], saved["emailed_to"]), ("Approved", None))
		self.assertEqual(frappe.db.get_value("Customer", self.customer, "commera_b2b_status"), "Approved")

	def test_the_email_has_a_switch_and_a_preview(self):
		row = next(
			row for row in customer_emails.get_customer_emails() if row["email"] == "wholesale_approved"
		)
		self.assertEqual(
			(row["label"], row["enabled"], row["always_on"]), ("Wholesale approved", True, False)
		)
		preview = customer_emails.get_email_preview("wholesale_approved")
		self.assertIn("/b2b/apply", preview["html"])
		self.assertEqual(preview["subject"], "Your Loom & Co wholesale account is approved")
