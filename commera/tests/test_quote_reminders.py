# Copyright (c) 2026, company@bwhstudios.com and Contributors

from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import frappe
from frappe.automation_engine import runner
from frappe.automation_engine.queue import QUEUE, WAITING_STATES
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, nowdate

from commera.api.admin import automations
from commera.api.admin import b2b as admin_b2b
from commera.api.storefront import wholesale as b2b_api
from commera.checkout.cod import COD_PAYMENT_MODE
from commera.checkout.payments import resolve_checkout_payment
from commera.platform.compat import _make_sales_order
from commera.sdk import cart as cart_sdk
from commera.storefront.cache import bump_party
from commera.tests import test_b2b_quotes, test_cart_checkout
from commera.tests.test_admin_orders import ensure_fiscal_year
from commera.tests.test_market_prices import make_price_list
from commera.tests.test_order_access import make_staff_user

FLOW = "Automation Flow"
RUN = "Automation Run"
OLD_FILTERS = [["status", "=", "Open"], ["order_type", "=", "Sales"]]
OLD_EMAIL = {
	"subject": "Following up on your quote {{ doc.name }}",
	"heading": "Your wholesale quote is still waiting",
	"message": "Hi {{ doc.customer_name }},\n\nJust checking in on quote {{ doc.name }}.",
	"button_label": "Visit store",
	"button_url": "/",
}


class QuoteReminderTestCase(IntegrationTestCase):
	create_shopper = test_cart_checkout.TestCartCheckout.create_shopper
	create_item = test_cart_checkout.TestCartCheckout.create_item
	publish_variant = test_b2b_quotes.TestB2BQuotes.publish_variant
	set_price = test_b2b_quotes.TestB2BQuotes.set_price
	set_settings = test_b2b_quotes.TestB2BQuotes.set_settings
	make_approved_buyer = test_b2b_quotes.TestB2BQuotes.make_approved_buyer
	make_address = test_b2b_quotes.TestB2BQuotes.make_address

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		settings = frappe.get_cached_doc("Commera Settings")
		cls.default_price_list = settings.get_default_price_list()
		cls.sale_price_list = settings.get_sale_price_list()
		cls.warehouse = settings.ecommerce_warehouse
		cls.company = settings.company or frappe.db.get_single_value("Global Defaults", "default_company")
		cls.currency = frappe.db.get_value("Price List", cls.default_price_list, "currency")
		ensure_fiscal_year()

	def setUp(self):
		self.addCleanup(setattr, frappe.flags, "mute_emails", frappe.flags.mute_emails)
		frappe.flags.mute_emails = True
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(frappe.clear_document_cache, "Commera Settings", "Commera Settings")
		self.addCleanup(self.clear_flow_cache)
		self.addCleanup(frappe.db.rollback)
		wholesale_list = make_price_list(f"ZZ Reminder {frappe.generate_hash(length=5)}", self.currency)
		self.item = self.create_item(sale_rate=100.0, stock_qty=500.0)
		self.set_price(self.item, wholesale_list, 75.0)
		self.publish_variant(self.item)
		self.set_settings(
			b2b_enabled=1,
			b2b_allow_quotes=1,
			b2b_default_price_list=wholesale_list,
			b2b_require_po_number=0,
			cod_enabled=1,
			cod_charge=0,
		)
		self.buyer, self.customer = self.make_approved_buyer()
		self.make_address(self.customer, "Trade", "1 Trade St", billing=True, shipping=True)
		frappe.set_user("Administrator")

	def clear_flow_cache(self):
		from frappe.automation_engine.registry import clear_automation_cache

		clear_automation_cache("Quotation")

	def install_flow(self, user: str = "Administrator"):
		frappe.set_user(user)
		created = automations.create_automation_from_template("b2b_quote_followup")
		automations.set_automation_enabled(created["name"], 1)
		frappe.set_user("Administrator")
		return frappe.get_doc(FLOW, created["name"])

	def install_old_flow(self, *, enabled: int = 1, filters=OLD_FILTERS, wait: int = 3, **email):
		"""A copy saved from the template as it shipped before wholesale reminders were narrowed."""
		return frappe.get_doc(
			{
				"doctype": FLOW,
				"title": f"B2B quote follow-up {frappe.generate_hash(length=5)}",
				"document_type": "Quotation",
				"trigger_type": "Doc Submitted",
				"enabled": enabled,
				"filters": frappe.as_json(filters),
				"revalidate_on_run": 1,
				"run_as": "Automation User",
				"automation_user": "Administrator",
				"stop_on_error": 1,
				"actions": [
					{
						"step_key": "wait_three_days",
						"step_type": "Wait",
						"target": "trigger",
						"params": frappe.as_json({"value": wait, "unit": "Days"}),
					},
					{
						"step_key": "send_quote_reminder",
						"step_type": "Action",
						"action_type": "SendStoreEmail",
						"target": "trigger",
						"params": frappe.as_json({**OLD_EMAIL, **email}),
					},
				],
			}
		).insert()

	def request_quote(self) -> str:
		frappe.set_user(self.buyer)
		cart_sdk.add_lines([{"item_code": self.item, "qty": 1}])
		name = b2b_api.request_quote()["name"]
		frappe.set_user("Administrator")
		return name

	def send_quote(self) -> str:
		return admin_b2b.send_quote(self.request_quote())["name"]

	def make_erp_quotation(self) -> str:
		quotation = frappe.get_doc(
			{
				"doctype": "Quotation",
				"quotation_to": "Customer",
				"party_name": self.customer,
				"company": self.company,
				"order_type": "Sales",
				"valid_till": add_days(nowdate(), 14),
				"items": [{"item_code": self.item, "qty": 1, "rate": 100}],
			}
		).insert()
		quotation.db_set("contact_email", self.buyer)
		quotation.submit()
		return quotation.name

	def accept_quote(self, name: str):
		frappe.set_user(self.buyer)
		b2b_api.start_quote_payment(name, COD_PAYMENT_MODE)
		resolve_checkout_payment(name, COD_PAYMENT_MODE)
		frappe.set_user("Administrator")

	def run_due(self, flow) -> list[dict]:
		"""Run every waiting row as the timer would, and return the emails it tried to send."""
		rows = frappe.get_all(
			QUEUE,
			{"automation": flow.name, "status": ("in", WAITING_STATES)},
			pluck="name",
			order_by="creation",
		)
		with patch("frappe.sendmail") as sendmail:
			for name in rows:
				runner.execute_automation(name)
		return [call.kwargs for call in sendmail.call_args_list]

	def assert_runs_clean(self, flow):
		failed = frappe.get_all(
			RUN,
			{"automation": flow.name, "status": ("in", ("Failed", "Partially Failed"))},
			["error_summary"],
		)
		self.assertEqual(failed, [])


class TestQuoteReminders(QuoteReminderTestCase):
	def test_only_an_open_sent_quote_is_reminded_and_only_once(self):
		flow = self.install_flow(make_staff_user("Commera Admin"))
		quotes = {"ordinary ERP": self.make_erp_quotation()}
		for state in ("expired", "superseded", "accepted", "declined", "linked", "open sent"):
			quotes[state] = self.send_quote()

		# The three-day wait starts here for every quote the trigger let in.
		self.assertEqual(self.run_due(flow), [])
		waiting = set(frappe.get_all(RUN, {"automation": flow.name}, pluck="reference_name"))

		frappe.db.set_value("Quotation", quotes["expired"], "valid_till", add_days(nowdate(), -1))
		admin_b2b.revise_quote(quotes["superseded"])
		self.accept_quote(quotes["accepted"])
		admin_b2b.decline_quote(quotes["declined"], reason="Out of stock")
		_make_sales_order(quotes["linked"], ignore_permissions=True).update(
			{"delivery_date": add_days(nowdate(), 5)}
		).insert()

		sent = self.run_due(flow)
		states = {name: state for state, name in quotes.items()}
		self.assertEqual([states[mail["reference_name"]] for mail in sent], ["open sent"])
		self.assertNotIn(quotes["ordinary ERP"], waiting)
		self.assertEqual(sent[0]["recipients"], [self.buyer])
		self.assertEqual(self.run_due(flow), [])
		self.assert_runs_clean(flow)

	def test_a_resent_revision_gets_its_own_reminder(self):
		flow = self.install_flow()
		first = self.send_quote()
		self.run_due(flow)
		revised = admin_b2b.revise_quote(first)["name"]
		admin_b2b.send_quote(revised)

		self.assertEqual(self.run_due(flow), [])
		self.assertEqual([mail["reference_name"] for mail in self.run_due(flow)], [revised])

	def test_the_button_opens_the_quote_in_the_buyers_language(self):
		flow = self.install_flow()
		name = self.send_quote()
		frappe.db.set_value("Quotation", name, "language", "ar")
		self.run_due(flow)

		languages = frappe._dict(find=lambda code: frappe._dict(code=code), default=None)
		with patch("commera.emails.notifications.StorefrontLanguages.load", return_value=languages):
			mail = self.run_due(flow)[0]

		url = urlsplit(mail["args"]["button_url"])
		self.assertTrue(url.netloc)
		self.assertEqual(url.path, "/ar/account/quotes/detail")
		self.assertEqual(parse_qs(url.query), {"id": [name]})
		self.assertEqual(mail["args"]["language"], "ar")
		self.assertEqual(mail["args"]["button_label"], "مراجعة عرض السعر")

	def test_a_buyer_who_can_no_longer_pay_is_not_reminded(self):
		def unlink_buyer(name):
			customer = frappe.get_doc("Customer", self.customer)
			customer.portal_users = []
			customer.save()

		changes = {
			"quotes turned off": lambda name: self.set_settings(b2b_allow_quotes=0),
			"wholesale access removed": lambda name: (
				frappe.get_doc("Customer", self.customer).update({"commera_b2b_status": "Rejected"}).save()
			),
			"customer disabled": lambda name: (
				frappe.get_doc("Customer", self.customer).update({"disabled": 1}).save()
			),
			"another contact": lambda name: frappe.db.set_value(
				"Quotation", name, "contact_email", "zz-stranger@example.com"
			),
			"no contact": lambda name: frappe.db.set_value("Quotation", name, "contact_email", None),
			"login disabled": lambda name: frappe.db.set_value("User", self.buyer, "enabled", 0),
			"buyer unlinked": unlink_buyer,
			"payment received": lambda name: frappe.get_doc(
				{
					"doctype": "Gateway Payment Request",
					"ref_doctype": "Quotation",
					"ref_docname": name,
					"status": "Paid",
				}
			).db_insert(),
		}
		flow = self.install_flow()
		name = self.send_quote()
		self.run_due(flow)
		row = frappe.db.get_value(QUEUE, {"automation": flow.name, "status": ("in", WAITING_STATES)}, "name")
		for label, change in changes.items():
			with self.subTest(label):
				frappe.db.savepoint("before_change")
				try:
					change(name)
					with patch("frappe.sendmail") as sendmail:
						runner.execute_automation(row)
					sendmail.assert_not_called()
					self.assert_runs_clean(flow)
				finally:
					frappe.db.rollback(save_point="before_change")
					frappe.clear_document_cache("Commera Settings", "Commera Settings")
					frappe.clear_document_cache("Customer", self.customer)
					bump_party()
		self.assertEqual(len(self.run_due(flow)), 1)


class TestInstalledQuoteReminders(QuoteReminderTestCase):
	def run_patch(self):
		from commera.patches.narrow_wholesale_quote_reminders import execute

		execute()

	def test_an_unedited_copy_is_upgraded_and_keeps_the_merchants_wording(self):
		flow = self.install_old_flow(wait=5, subject="Still keen on {{ doc.name }}?")
		erp_quotation, quote = self.make_erp_quotation(), self.send_quote()
		self.run_due(flow)
		author = frappe.db.get_value(FLOW, flow.name, ["owner", "modified_by", "modified"])

		self.run_patch()

		flow.reload()
		wait, send = flow.actions
		self.assertEqual(flow.enabled, 1)
		self.assertIn(["commera_is_b2b_quote", "=", 1], frappe.parse_json(flow.filters))
		self.assertEqual(frappe.parse_json(wait.params)["value"], 5)
		self.assertEqual(send.action_type, "SendQuoteReminder")
		params = frappe.parse_json(send.params)
		self.assertEqual(params["subject"], "Still keen on {{ doc.name }}?")
		self.assertNotIn("button_url", params)
		self.assertEqual(frappe.db.get_value(FLOW, flow.name, ["owner", "modified_by", "modified"]), author)

		# Runs that were already waiting follow the new rules too.
		sent = self.run_due(flow)
		self.assertEqual([mail["reference_name"] for mail in sent], [quote])
		self.assertIn("/account/quotes/detail?id=", sent[0]["args"]["button_url"])
		self.assertNotIn(erp_quotation, [mail["reference_name"] for mail in sent])

		self.run_patch()
		self.assertEqual(frappe.get_doc(FLOW, flow.name).as_dict(), flow.as_dict())

	def test_list_valued_filters_are_preserved_for_review(self):
		filters = [["status", "in", ["Open", "Draft"]], ["order_type", "=", "Sales"]]
		flow = self.install_old_flow(filters=filters)
		self.run_patch()
		flow.reload()
		self.assertFalse(flow.enabled)
		self.assertEqual(frappe.parse_json(flow.filters), filters)

	def test_an_edited_copy_is_paused_for_review(self):
		edited = (
			{"filters": [*OLD_FILTERS, ["grand_total", ">", 10]]},
			{"recipient_email": "sales@example.com"},
			{"button_url": "/pages/wholesale"},
		)
		for changes in edited:
			with self.subTest(changes):
				flow = self.install_old_flow(**changes)
				quote = self.send_quote()
				self.run_due(flow)
				before = frappe.get_doc(FLOW, flow.name)

				self.run_patch()

				after = frappe.get_doc(FLOW, flow.name)
				self.assertEqual(after.enabled, 0)
				self.assertTrue(after.disabled_reason)
				self.assertEqual(after.filters, before.filters)
				self.assertEqual(after.actions[1].params, before.actions[1].params)
				# A paused flow must not finish a run that was already waiting.
				self.assertEqual(self.run_due(flow), [])
				self.assertEqual(
					frappe.db.get_value(RUN, {"automation": flow.name, "reference_name": quote}, "status"),
					"Skipped",
				)

	def test_other_quotation_automations_are_left_alone(self):
		flow = self.install_old_flow()
		flow.actions[1].step_key = "my_own_step"
		flow.save()
		before = flow.reload().as_dict()

		self.run_patch()

		self.assertEqual(frappe.get_doc(FLOW, flow.name).as_dict(), before)
