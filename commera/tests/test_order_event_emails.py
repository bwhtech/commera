# Copyright (c) 2026, company@bwhstudios.com and Contributors

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_to_date, now_datetime

from commera.checkout.payment_request import on_payment_request_update
from commera.emails.notifications import seed_customer_emails
from commera.events.channels import EMAILS
from commera.events.outbox import fire_event, get_event_key
from commera.storefront.access import get_store_name
from commera.tests import test_customer_emails, test_payment_hooks
from commera.tests.test_admin_customers import make_customer, make_item, make_webshop_order
from commera.tests.test_customer_emails import SHOPPER

ORDER_EVENTS = (
	("order_placed", None, {}, "Order {0} confirmed"),
	("order_cancelled", None, {}, "Order {0} is cancelled"),
	(
		"order_shipment_dispatched",
		"SHIP-ZZ-1",
		{"shipment": "SHIP-ZZ-1", "carrier": "Delhivery", "awb": "1490223188765", "tracking_url": None},
		"Your order {0} has shipped",
	),
	("order_delivered", None, {}, "Your order {0} was delivered"),
	(
		"order_refunded",
		"ACC-PAY-ZZ-1",
		{"payment_entry": "ACC-PAY-ZZ-1", "amount": 150.0},
		"Your refund for order {0} is on its way",
	),
	(
		"order_returned",
		"returned",
		{"status": "Returned", "partial": False},
		"We received your return for order {0}",
	),
)


def run_enqueued_jobs_now(test_case):
	enqueue = frappe.enqueue

	def enqueue_now(method, *args, **kwargs):
		kwargs.update(now=True, enqueue_after_commit=False, deduplicate=False)
		return enqueue(method, *args, **kwargs)

	for enqueue_patch in (
		patch.object(frappe, "enqueue", side_effect=enqueue_now),
		patch.object(frappe.db, "commit"),
		patch.object(frappe.db, "rollback"),
	):
		enqueue_patch.start()
		test_case.addCleanup(enqueue_patch.stop)


class TestOrderEventEmails(IntegrationTestCase):
	get_queued_emails = test_customer_emails.TestCustomerEmails.get_queued_emails
	set_email_row = test_customer_emails.TestCustomerEmails.set_email_row
	clear_settings_cache = test_customer_emails.TestCustomerEmails.clear_settings_cache

	def setUp(self):
		self.addCleanup(frappe.db.rollback)
		self.addCleanup(self.clear_settings_cache)
		self.addCleanup(setattr, frappe.flags, "mute_emails", frappe.flags.mute_emails)
		frappe.flags.mute_emails = True
		seed_customer_emails()
		self.clear_settings_cache()
		run_enqueued_jobs_now(self)

	def make_order(self, qty=1):
		sales_order = make_webshop_order(make_customer(), make_item(), qty=qty)
		sales_order.db_set("contact_email", SHOPPER)
		return sales_order

	def fire(self, event: str, sales_order, data: dict | None = None, key: str | None = None):
		fire_event(event, "Sales Order", sales_order.name, data=data, key=key)

	def email_delivery_status(self, event: str, sales_order, key: str | None = None) -> list[str]:
		return frappe.get_all(
			"Commera Event Delivery",
			filters={
				"parent": get_event_key(event, "Sales Order", sales_order.name, key),
				"handler": EMAILS.handler,
			},
			pluck="status",
		)

	def test_each_order_event_emails_the_shopper_once(self):
		for event, key, data, subject in ORDER_EVENTS:
			with self.subTest(event=event):
				sales_order = self.make_order()

				if event == "order_refunded":
					frappe.get_doc(
						{
							"doctype": "Gateway Refund",
							"name": frappe.generate_hash(length=12),
							"payment_entry": data["payment_entry"],
							"status": "Processed",
							"amount": data["amount"],
						}
					).db_insert()

				self.fire(event, sales_order, data, key)
				self.fire(event, sales_order, data, key)

				[email] = self.get_queued_emails(sales_order.name)
				self.assertEqual(email["recipients"], [SHOPPER])
				self.assertEqual(email["subject"], subject.format(sales_order.name))
				self.assertEqual(self.email_delivery_status(event, sales_order, key), ["Done"])

	def test_a_manual_refund_does_not_promise_a_gateway_payment(self):
		order = self.make_order()
		order.db_set("custom_ecommerce_payment_mode", "COD")
		self.fire("order_refunded", order, {"amount": 5}, "manual")
		self.assertEqual(self.email_delivery_status("order_refunded", order, "manual"), ["Done"])
		self.assertEqual(self.get_queued_emails(order.name), [])

	def test_a_turned_off_email_sends_nothing(self):
		self.set_email_row("order_delivered", enabled=0)
		sales_order = self.make_order()

		self.fire("order_delivered", sales_order)

		self.assertEqual(self.get_queued_emails(sales_order.name), [])
		self.assertEqual(self.email_delivery_status("order_delivered", sales_order), ["Done"])

	def test_a_store_with_no_outgoing_email_account_skips_without_retrying(self):
		frappe.flags.mute_emails = False
		sales_order = self.make_order()

		with patch("commera.emails.notifications.EmailAccount.find_outgoing", return_value=None):
			self.fire("order_delivered", sales_order)

		self.assertEqual(self.get_queued_emails(sales_order.name), [])
		self.assertEqual(self.email_delivery_status("order_delivered", sales_order), ["Done"])

	def test_an_order_without_an_email_address_sends_nothing(self):
		sales_order = make_webshop_order(make_customer(), make_item())

		self.fire("order_delivered", sales_order)

		self.assertEqual(self.get_queued_emails(sales_order.name), [])
		self.assertEqual(self.email_delivery_status("order_delivered", sales_order), ["Done"])

	def test_manual_tracking_uses_the_shipping_template_and_respects_disabled_email(self):
		from commera.orders.fulfilment_actions import send_tracking_email

		order = self.make_order()
		for _ in range(2):
			self.assertTrue(send_tracking_email(order, order, "Courier", "TRACK-1", "https://example.com/1"))
		[email] = self.get_queued_emails(order.name)
		self.assertIn("TRACK-1", email["html"])
		self.assertIn("https://example.com/1", email["html"])
		self.assertTrue(send_tracking_email(order, order, "Courier", "TRACK-2", "https://example.com/2"))
		self.assertEqual(len(self.get_queued_emails(order.name)), 2)
		self.set_email_row("order_shipped", enabled=0)
		self.assertFalse(send_tracking_email(order, order, "Courier", "TRACK-3", ""))
		self.assertEqual(len(self.get_queued_emails(order.name)), 2)

	def test_a_shipment_with_its_items_lists_the_parcel(self):
		sales_order = self.make_order(qty=2)
		item = sales_order.items[0]
		data = {
			"shipment": "SHIP-ZZ-2",
			"carrier": "Delhivery",
			"awb": "1490223188765",
			"tracking_url": "https://track.example.com/1490223188765",
			"line_items": [{"item_code": item.item_code, "item_name": item.item_name, "qty": 1}],
		}

		self.fire("order_shipment_dispatched", sales_order, data, "SHIP-ZZ-2")

		[email] = self.get_queued_emails(sales_order.name)
		self.assertIn("In this parcel", email["html"])
		self.assertIn(item.item_name, email["html"])
		self.assertIn("part of your order is on its way", email["html"].lower())
		self.assertIn("1490223188765", email["html"])
		self.assertIn("https://track.example.com/1490223188765", email["html"])

	def test_a_shipment_without_its_items_lists_none(self):
		sales_order = self.make_order()
		data = {"shipment": "SHIP-ZZ-3", "carrier": "Own fleet", "awb": None, "tracking_url": None}

		self.fire("order_shipment_dispatched", sales_order, data, "SHIP-ZZ-3")

		[email] = self.get_queued_emails(sales_order.name)
		self.assertNotIn("In this parcel", email["html"])
		self.assertIn("your order is on its way", email["html"].lower())
		self.assertNotIn("part of your order", email["html"].lower())

	def test_each_shipment_of_an_order_sends_its_own_email(self):
		sales_order = self.make_order()

		for shipment in ("SHIP-ZZ-4", "SHIP-ZZ-5"):
			self.fire("order_shipment_dispatched", sales_order, {"shipment": shipment}, shipment)

		self.assertEqual(len(self.get_queued_emails(sales_order.name)), 2)


class TestPlacedAndFailedPaymentEmails(IntegrationTestCase):
	create_item = test_payment_hooks.TestPaymentHookIdempotency.create_item
	create_customer = test_payment_hooks.TestPaymentHookIdempotency.create_customer
	create_contact = test_payment_hooks.TestPaymentHookIdempotency.create_contact
	create_cart_quotation = test_payment_hooks.TestPaymentHookIdempotency.create_cart_quotation
	create_shopper_user = test_payment_hooks.TestPaymentHookIdempotency.create_shopper_user
	create_paid_payment_request = test_payment_hooks.TestPaymentHookIdempotency.create_paid_payment_request
	create_pending_payment_request = (
		test_payment_hooks.TestPaymentHookIdempotency.create_pending_payment_request
	)
	address_in_checkout = test_payment_hooks.TestPaymentHookIdempotency.address_in_checkout
	place_cod_order_for_cart = test_payment_hooks.TestPaymentHookIdempotency.place_cod_order_for_cart
	submitted_sales_orders = test_payment_hooks.TestPaymentHookIdempotency.submitted_sales_orders
	get_queued_emails = test_customer_emails.TestCustomerEmails.get_queued_emails

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		test_payment_hooks.TestPaymentHookIdempotency.setUpClass()

	@classmethod
	def tearDownClass(cls):
		test_payment_hooks.TestPaymentHookIdempotency.tearDownClass()
		super().tearDownClass()

	def setUp(self):
		self.addCleanup(setattr, frappe.flags, "mute_emails", frappe.flags.mute_emails)
		frappe.flags.mute_emails = True
		test_payment_hooks.TestPaymentHookIdempotency.setUp(self)
		seed_customer_emails()

	def confirmations(self, sales_order: str) -> list[dict]:
		return [
			email
			for email in self.get_queued_emails(sales_order)
			if email["subject"] == f"Order {sales_order} confirmed"
		]

	def test_a_cod_order_is_confirmed_once(self):
		run_enqueued_jobs_now(self)

		sales_order = self.place_cod_order_for_cart()

		[email] = self.confirmations(sales_order.name)
		self.assertEqual(email["recipients"], [self.contact_email])

	def test_a_prepaid_order_is_confirmed_once(self):
		run_enqueued_jobs_now(self)

		on_payment_request_update(self.payment_request)
		on_payment_request_update(self.payment_request.reload())

		[sales_order] = self.submitted_sales_orders()
		[email] = self.confirmations(sales_order)
		self.assertEqual(email["recipients"], [self.contact_email])

	def fail_payment(self, payment_request):
		payment_request.status = "Not Paid"
		payment_request.save(ignore_permissions=True)
		payment_request.reload().save(ignore_permissions=True)

	def test_two_failed_payments_within_an_hour_send_one_email(self):
		quotation = self.create_cart_quotation()
		requests = [self.create_pending_payment_request(quotation) for attempt in range(2)]

		for payment_request in requests:
			self.fail_payment(payment_request)

		[email] = self.get_queued_emails(quotation.name)
		self.assertEqual(email["recipients"], [self.contact_email])
		self.assertEqual(email["subject"], f"Your payment to {get_store_name()} didn't go through")
		self.assertIn("/cart", email["html"])

	def test_a_failed_payment_after_an_hour_emails_the_shopper_again(self):
		quotation = self.create_cart_quotation()
		first_request = self.create_pending_payment_request(quotation)
		self.fail_payment(first_request)
		first_request.db_set("modified", add_to_date(now_datetime(), hours=-2), update_modified=False)

		self.fail_payment(self.create_pending_payment_request(quotation))

		self.assertEqual(len(self.get_queued_emails(quotation.name)), 2)

	def test_a_cancelled_payment_sends_nothing(self):
		quotation = self.create_cart_quotation()
		payment_request = self.create_pending_payment_request(quotation)

		payment_request.status = "Cancelled"
		payment_request.save(ignore_permissions=True)

		self.assertEqual(self.get_queued_emails(quotation.name), [])
