from contextlib import contextmanager
from unittest.mock import patch

import frappe
from bwh_payments_core.connectors.stripe.stub import StubStripeClient
from frappe.utils import add_to_date, now_datetime

from commera.checkout.jobs import close_overdue_discount_holds
from commera.discounts.codes import add_code, generate_codes
from commera.sdk import cart as cart_sdk
from commera.sdk import checkout as checkout_sdk
from commera.tests import test_gift_cards_checkout_refunds as gift_card_tests
from commera.tests import test_sdk_checkout
from commera.tests.test_sdk_checkout import BILLING_ADDRESS

GATEWAY = gift_card_tests.TEST_GATEWAY
HOLD = "Commera Discount Hold"


class DiscountHoldTestCase(gift_card_tests.GiftCardCheckoutBase):
	send_cart_token = test_sdk_checkout.TestSdkCheckout.send_cart_token
	allow_guest_checkout = test_sdk_checkout.TestSdkCheckout.allow_guest_checkout

	def setUp(self):
		super().setUp()
		frappe.cache.delete_keys("rl:*127.0.0.1*")
		self.use_stub_gateway()

	def use_stub_gateway(self):
		self.enable_stripe_gateway()
		client = patch(
			"bwh_payments_core.connectors.stripe.gateway.StripeGateway.get_client",
			return_value=StubStripeClient(),
		)
		client.start()
		self.addCleanup(client.stop)

	def create_discount(self, **values) -> str:
		frappe.set_user("Administrator")
		return (
			frappe.get_doc(
				{
					"doctype": "Commera Discount",
					"title": f"ZZ Hold {frappe.generate_hash(length=6)}",
					"discount_type": "Amount Off Order",
					"applies_to": "All Products",
					"value_type": "Fixed Amount",
					"value": 10,
					"currency": self.currency,
					**values,
				}
			)
			.insert(ignore_permissions=True)
			.name
		)

	def create_code(self, **values) -> str:
		return add_code(self.create_discount(**values), f"zz{frappe.generate_hash(length=8)}")

	def create_single_use_code(self) -> str:
		return generate_codes(self.create_discount(), 1, "ZZ")[0]

	@contextmanager
	def keep_transaction(self):
		"""The start commits and a failed start rolls back, which would end the test's own transaction."""
		with patch.object(frappe.db, "commit"):
			yield

	def fill_checkout(self, code: str | None = None, shopper: str | None = None, **address) -> dict:
		frappe.set_user(shopper or self.create_shopper_as_staff())
		return self.fill_session_checkout(code, **address)

	def fill_guest_checkout(self, email: str, code: str | None = None, **address) -> dict:
		self.allow_guest_checkout()
		token = frappe.generate_hash(length=32)
		self.send_cart_token(token)
		return {**self.fill_session_checkout(code, email=email, **address), "token": token}

	def fill_session_checkout(self, code: str | None, email: str | None = None, **address) -> dict:
		cart_sdk.add_lines([{"item_code": self.item, "qty": 1}])
		if code:
			cart_sdk.add_discount_code(code)
		state = checkout_sdk.set_addresses({**BILLING_ADDRESS, **address}, email=email)
		return {
			"user": frappe.session.user,
			"cart": state["cart"],
			"total": state["summary"]["amount_due"],
		}

	def create_shopper_as_staff(self) -> str:
		frappe.set_user("Administrator")
		return self.create_shopper()

	def open_payment(self, shopper_checkout: dict):
		if token := shopper_checkout.get("token"):
			self.send_cart_token(token)
		frappe.set_user(shopper_checkout["user"])
		with self.keep_transaction():
			checkout_sdk.start_payment(GATEWAY, expected_total=shopper_checkout["total"])
		frappe.set_user("Administrator")
		return frappe.get_last_doc(
			"Gateway Payment Request", {"ref_docname": shopper_checkout["cart"], "status": "Pending"}
		)

	def close_payment(self, payment_request, status: str):
		payment_request.reload()
		payment_request.status = status
		payment_request.save(ignore_permissions=True)
		payment_request.reload()

	def count_holds(self, shopper_checkout: dict) -> int:
		return frappe.db.count(HOLD, {"quotation": shopper_checkout["cart"]})

	def assert_refused(self, shopper_checkout: dict, message: str):
		with self.assertRaisesRegex(frappe.ValidationError, message):
			self.open_payment(shopper_checkout)
		frappe.set_user("Administrator")
		self.assertFalse(
			frappe.db.exists("Gateway Payment Request", {"ref_docname": shopper_checkout["cart"]})
		)


class TestDiscountHolds(DiscountHoldTestCase):
	def test_an_open_payment_holds_a_single_use_code(self):
		code = self.create_single_use_code()
		first, second = self.fill_checkout(code), self.fill_checkout(code)

		self.open_payment(first)

		self.assert_refused(second, "has already been used")

	def test_open_payments_count_toward_the_usage_limit(self):
		code = self.create_code(usage_limit=2)
		checkouts = [self.fill_checkout(code) for _shopper in range(3)]

		self.open_payment(checkouts[0])
		self.open_payment(checkouts[1])

		self.assert_refused(checkouts[2], "used up")

	def test_an_open_payment_takes_its_part_of_the_budget(self):
		code = self.create_code(budget=10)
		first, second = self.fill_checkout(code), self.fill_checkout(code)

		self.open_payment(first)

		self.assert_refused(second, "used up")

	def test_an_open_payment_holds_a_once_per_customer_discount(self):
		code = self.create_code(once_per_customer=1)
		checkouts = [self.fill_guest_checkout("zz-hold@example.com", code) for _cart in range(2)]

		self.open_payment(checkouts[0])

		self.assert_refused(checkouts[1], "already used")

	def test_an_open_payment_claims_the_first_order_of_any_discount(self):
		codes = [self.create_code(eligibility="First Order") for _discount in range(2)]
		checkouts = [self.fill_guest_checkout("zz-hold@example.com", code) for code in codes]

		self.open_payment(checkouts[0])

		self.assert_refused(checkouts[1], "total has changed")

	def test_an_automatic_discount_held_by_another_payment_comes_off_the_total(self):
		self.create_discount(method="Automatic", usage_limit=1)
		first, second = self.fill_checkout(), self.fill_checkout()
		self.assertEqual((first["total"], second["total"]), (90, 90))

		self.open_payment(first)

		self.assert_refused(second, "total has changed")
		frappe.set_user(second["user"])
		self.assertEqual(cart_sdk.get_priced_cart()["total"], 100)

	def test_a_shopper_can_start_their_own_payment_again(self):
		code = self.create_single_use_code()
		shopper_checkout = self.fill_checkout(code)
		first_request = self.open_payment(shopper_checkout)

		frappe.set_user(shopper_checkout["user"])
		self.assertEqual(cart_sdk.get_priced_cart()["total"], 90)
		second_request = self.open_payment(shopper_checkout)

		first_request.reload()
		self.assertEqual(first_request.status, "Cancelled")
		self.assertEqual(
			frappe.get_all(HOLD, {"quotation": shopper_checkout["cart"]}, pluck="gateway_payment_request"),
			[second_request.name],
		)

	def test_a_paid_order_uses_its_hold(self):
		code = self.create_code(usage_limit=2)
		checkouts = [self.fill_checkout(code) for _shopper in range(2)]
		requests = [self.open_payment(shopper_checkout) for shopper_checkout in checkouts]

		for payment_request in requests:
			self.close_payment(payment_request, "Paid")

		for shopper_checkout, payment_request in zip(checkouts, requests, strict=True):
			self.assertEqual(payment_request.ref_doctype, "Sales Order")
			self.assertEqual(self.count_holds(shopper_checkout), 0)
			self.assertFalse(
				frappe.db.exists(
					"Comment",
					{"reference_name": payment_request.ref_docname, "content": ("like", "%past the limit%")},
				)
			)
		self.assertEqual(frappe.db.get_value("Commera Discount Code", code.upper(), "times_used"), 2)

	def test_a_payment_that_closes_unpaid_frees_its_discount(self):
		for status in ("Not Paid", "Cancelled", "Expired"):
			with self.subTest(status=status):
				code = self.create_single_use_code()
				first, second = self.fill_checkout(code), self.fill_checkout(code)

				self.close_payment(self.open_payment(first), status)

				self.assertEqual(self.count_holds(first), 0)
				self.open_payment(second)

	def test_a_gateway_that_fails_to_start_frees_the_discount(self):
		code = self.create_single_use_code()
		shopper_checkout = self.fill_checkout(code)

		with (
			patch(
				"bwh_payments_core.connectors.stripe.gateway.StripeGateway.create_session",
				side_effect=RuntimeError("gateway down"),
			),
			patch.object(frappe.db, "rollback"),
			self.assertRaisesRegex(RuntimeError, "gateway down"),
		):
			self.open_payment(shopper_checkout)

		self.assertEqual(self.count_holds(shopper_checkout), 0)

	def test_an_overdue_payment_is_closed_at_its_gateway_before_its_discount_is_free(self):
		code = self.create_single_use_code()
		shopper_checkout = self.fill_checkout(code)
		payment_request = self.open_payment(shopper_checkout)
		self.make_overdue(shopper_checkout)

		with self.keep_transaction():
			close_overdue_discount_holds()

		payment_request.reload()
		self.assertEqual(payment_request.status, "Cancelled")
		self.assertEqual(StubStripeClient.sessions[payment_request.order_ref].status, "expired")
		self.assertEqual(self.count_holds(shopper_checkout), 0)

	def test_an_overdue_payment_that_was_captured_places_its_order(self):
		code = self.create_single_use_code()
		shopper_checkout = self.fill_checkout(code)
		payment_request = self.open_payment(shopper_checkout)
		StubStripeClient.pay(payment_request.order_ref)
		self.make_overdue(shopper_checkout)

		with self.keep_transaction():
			close_overdue_discount_holds()

		payment_request.reload()
		self.assertEqual((payment_request.status, payment_request.ref_doctype), ("Paid", "Sales Order"))
		self.assertEqual(self.count_holds(shopper_checkout), 0)

	def test_a_payment_its_gateway_cannot_cancel_keeps_the_discount_for_a_day(self):
		code = self.create_single_use_code()
		shopper_checkout = self.fill_checkout(code)
		self.open_payment(shopper_checkout)
		self.make_overdue(shopper_checkout)

		with (
			self.keep_transaction(),
			patch(
				"bwh_payments_core.connectors.stripe.gateway.StripeGateway.cancel_session", return_value=False
			),
		):
			close_overdue_discount_holds()
			self.assertEqual(self.count_holds(shopper_checkout), 1)

			frappe.db.set_value(
				HOLD,
				{"quotation": shopper_checkout["cart"]},
				"creation",
				add_to_date(now_datetime(), hours=-25),
			)
			close_overdue_discount_holds()
			self.assertEqual(self.count_holds(shopper_checkout), 0)

	def make_overdue(self, shopper_checkout: dict):
		frappe.db.set_value(
			HOLD,
			{"quotation": shopper_checkout["cart"]},
			"expires_at",
			add_to_date(now_datetime(), minutes=-1),
		)

	def test_an_unlimited_discount_needs_no_hold(self):
		shopper_checkout = self.fill_checkout(self.create_code())

		self.open_payment(shopper_checkout)

		self.assertEqual(self.count_holds(shopper_checkout), 0)

	def test_a_discount_a_shopper_is_paying_with_cannot_be_deleted(self):
		code = self.create_code(usage_limit=1)
		self.open_payment(self.fill_checkout(code))

		with self.assertRaisesRegex(frappe.ValidationError, "paying with this discount now"):
			frappe.delete_doc(
				"Commera Discount", frappe.db.get_value("Commera Discount Code", code.upper(), "discount")
			)

	def test_a_repeat_first_order_with_the_same_phone_is_refused(self):
		code = self.create_code(eligibility="First Order")
		first = self.fill_guest_checkout("zz-hold-one@example.com", code, phone="+966 500000042")
		self.close_payment(self.open_payment(first), "Paid")

		second = self.fill_guest_checkout("zz-hold-two@example.com", code, phone="+966500000042")

		self.assertEqual((first["total"], second["total"]), (90, 100))

	def test_a_new_phone_and_email_still_get_the_first_order_discount(self):
		code = self.create_code(eligibility="First Order")
		first = self.fill_guest_checkout("zz-hold-one@example.com", code, phone="+966 500000043")
		self.close_payment(self.open_payment(first), "Paid")

		second = self.fill_guest_checkout("zz-hold-two@example.com", code, phone="+966 500000044")

		self.assertEqual(second["total"], 90)


class TestParallelDiscountHolds(DiscountHoldTestCase):
	"""Commits on purpose: another connection only sees committed rows."""

	set_up_committed_run = gift_card_tests.TestGiftCardCheckoutConcurrency.setUp
	cleanup_committed_run = gift_card_tests.TestGiftCardCheckoutConcurrency.cleanup_committed_run
	run_parallel_threads = gift_card_tests.TestGiftCardCheckoutConcurrency.run_parallel_threads

	def setUp(self):
		self.set_up_committed_run()
		self.use_stub_gateway()

	def delete_discounts(self, discounts: list[str]):
		frappe.db.delete(HOLD, {"discount": ["in", discounts]})
		for discount in discounts:
			frappe.delete_doc("Commera Discount", discount, force=True)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit

	def start_together(self, discounts: list[str]) -> list:
		codes = [add_code(discount, f"zz{frappe.generate_hash(length=8)}") for discount in discounts]
		checkouts = [self.fill_checkout(code) for code in (codes[0], codes[-1])]
		frappe.set_user("Administrator")
		self.addCleanup(self.delete_discounts, discounts)
		self.addCleanup(
			self.cleanup_committed_run,
			quotations=[(row["user"], row["cart"], "") for row in checkouts],
			card_name="",
			shoppers=[row["user"] for row in checkouts],
			remove_gateway=True,
		)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit

		def start(shopper_checkout):
			frappe.set_user(shopper_checkout["user"])
			# Read before the lock, so this request's snapshot is older than the other shopper's hold.
			frappe.db.count(HOLD)
			return checkout_sdk.start_payment(GATEWAY, expected_total=shopper_checkout["total"])

		results, errors = self.run_parallel_threads(
			[lambda: start(checkouts[0]), lambda: start(checkouts[1])]
		)
		frappe.db.rollback()
		self.assertEqual(len([result for result in results if result]), 1, (results, errors))
		return frappe.get_all(HOLD, {"discount": ["in", discounts]})

	def test_two_shoppers_starting_payment_together_cannot_both_hold_the_last_use(self):
		holds = self.start_together([self.create_discount(usage_limit=1)])

		self.assertEqual(len(holds), 1)

	def test_one_shopper_starting_two_payments_together_claims_one_first_order(self):
		# Both carts use one phone, and each has its own first order discount.
		holds = self.start_together([self.create_discount(eligibility="First Order") for _index in range(2)])

		self.assertEqual(len(holds), 1)
