from unittest.mock import patch

import frappe
from bwh_payments_core.connectors.stripe.stub import StubStripeClient
from frappe.tests import IntegrationTestCase
from frappe.utils.data import flt

from commera.api.admin.fulfilment import mark_processing, record_payment
from commera.api.admin.orders import cancel_order, confirm_order
from commera.api.admin.refunds import create_order_refund, get_sales_order_refund_status
from commera.gift_cards import ledger
from commera.gift_cards.products import create_gift_card_product
from commera.platform.roles import COMMERA_ADMIN
from commera.tests import test_order_refunds, test_stock_hold
from commera.tests.test_admin_orders import make_test_sales_order
from commera.tests.test_gift_cards_checkout_refunds import GiftCardCheckoutBase
from commera.tests.test_order_access import make_staff_user

NOTHING_TO_REFUND = {
	"version": None,
	"fully_refunded": False,
	"gateway_refund": 0,
	"manual_refund": 0,
	"gift_card_refund": 0,
	"disables_gift_cards": False,
}


def get_cancellation(order_name: str) -> dict | None:
	return get_sales_order_refund_status(order_name)["cancellation"]


def get_order_state(order_name: str) -> tuple:
	return frappe.db.get_value("Sales Order", order_name, ["docstatus", "custom_ecommerce_status"])


def get_payouts(order_name: str) -> list[float]:
	customer = frappe.db.get_value("Sales Order", order_name, "customer")
	return frappe.get_all(
		"Payment Entry", {"party": customer, "payment_type": "Pay", "docstatus": 1}, pluck="paid_amount"
	)


class TestCancelCashOnDeliveryOrder(IntegrationTestCase):
	create_shopper = test_stock_hold.TestStockHold.create_shopper
	create_item = test_stock_hold.TestStockHold.create_item
	cart_line = test_stock_hold.TestStockHold.cart_line
	address_payload = test_stock_hold.TestStockHold.address_payload
	reach_payment = test_stock_hold.TestStockHold.reach_payment
	pay_cash_on_delivery = test_stock_hold.TestStockHold.pay_cash_on_delivery
	place = test_stock_hold.TestStockHold.place
	available = test_stock_hold.TestStockHold.available
	reserved = test_stock_hold.TestStockHold.reserved

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		commera_settings = frappe.get_cached_doc("Commera Settings")
		cls.default_price_list = commera_settings.get_default_price_list()
		cls.sale_price_list = commera_settings.get_sale_price_list()
		cls.warehouse = commera_settings.ecommerce_warehouse

	def setUp(self):
		test_stock_hold.TestStockHold.setUp(self)
		self.owner = make_staff_user(COMMERA_ADMIN)
		self.order_name = self.place((self.item, 1))
		frappe.set_user(self.owner)

	def test_cancelling_an_unconfirmed_order_frees_the_stock_it_held(self):
		self.assertEqual(self.available(), 0)
		self.assertEqual(get_cancellation(self.order_name), NOTHING_TO_REFUND)

		cancel_order(self.order_name)

		self.assertEqual(get_order_state(self.order_name), (2, "Cancelled"))
		self.assertEqual((self.available(), self.reserved()), (1, 0))
		self.assertEqual(get_payouts(self.order_name), [])
		self.assertIsNone(get_cancellation(self.order_name))
		with self.assertRaisesRegex(frappe.ValidationError, "already cancelled"):
			cancel_order(self.order_name)

	def test_cancelling_a_confirmed_order_frees_the_reserved_stock(self):
		confirm_order(self.order_name)
		self.assertEqual((self.available(), self.reserved()), (0, 1))

		cancel_order(self.order_name)

		self.assertEqual(get_order_state(self.order_name), (2, "Cancelled"))
		self.assertEqual((self.available(), self.reserved()), (1, 0))

	def test_an_order_being_packed_is_refused(self):
		confirm_order(self.order_name)
		mark_processing(self.order_name)

		self.assertIsNone(get_cancellation(self.order_name))
		with self.assertRaisesRegex(frappe.ValidationError, "being prepared for shipment"):
			cancel_order(self.order_name)
		self.assertEqual(get_order_state(self.order_name)[0], 1)

	def test_a_user_who_cannot_submit_orders_is_refused(self):
		frappe.set_user("Administrator")
		viewer = make_staff_user("Stock User")
		for user in (viewer, self.shopper):
			with self.subTest(user=user):
				frappe.set_user(user)
				self.assertIsNone(get_cancellation(self.order_name))
				with self.assertRaises(frappe.PermissionError):
					cancel_order(self.order_name)
		self.assertEqual(get_order_state(self.order_name)[0], 0)

	def test_a_payment_recorded_by_hand_is_refunded_before_the_order_is_cancelled(self):
		confirm_order(self.order_name)
		total = frappe.db.get_value("Sales Order", self.order_name, "rounded_total")
		record_payment(self.order_name, total)

		self.assertIsNone(get_cancellation(self.order_name))
		with self.assertRaisesRegex(frappe.ValidationError, "Refund the payment recorded"):
			cancel_order(self.order_name)

		create_order_refund(self.order_name, amount=total / 2)
		self.assertIsNone(get_cancellation(self.order_name))
		with self.assertRaisesRegex(frappe.ValidationError, "Refund the payment recorded"):
			cancel_order(self.order_name)
		self.assertEqual(get_order_state(self.order_name)[0], 1)

		create_order_refund(self.order_name)
		self.assertEqual(frappe.db.get_value("Sales Order", self.order_name, "status"), "Closed")
		self.assertIsNone(get_cancellation(self.order_name))
		frappe.get_doc("Sales Order", self.order_name).update_status("Draft")
		self.assertEqual(get_cancellation(self.order_name), {**NOTHING_TO_REFUND, "fully_refunded": True})
		cancel_order(self.order_name)

		self.assertEqual(get_order_state(self.order_name), (2, "Cancelled"))
		self.assertEqual(sum(get_payouts(self.order_name)), total)
		self.assertEqual((self.available(), self.reserved()), (1, 0))


class TestCancelPaidOrder(GiftCardCheckoutBase):
	def setUp(self):
		super().setUp()
		self.stripe = StubStripeClient()
		for patcher in (
			patch(
				"bwh_payments_core.connectors.stripe.gateway.StripeGateway.get_client",
				return_value=self.stripe,
			),
			patch.object(frappe.db, "commit"),
		):
			patcher.start()
			self.addCleanup(patcher.stop)

	def get_gateway_refunds(self, payment_request) -> list[float]:
		return frappe.get_all("Gateway Refund", {"payment_request": payment_request.name}, pluck="amount")

	def test_a_gateway_payment_goes_back_through_the_gateway(self):
		order, payment_request = self.place_split_order()
		frappe.set_user(self.admin_user)
		cancellation = get_cancellation(order.name)
		self.assertEqual(
			cancellation, {**NOTHING_TO_REFUND, "version": cancellation["version"], "gateway_refund": 100}
		)

		cancel_order(order.name, expected_version=cancellation["version"])

		self.assertEqual(get_order_state(order.name), (2, "Cancelled"))
		self.assertEqual(self.get_gateway_refunds(payment_request), [100])
		self.assertEqual(get_payouts(order.name), [100])

	def test_a_split_payment_goes_back_to_the_gateway_and_the_gift_card(self):
		card_name, card_code = self.issue_card(40.0)
		order, payment_request = self.place_split_order(gift_card_codes=[card_code])
		frappe.set_user(self.admin_user)
		cancellation = get_cancellation(order.name)
		self.assertEqual((cancellation["gateway_refund"], cancellation["gift_card_refund"]), (60, 40))

		cancel_order(order.name, expected_version=cancellation["version"])

		self.assertEqual(self.get_gateway_refunds(payment_request), [60])
		self.assertEqual(
			frappe.db.get_value("Commera Gift Card", card_name, ["balance", "status"]), (40, "Active")
		)

	def test_an_order_paid_by_gift_card_returns_the_balance(self):
		card_name, card_code = self.issue_card(150.0)
		order, _payment_request = self.place_split_order(gift_card_codes=[card_code])
		self.assertEqual(frappe.db.get_value("Commera Gift Card", card_name, "balance"), 50)
		frappe.set_user(self.admin_user)
		cancellation = get_cancellation(order.name)
		self.assertEqual((cancellation["gateway_refund"], cancellation["gift_card_refund"]), (0, 100))

		cancel_order(order.name, expected_version=cancellation["version"])

		self.assertEqual(get_order_state(order.name), (2, "Cancelled"))
		self.assertEqual(frappe.db.get_value("Commera Gift Card", card_name, "balance"), 150)

	def test_an_expired_gift_card_payment_leaves_the_action_off(self):
		card_name, card_code = self.issue_card(150.0)
		order, _payment_request = self.place_split_order(gift_card_codes=[card_code])
		frappe.db.set_value("Commera Gift Card", card_name, "expires_on", "2020-01-01")
		frappe.set_user(self.admin_user)

		self.assertIsNone(get_cancellation(order.name))
		with self.assertRaisesRegex(frappe.ValidationError, "cannot be fully refunded"):
			cancel_order(order.name)
		self.assertEqual(get_order_state(order.name)[0], 1)

	def test_only_the_rest_is_refunded_and_a_stale_confirmation_is_refused(self):
		order, payment_request = self.place_split_order()
		frappe.set_user(self.admin_user)
		reviewed = get_cancellation(order.name)
		create_order_refund(order.name, amount=30)

		with self.assertRaisesRegex(frappe.ValidationError, "refund has changed"):
			cancel_order(order.name, expected_version=reviewed["version"])
		self.assertEqual(get_order_state(order.name)[0], 1)

		cancellation = get_cancellation(order.name)
		self.assertEqual(cancellation["gateway_refund"], 70)
		cancel_order(order.name, expected_version=cancellation["version"])
		self.assertCountEqual(self.get_gateway_refunds(payment_request), [30, 70])

	def test_a_fully_refunded_order_is_cancelled_without_a_second_refund(self):
		order, payment_request = self.place_split_order()
		frappe.set_user(self.admin_user)
		create_order_refund(order.name)
		self.assertEqual(frappe.db.get_value("Sales Order", order.name, "status"), "Closed")
		self.assertIsNone(get_cancellation(order.name))
		frappe.set_user("Administrator")
		frappe.get_doc("Sales Order", order.name).update_status("Draft")
		frappe.set_user(self.admin_user)
		self.assertEqual(get_cancellation(order.name), {**NOTHING_TO_REFUND, "fully_refunded": True})

		cancel_order(order.name)

		self.assertEqual(get_order_state(order.name), (2, "Cancelled"))
		self.assertEqual(self.get_gateway_refunds(payment_request), [100])
		self.assertEqual(get_payouts(order.name), [100])

	def test_gift_cards_bought_in_the_order_are_disabled_unless_one_is_used(self):
		frappe.set_user(self.admin_user)
		product = create_gift_card_product(
			title=f"ZZ Cancel {frappe.generate_hash(length=6)}", denominations=[100], publish=1
		)
		item_code = product["variants"][0]["item_code"]
		for is_used in (False, True):
			with self.subTest(is_used=is_used):
				order, _payment_request = self.place_split_order(item_code=item_code)
				card_name = frappe.db.get_value("Commera Gift Card", {"sales_order": order.name}, "name")
				if is_used:
					ledger.debit(card_name, 40, transaction_type="Redeem", post_gl=0, note="Spent part")
				frappe.set_user(self.admin_user)
				cancellation = get_cancellation(order.name)
				if is_used:
					self.assertIsNone(cancellation)
					self.assertRaises(frappe.ValidationError, cancel_order, order.name)
					self.assertEqual(get_order_state(order.name)[0], 1)
				else:
					self.assertTrue(cancellation["disables_gift_cards"])
					cancel_order(order.name, expected_version=cancellation["version"])
					self.assertEqual(
						frappe.db.get_value("Commera Gift Card", card_name, "status"), "Disabled"
					)

	def test_staff_who_cannot_record_payments_cannot_refund_by_cancelling(self):
		order, payment_request = self.place_split_order()
		seller = make_staff_user("Sales User")
		frappe.set_user(seller)
		self.assertTrue(frappe.has_permission("Sales Order", "submit", order.name))
		self.assertIsNone(get_cancellation(order.name))

		with self.assertRaises(frappe.PermissionError):
			cancel_order(order.name)

		self.assertEqual(self.get_gateway_refunds(payment_request), [])


class TestCancelOrderPaidOutsideTheGateway(IntegrationTestCase):
	ensure_mode_of_payment = classmethod(test_order_refunds.TestOrderRefunds.ensure_mode_of_payment.__func__)
	make_paid_order = test_order_refunds.TestOrderRefunds.make_paid_order

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.ensure_mode_of_payment()

	@classmethod
	def tearDownClass(cls):
		super().tearDownClass()
		frappe.db.rollback()
		frappe.delete_doc("Mode of Payment", test_order_refunds.GATEWAY, ignore_missing=True, force=True)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit

	def setUp(self):
		self.addCleanup(frappe.set_user, "Administrator")
		self.owner = make_staff_user(COMMERA_ADMIN)

	def test_a_payment_with_no_gateway_session_is_recorded_as_a_manual_refund(self):
		order = self.make_paid_order()
		frappe.set_user(self.owner)
		cancellation = get_cancellation(order.name)
		total = flt(order.grand_total)
		self.assertEqual((cancellation["manual_refund"], cancellation["gateway_refund"]), (total, 0))

		cancel_order(order.name, expected_version=cancellation["version"])

		self.assertEqual(get_order_state(order.name), (2, "Cancelled"))
		self.assertEqual(get_payouts(order.name), [total])

	def test_an_unpaid_order_that_is_not_cash_on_delivery_leaves_the_action_off(self):
		order = make_test_sales_order()
		order.db_set("custom_ecommerce_payment_mode", None, update_modified=False)
		frappe.set_user(self.owner)

		self.assertIsNone(get_cancellation(order.name))
		with self.assertRaisesRegex(frappe.ValidationError, "No payment has been captured"):
			cancel_order(order.name)
		self.assertEqual(get_order_state(order.name)[0], 1)
