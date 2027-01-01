# Copyright (c) 2026, company@bwhstudios.com and Contributors

from unittest.mock import patch

import frappe
from bwh_payments_core.connectors.stripe.stub import StubStripeClient
from frappe.utils.data import flt

from commera.api.admin.fulfilment import record_payment
from commera.api.admin.refunds import create_order_refund, get_sales_order_refund_status
from commera.emails.notifications import seed_customer_emails
from commera.events.channels import EMAILS, MANUAL_REFUND_EMAIL_FLAG
from commera.events.delivery import run_app_deliveries
from commera.events.webhooks import get_payload
from commera.localization.formatter import email_money
from commera.orders.refunds import cancel_shopper_order
from commera.sdk.events import CommeraEvent
from commera.tests import test_customer_emails
from commera.tests.test_admin_customers import make_customer, make_item, make_webshop_order
from commera.tests.test_cod_invoicing import deliver, make_cod_order
from commera.tests.test_customer_emails import SHOPPER
from commera.tests.test_gift_cards_checkout_refunds import GiftCardCheckoutBase
from commera.tests.test_order_event_emails import run_enqueued_jobs_now


class TestManualRefundEmails(GiftCardCheckoutBase):
	get_queued_emails = test_customer_emails.TestCustomerEmails.get_queued_emails
	set_email_row = test_customer_emails.TestCustomerEmails.set_email_row
	clear_settings_cache = test_customer_emails.TestCustomerEmails.clear_settings_cache

	def setUp(self):
		super().setUp()
		self.addCleanup(frappe.db.rollback)
		self.addCleanup(setattr, frappe.flags, "mute_emails", frappe.flags.mute_emails)
		frappe.flags.mute_emails = True
		seed_customer_emails()
		self.clear_settings_cache()
		self.rollback = frappe.db.rollback
		run_enqueued_jobs_now(self)

	def make_delivered_cod_order(self):
		order = make_cod_order()
		order.db_set("contact_email", SHOPPER)
		return deliver(order)

	def make_bank_order(self, *payments):
		order = make_webshop_order(make_customer(), make_item(), rate=100, submit=True, payment_mode="Cash")
		order.db_set("contact_email", SHOPPER)
		for amount, method in payments or ((100, "Bank transfer"),):
			record_payment(order.name, amount, method)
		return order

	def refund_emails(self, order):
		return [email for email in self.get_queued_emails(order.name) if "refund" in email["subject"].lower()]

	def assert_manual_email(self, email, order, amount, method):
		self.assertEqual(email["recipients"], [order.contact_email])
		self.assertEqual(email["subject"], f"Your refund for order {order.name}")
		self.assertIn(email_money(amount, order.currency), email["html"])
		self.assertIn("your refund has been processed", email["html"].lower())
		self.assertIn(method, email["html"])
		for promise in ("on its way", "Banks can take", "Allow a few days", "after a few days"):
			self.assertNotIn(promise, email["html"])

	def test_a_full_cash_on_delivery_refund_emails_the_shopper_once(self):
		order = self.make_delivered_cod_order()
		total = flt(order.rounded_total or order.grand_total)

		create_order_refund(order.name)

		[email] = self.refund_emails(order)
		self.assert_manual_email(email, order, total, "Cash on delivery")
		self.assertIn("Original payment", email["html"])

	def test_the_webhook_does_not_carry_the_email_flag(self):
		order = self.make_bank_order()
		create_order_refund(order.name, 30)
		event = frappe.get_doc("Commera Event", {"reference_name": order.name, "event": "order_refunded"})
		data = frappe.parse_json(event.data)
		self.assertTrue(data[MANUAL_REFUND_EMAIL_FLAG])

		payload = get_payload(
			CommeraEvent(
				id=event.name,
				name=event.event,
				reference_doctype=event.reference_doctype,
				reference_name=event.reference_name,
				data=data,
				created_at=event.creation,
			)
		)

		self.assertEqual(payload["data"]["amount"], 30)
		self.assertNotIn(MANUAL_REFUND_EMAIL_FLAG, payload["data"])

	def test_two_partial_bank_refunds_send_one_email_each_with_their_own_amount(self):
		order = self.make_bank_order()

		create_order_refund(order.name, 30)
		[first] = self.refund_emails(order)
		self.assert_manual_email(first, order, 30, "Bank transfer")

		create_order_refund(order.name, 45)
		_first, second = self.refund_emails(order)
		self.assert_manual_email(second, order, 45, "Bank transfer")

	def test_a_refund_of_two_payments_names_both_in_one_email(self):
		order = self.make_bank_order((40, "UPI"), (60, "Bank transfer"))

		create_order_refund(order.name)

		[email] = self.refund_emails(order)
		self.assert_manual_email(email, order, 100, "UPI, Bank transfer")

	def test_a_retried_refund_sends_no_second_email(self):
		order = self.make_bank_order()
		version = get_sales_order_refund_status(order.name)["version"]

		create_order_refund(order.name, 50, expected_version=version)
		with self.assertRaises(frappe.ValidationError):
			create_order_refund(order.name, 50, expected_version=version)

		self.assertEqual(len(self.refund_emails(order)), 1)

	def test_a_refund_that_is_rolled_back_sends_nothing(self):
		order = self.make_bank_order()
		frappe.db.savepoint("before_refund")
		with patch("commera.events.outbox.enqueue_app_deliveries"):
			create_order_refund(order.name, 50)
		self.rollback(save_point="before_refund")

		run_app_deliveries(EMAILS.handler, "Sales Order", order.name)

		self.assertEqual(self.refund_emails(order), [])
		create_order_refund(order.name, 20)
		[email] = self.refund_emails(order)
		self.assert_manual_email(email, order, 20, "Bank transfer")

	def test_an_order_with_no_email_address_is_refunded_without_an_email(self):
		order = self.make_bank_order()
		order.db_set("contact_email", None)

		create_order_refund(order.name)

		self.assertTrue(get_sales_order_refund_status(order.name)["amount_refunded"])
		self.assertEqual(self.refund_emails(order), [])

	def test_the_setting_turns_the_email_off(self):
		self.set_email_row("order_refunded", enabled=0)
		order = self.make_bank_order()

		create_order_refund(order.name)

		self.assertEqual(self.refund_emails(order), [])

	def test_a_refund_recorded_before_this_change_is_never_emailed(self):
		order = self.make_bank_order()
		with patch("commera.events.outbox.enqueue_app_deliveries"):
			refund = create_order_refund(order.name, 50)["payment_entry"]
		event = frappe.get_doc("Commera Event", {"reference_name": order.name, "event": "order_refunded"})
		data = frappe.parse_json(event.data)
		del data[MANUAL_REFUND_EMAIL_FLAG]
		event.db_set("data", frappe.as_json(data))

		run_app_deliveries(EMAILS.handler, "Sales Order", order.name, "order_refunded")
		run_app_deliveries(EMAILS.handler, "Sales Order", order.name)
		self.assertEqual(self.refund_emails(order), [])

		entry = frappe.get_doc("Payment Entry", refund)
		entry.cancel()
		amended = frappe.copy_doc(entry)
		amended.update({"docstatus": 0, "amended_from": entry.name})
		amended.insert().submit()
		self.assertEqual(self.refund_emails(order), [])

	def test_a_refund_on_a_payment_shared_by_two_orders_emails_only_its_own_order(self):
		order = self.make_bank_order((40, "Bank transfer"))
		sibling = make_webshop_order(order.customer, make_item(), rate=100, submit=True)
		sibling.db_set("contact_email", SHOPPER)
		record_payment(sibling.name, 100, "Bank transfer")
		for name in frappe.get_all(
			"Payment Entry", {"party": order.customer, "payment_type": "Receive"}, pluck="name"
		):
			frappe.db.set_value("Payment Entry", name, "reference_no", "ZZ-SHARED-TRANSFER")

		create_order_refund(order.name, 25)

		[email] = self.refund_emails(order)
		self.assert_manual_email(email, order, 25, "Bank transfer")
		self.assertEqual(self.refund_emails(sibling), [])

	def test_a_gateway_refund_and_a_cash_refund_made_in_desk_send_one_email_each(self):
		order, _request = self.place_split_order()
		order.db_set("contact_email", SHOPPER)
		with patch(
			"bwh_payments_core.connectors.stripe.gateway.StripeGateway.get_client",
			return_value=StubStripeClient(),
		):
			create_order_refund(order.name, 30)
		[gateway_email] = self.refund_emails(order)
		self.assertEqual(gateway_email["subject"], f"Your refund for order {order.name} is on its way")
		self.assertIn("Banks can take a few days", gateway_email["html"])

		capture = frappe.get_doc("Payment Entry", {"party": order.customer, "payment_type": "Receive"})
		refund = frappe.copy_doc(capture)
		refund.update(
			{
				"docstatus": 0,
				"payment_type": "Pay",
				"mode_of_payment": "Cash",
				"paid_from": capture.paid_to,
				"paid_to": capture.paid_from,
				"paid_amount": 20,
				"received_amount": 20,
				"custom_remarks": 0,
				"remarks": None,
				"references": [],
			}
		)
		refund.insert().submit()

		_gateway_email, cash_email = self.refund_emails(order)
		self.assert_manual_email(cash_email, order, 20, "Cash")
		self.assertIn("Paid back by", cash_email["html"])

	def test_a_split_cash_and_gift_card_refund_emails_each_part_once(self):
		card_name, card_code = self.issue_card(40.0)
		order, request = self.place_split_order(gift_card_codes=[card_code])
		order.db_set("contact_email", SHOPPER)
		capture = frappe.db.get_value("Payment Entry", {"reference_no": request.order_ref}, "name")
		frappe.db.set_value(
			"Payment Entry", capture, {"mode_of_payment": "Cash", "reference_no": order.name, "remarks": None}
		)
		frappe.db.delete("Gateway Payment Request", {"name": request.name})

		create_order_refund(
			order.name, gateway_amount=25, gift_card_allocations=[{"gift_card": card_name, "amount": 15}]
		)

		emails = self.refund_emails(order)
		self.assertEqual(len(emails), 2)
		[cash_email] = [
			email for email in emails if "your refund has been processed" in email["html"].lower()
		]
		[card_email] = [email for email in emails if "gift card has been credited" in email["html"]]
		self.assert_manual_email(cash_email, order, 25, "Cash")
		self.assertIn(email_money(15, order.currency), card_email["html"])

	def test_cancelling_an_order_paid_by_hand_sends_only_the_cancellation_email(self):
		order = self.make_bank_order()

		cancel_shopper_order(order.name)

		self.assertEqual(
			frappe.db.count(
				"Payment Entry", {"party": order.customer, "payment_type": "Pay", "docstatus": 1}
			),
			1,
		)
		self.assertEqual(
			[email["subject"] for email in self.get_queued_emails(order.name)],
			[f"Order {order.name} is cancelled"],
		)

	def test_an_arabic_order_gets_an_arabic_refund_email(self):
		order = self.make_bank_order()
		order.db_set("language", "ar")

		create_order_refund(order.name)

		[email] = [email for email in self.get_queued_emails(order.name) if "المسترد" in email["subject"]]
		self.assertEqual(email["subject"], f"المبلغ المسترد للطلب {order.name}")
		self.assertIn("الدفعة الأصلية", email["html"])
		self.assertIn("تحويل بنكي", email["html"])
