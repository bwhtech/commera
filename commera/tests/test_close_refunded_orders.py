from unittest.mock import patch

import frappe
from bwh_payments_core.connectors.stripe.stub import StubStripeClient
from erpnext.stock.doctype.stock_entry.stock_entry_utils import make_stock_entry
from frappe.utils.data import cstr, flt

from commera.api.admin.fulfilment import mark_package_fulfilled, mark_processing, record_payment
from commera.api.admin.orders import cancel_order, get_order, get_orders
from commera.api.admin.refunds import create_order_refund, get_sales_order_refund_status
from commera.catalog.stock import get_available_stock
from commera.emails.notifications import seed_customer_emails
from commera.events.channels import EMAIL_ONLY_KEYS
from commera.events.webhooks import get_payload
from commera.localization.formatter import email_money
from commera.orders.fulfilment_actions import fulfil_order_items
from commera.orders.refunds import cancel_shopper_order, close_refunded_order
from commera.orders.shopper_view.order_detail import build_order_detail_view
from commera.orders.shopper_view.order_list import build_order_list_view
from commera.sdk.events import CommeraEvent
from commera.tests import test_customer_emails
from commera.tests.test_admin_customers import make_customer, make_webshop_order
from commera.tests.test_customer_emails import SHOPPER
from commera.tests.test_gift_cards_checkout_refunds import GiftCardCheckoutBase
from commera.tests.test_order_event_emails import run_enqueued_jobs_now

NOT_CHARGED_WORDS = ("Not charged", "No payment was collected", "No payment has been collected")


class TestCloseRefundedOrders(GiftCardCheckoutBase):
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
		stripe_patch = patch(
			"bwh_payments_core.connectors.stripe.gateway.StripeGateway.get_client",
			return_value=StubStripeClient(),
		)
		stripe_patch.start()
		self.addCleanup(stripe_patch.stop)
		run_enqueued_jobs_now(self)

	def make_cash_order(self, *payments, submit=True):
		order = make_webshop_order(make_customer(), self.item, rate=100, submit=submit, payment_mode="COD")
		for amount in payments:
			record_payment(order.name, amount, "Cash")
		return order.reload()

	def add_stock(self, qty):
		make_stock_entry(item_code=self.item, qty=qty, to_warehouse=self.warehouse, rate=10)

	def assert_other_checkouts_can_pay(self):
		connection = frappe.database.get_db(
			socket=frappe.conf.db_socket,
			host=frappe.conf.db_host,
			port=frappe.conf.db_port,
			user=frappe.conf.db_user or frappe.conf.db_name,
			password=frappe.conf.db_password,
			cur_db_name=frappe.conf.db_name,
		)
		connection.connect()
		self.addCleanup(connection.close)
		connection.sql("set session innodb_lock_wait_timeout = 1")
		for order_ref in (None, "cs_test_", "0", "zz"):
			for first_letter in "0hz":
				name = first_letter + frappe.generate_hash(length=9)
				connection.sql(
					"""insert into `tabGateway Payment Request` (name, ref_doctype, ref_docname, status, order_ref)
					values (%s, 'Quotation', %s, 'Pending', %s)""",
					(name, f"ZZ-{name}", order_ref and order_ref + name),
				)
				connection.rollback()

	def status_of(self, order) -> str:
		return frappe.db.get_value("Sales Order", order.name, "status")

	def reserved(self) -> float:
		return flt(
			frappe.db.get_value("Bin", {"item_code": self.item, "warehouse": self.warehouse}, "reserved_qty")
		)

	def reopen(self, order):
		frappe.get_doc("Sales Order", order.name).update_status("Draft")

	def read_shopper(self, order) -> tuple[dict, dict]:
		frappe.set_user(order.owner)
		try:
			view = build_order_detail_view(order.name)
			rows = {cstr(row["name"]): row for row in build_order_list_view()["orders"]}
		finally:
			frappe.set_user("Administrator")
		return view, rows[cstr(order.name)]

	def read_tab(self, order) -> str:
		for tab in ("to_ship", "unpaid", "shipped", "closed"):
			if get_orders(status=tab, search=order.name)["orders"]:
				return tab

	def refund_emails(self, order) -> list:
		return [email for email in self.get_queued_emails(order.name) if "refund" in email["subject"].lower()]

	def assert_closed(self, order):
		self.assertEqual(self.status_of(order), "Closed")
		self.assertEqual(self.read_tab(order), "closed")
		detail = get_order(order.name)
		self.assertEqual(detail["payment_state"]["key"], "refunded")
		self.assertFalse(detail["can_fulfil"])
		for pack in (mark_processing, fulfil_order_items):
			with self.assertRaises(frappe.ValidationError):
				pack(order.name)

	def assert_open(self, order):
		self.assertNotEqual(self.status_of(order), "Closed")

	def assert_reads_refunded(self, order, amount):
		view, row = self.read_shopper(order)
		self.assertEqual(view["payment_summary"]["state_key"], "refunded")
		self.assertEqual(view["payment_summary"]["refunded_amount"], amount)
		self.assertFalse(view["can_cancel"])
		self.assertEqual(row["payment_state"]["key"], "refunded")
		self.assertTrue(row["next_step"].startswith("Refunded"))
		for words in NOT_CHARGED_WORDS:
			self.assertNotIn(words, frappe.as_json([view, row]))
		detail = get_order(order.name)
		self.assertEqual(detail["payment_state"]["key"], "refunded")
		self.assertEqual(detail["refunded_amount"], amount)
		self.assertEqual(sum(refund["amount"] for refund in detail["refunds"]), amount)
		return view

	def test_a_full_gateway_refund_closes_the_order_and_frees_its_stock(self):
		order, _request = self.place_split_order()
		order.db_set("contact_email", SHOPPER)
		self.assertEqual(self.reserved(), 1)
		available = get_available_stock(self.item, self.warehouse)["stock_qty"]
		self.assertEqual(self.read_tab(order), "to_ship")

		create_order_refund(order.name)

		self.assert_closed(order)
		self.assertEqual(self.reserved(), 0)
		self.assertEqual(get_available_stock(self.item, self.warehouse)["stock_qty"], available + 1)
		self.assertEqual(len(self.refund_emails(order)), 1)
		self.assertIsNone(get_sales_order_refund_status(order.name)["cancellation"])
		view = self.assert_reads_refunded(order, 100)
		self.assertEqual(view["badge"], {"key": "refunded", "label": "Refunded"})
		self.assertEqual((view["hero_headline"], view["stepper"]), ("Order refunded", []))

	def test_a_partial_refund_leaves_the_order_open_until_the_rest_is_refunded(self):
		order, _request = self.place_split_order()
		create_order_refund(order.name, amount=40)
		self.assert_open(order)
		self.assertEqual(self.reserved(), 1)

		create_order_refund(order.name)
		self.assert_closed(order)

	def test_a_split_refund_closes_after_both_parts_are_back(self):
		for first in ("gateway", "gift_card", "both"):
			with self.subTest(first=first):
				card_name, card_code = self.issue_card(40.0)
				order, _request = self.place_split_order(gift_card_codes=[card_code])
				card = [{"gift_card": card_name, "amount": 40}]
				if first == "gateway":
					create_order_refund(order.name, gateway_amount=60)
				elif first == "gift_card":
					create_order_refund(order.name, gift_card_allocations=card)
				if first != "both":
					self.assert_open(order)
				create_order_refund(order.name)
				self.assert_closed(order)
				self.assertEqual(frappe.db.get_value("Commera Gift Card", card_name, "balance"), 40)
				self.assert_reads_refunded(order, 100)

	def test_a_refund_to_a_new_gift_card_closes_the_order(self):
		order, _request = self.place_split_order()
		create_order_refund(order.name, refund_as_gift_card=1)
		self.assert_closed(order)
		self.assert_reads_refunded(order, 100)

	def test_a_pending_gateway_refund_closes_once_it_is_confirmed(self):
		card_name, card_code = self.issue_card(40.0)
		order, request = self.place_split_order(gift_card_codes=[card_code])
		order.db_set("contact_email", SHOPPER)
		StubStripeClient.next_refund_status = "pending"
		create_order_refund(order.name)
		self.assertEqual(frappe.db.get_value("Commera Gift Card", card_name, "balance"), 40)
		self.assert_open(order)

		refund = frappe.get_last_doc("Gateway Refund", {"payment_request": request.name})
		self.assertTrue(refund.apply_gateway_status("succeeded", "evt_zz_close"))
		self.assert_closed(order)
		modified = frappe.db.get_value("Sales Order", order.name, "modified")

		with patch.object(frappe, "log_error") as log_error:
			self.assertFalse(refund.apply_gateway_status("succeeded", "evt_zz_close"))
			refund.run_method("on_update")
			frappe.get_doc("Sales Order", order.name).run_method("on_refund_update", refund)
		log_error.assert_not_called()
		self.assertEqual(frappe.db.get_value("Sales Order", order.name, "modified"), modified)
		self.assertEqual(len(self.refund_emails(order)), 2)

	def test_a_failed_gateway_refund_leaves_the_order_open_until_a_retry_works(self):
		order, request = self.place_split_order()
		StubStripeClient.next_refund_status = "pending"
		create_order_refund(order.name)
		refund = frappe.get_last_doc("Gateway Refund", {"payment_request": request.name})
		refund.apply_gateway_status("failed")
		self.assert_open(order)

		StubStripeClient.next_refund_status = "succeeded"
		create_order_refund(order.name)
		self.assert_closed(order)

	def test_a_refund_made_at_the_gateway_itself_closes_the_order(self):
		order, request = self.place_split_order()
		request.record_external_refund("re_zz_external", 100).apply_gateway_status("succeeded")
		self.assert_closed(order)

	def test_a_second_refund_is_refused_and_changes_nothing(self):
		order, _request = self.place_split_order()
		order.db_set("contact_email", SHOPPER)
		create_order_refund(order.name)
		modified = frappe.db.get_value("Sales Order", order.name, "modified")
		with self.assertRaises(frappe.ValidationError):
			create_order_refund(order.name)
		self.assertEqual(frappe.db.get_value("Sales Order", order.name, "modified"), modified)
		self.assertEqual(len(self.refund_emails(order)), 1)

	def test_an_order_with_an_open_package_stays_open_and_keeps_the_package(self):
		order, _request = self.place_split_order()
		delivery_note = mark_processing(order.name)["delivery_note"]
		create_order_refund(order.name)
		self.assert_open(order)
		self.assertTrue(frappe.db.exists("Delivery Note", delivery_note))

	def test_a_shipped_order_stays_open(self):
		self.add_stock(2)
		order, _request = self.place_split_order(qty=2)
		delivery_note = mark_processing(
			order.name, frappe.as_json([{"so_detail": order.items[0].name, "qty": 1}])
		)["delivery_note"]
		mark_package_fulfilled(order.name, delivery_note)
		create_order_refund(order.name)
		self.assert_open(order)
		with patch("commera.orders.refunds.lock_receipt_gateway_requests") as lock_requests:
			close_refunded_order(order.name)
		lock_requests.assert_not_called()

	def test_a_manual_refund_closes_a_fully_paid_order(self):
		order = self.make_cash_order(60, 40)
		self.assertEqual(self.reserved(), 1)
		create_order_refund(order.name, amount=60)
		self.assert_open(order)
		create_order_refund(order.name)
		self.assert_closed(order)
		self.assertEqual(self.reserved(), 0)

	def test_cash_still_due_on_delivery_keeps_the_order_open(self):
		order = self.make_cash_order(20)
		create_order_refund(order.name)
		self.assertEqual(get_order(order.name)["payment_state"]["key"], "refunded")
		self.assert_open(order)
		self.assertEqual(self.read_tab(order), "to_ship")

	def test_a_foreign_currency_order_closes_and_still_reads_refunded_once_cancelled(self):
		frappe.db.set_single_value(
			"Accounts Settings", "allow_multi_currency_invoices_against_single_party_account", 1
		)
		order = self.make_cash_order(submit=False)
		order.update({"currency": "USD", "conversion_rate": 80})
		order.save()
		order.submit()
		record_payment(order.name, 100, "Cash")
		create_order_refund(order.name)
		self.assert_closed(order)
		[payout] = frappe.get_all(
			"Payment Entry",
			{"party": order.customer, "payment_type": "Pay", "docstatus": 1},
			pluck="paid_amount",
		)
		self.assertEqual(payout, 8000)

		self.reopen(order)
		cancel_order(order.name)
		detail = get_order(order.name)
		self.assertEqual((detail["payment_state"]["key"], detail["refunded_amount"]), ("refunded", 100))

	def test_stock_reservation_entries_are_released(self):
		frappe.db.set_single_value("Stock Settings", "enable_stock_reservation", 1)
		self.add_stock(1)
		order, _request = self.place_split_order()
		for row in order.items:
			row.db_set("reserve_stock", 1)
		order.create_stock_reservation_entries(notify=False)
		self.assertTrue(
			frappe.db.exists("Stock Reservation Entry", {"voucher_no": order.name, "docstatus": 1})
		)
		create_order_refund(order.name)
		self.assert_closed(order)
		self.assertFalse(
			frappe.db.exists("Stock Reservation Entry", {"voucher_no": order.name, "docstatus": 1})
		)

	def test_an_uncommitted_gateway_refund_does_not_hold_up_another_checkout(self):
		order, request = self.place_split_order()
		self.assert_other_checkouts_can_pay()
		request.record_external_refund("re_zz_first", 40).apply_gateway_status("succeeded")
		self.assert_open(order)
		self.assert_other_checkouts_can_pay()

		request.reload()
		request.record_external_refund("re_zz_second", 60).apply_gateway_status("succeeded")
		self.assertEqual(self.status_of(order), "Closed")
		self.assert_other_checkouts_can_pay()

	def test_an_uncommitted_staff_refund_does_not_hold_up_another_checkout(self):
		order, _request = self.place_split_order()
		self.assert_staff_refunds_leave_other_checkouts_free(order)

	def test_an_uncommitted_cash_refund_does_not_hold_up_another_checkout(self):
		self.assert_staff_refunds_leave_other_checkouts_free(self.make_cash_order(100))

	def assert_staff_refunds_leave_other_checkouts_free(self, order):
		self.assert_other_checkouts_can_pay()
		create_order_refund(order.name, amount=40)
		self.assert_open(order)
		self.assert_other_checkouts_can_pay()

		create_order_refund(order.name)
		self.assertEqual(self.status_of(order), "Closed")
		self.assert_other_checkouts_can_pay()

	def test_an_order_outside_the_store_is_left_alone(self):
		order, _request = self.place_split_order()
		order.db_set("order_type", "Sales")
		create_order_refund(order.name)
		self.assert_open(order)

	def test_a_refund_is_kept_when_the_order_cannot_be_closed(self):
		order, _request = self.place_split_order()
		with (
			patch(
				"erpnext.selling.doctype.sales_order.sales_order.SalesOrder.update_status",
				side_effect=frappe.ValidationError("ZZ refused"),
			),
			patch.object(frappe, "log_error") as log_error,
		):
			create_order_refund(order.name)
		self.assert_open(order)
		self.assertEqual(get_order(order.name)["refunded_amount"], 100)
		log_error.assert_called_with(
			title="Refunded order not closed", reference_doctype="Sales Order", reference_name=order.name
		)

	def test_an_order_refunded_and_then_cancelled_still_reads_refunded(self):
		for source in ("gateway", "gift_card", "split", "external"):
			with self.subTest(source=source):
				codes = []
				if source in ("gift_card", "split"):
					codes = [self.issue_card(100.0 if source == "gift_card" else 40.0)[1]]
				order, request = self.place_split_order(gift_card_codes=codes)
				order.db_set("contact_email", SHOPPER)
				if source == "external":
					request.record_external_refund(f"re_{order.name}", 100).apply_gateway_status("succeeded")
				else:
					create_order_refund(order.name)
				self.reopen(order)
				view, _row = self.read_shopper(order)
				self.assertTrue(view["can_cancel"])
				self.assertIn("already refunded in full", view["cancel_notice"])

				frappe.set_user(order.owner)
				cancel_shopper_order(order.name)
				frappe.set_user("Administrator")

				[email] = [
					row for row in self.get_queued_emails(order.name) if "is cancelled" in row["subject"]
				]
				self.assertNotIn("Your refund", email["html"])
				self.assertNotIn("Questions about your refund", email["html"])
				view, row = self.read_shopper(order)
				self.assertEqual(view["badge"]["key"], "cancelled")
				self.assertEqual(view["payment_summary"]["refunded_amount"], 100)
				self.assertEqual(row["payment_state"]["key"], "refunded")
				for words in NOT_CHARGED_WORDS:
					self.assertNotIn(words, frappe.as_json([view, row]))
				self.assertEqual(get_order(order.name)["payment_state"]["key"], "refunded")

	def test_the_cancel_notice_and_email_name_only_the_money_still_to_go_back(self):
		order, _request = self.place_split_order()
		order.db_set("contact_email", SHOPPER)
		create_order_refund(order.name, amount=30)
		view, _row = self.read_shopper(order)
		self.assertIn("70", view["cancel_notice"])
		self.assertNotIn("100", view["cancel_notice"])

		frappe.set_user(order.owner)
		cancel_shopper_order(order.name)
		frappe.set_user("Administrator")

		[email] = [row for row in self.get_queued_emails(order.name) if "is cancelled" in row["subject"]]
		refund_panel = email["html"].split("Your refund")[1].split("View your order")[0]
		self.assertIn(email_money(70, order.currency), refund_panel)
		self.assertNotIn(email_money(100, order.currency), refund_panel)
		self.assertEqual(self.read_shopper(order)[0]["payment_summary"]["refunded_amount"], 100)
		self.assertEqual(self.status_of(order), "Cancelled")

		event = frappe.get_last_doc(
			"Commera Event", {"event": "order_cancelled", "reference_name": order.name}
		)
		data = frappe.parse_json(event.data)
		self.assertEqual([data.get(key) for key in EMAIL_ONLY_KEYS], [None, 70])
		payload = get_payload(
			CommeraEvent(event.name, event.event, "Sales Order", order.name, data, event.creation)
		)
		self.assertFalse(set(EMAIL_ONLY_KEYS) & set(payload["data"]))

	def test_a_pending_cancellation_refund_is_not_called_uncharged(self):
		order, _request = self.place_split_order()
		StubStripeClient.next_refund_status = "pending"
		frappe.set_user(order.owner)
		cancel_shopper_order(order.name)
		frappe.set_user("Administrator")
		view, row = self.read_shopper(order)
		self.assertEqual(view["hero_subline"], "Your refund is being processed")
		self.assertEqual(row["next_step"], "Refund pending")

	def test_a_shopper_cannot_cancel_cash_the_store_still_holds(self):
		order = self.make_cash_order(100)
		shopper = self.create_shopper()
		order.db_set("owner", shopper)
		for refunded, can_cancel in ((0, False), (40, False)):
			with self.subTest(refunded=refunded):
				if refunded:
					create_order_refund(order.name, amount=refunded)
				view, _row = self.read_shopper(order)
				self.assertEqual(view["can_cancel"], can_cancel)
				frappe.set_user(shopper)
				with self.assertRaisesRegex(frappe.ValidationError, "Contact the store"):
					cancel_shopper_order(order.name)
				frappe.set_user("Administrator")
				self.assertEqual(frappe.db.get_value("Sales Order", order.name, "docstatus"), 1)

	def test_a_shopper_can_still_cancel_an_unpaid_or_refunded_cash_order(self):
		for payments in ((), (20,)):
			with self.subTest(payments=payments):
				order = self.make_cash_order(*payments)
				shopper = self.create_shopper()
				order.db_set("owner", shopper)
				if payments:
					create_order_refund(order.name)
				self.assertTrue(self.read_shopper(order)[0]["can_cancel"])
				frappe.set_user(shopper)
				cancel_shopper_order(order.name)
				frappe.set_user("Administrator")
				view, _row = self.read_shopper(order)
				self.assertEqual(
					view["payment_summary"]["state_key"], "refunded" if payments else "not_charged"
				)
