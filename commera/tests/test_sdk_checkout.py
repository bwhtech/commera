from unittest.mock import patch

import frappe
from bwh_payments_core.connectors.mpesa.stub import StubMpesaClient
from bwh_payments_core.connectors.stripe.stub import StubStripeClient
from frappe.auth import CookieManager
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, today
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request

from commera.api.storefront import browser_checkout
from commera.api.storefront import checkout as checkout_api
from commera.checkout import addresses as checkout_addresses
from commera.checkout.approval import get_cod_total_key
from commera.checkout.charges import get_charge_amount
from commera.checkout.cod import COD_PAYMENT_MODE
from commera.checkout.guest import CART_TOKEN_HEADER
from commera.checkout.payments import get_gateway_payment_request, resolve_checkout_payment
from commera.checkout.quotation import get_cart_quotation
from commera.checkout.refusals import CheckoutPriceChangedError
from commera.checkout.session import validate_cart_is_not_in_checkout
from commera.checkout.totals import get_payable_total
from commera.commera_payment_gateways.doctype.gateway_payment_request import test_gateway_payment_request
from commera.discounts.codes import add_code
from commera.sdk import cart as cart_sdk
from commera.sdk import checkout
from commera.sdk.types import (
	CheckoutPayment,
	CheckoutResult,
	CheckoutState,
	PaymentMethod,
	PaymentSession,
	PickupLocation,
	PlacedOrder,
	ShippingOption,
	ShippingOptions,
)
from commera.tests import test_cart_checkout, test_discount_codes, test_payment_hooks, test_plugin_events
from commera.tests.test_admin_orders import ensure_fiscal_year
from commera.tests.test_cart_checkout import deadlock_once_after, roll_back_retries_to_a_savepoint
from commera.tests.test_storefront_api import get_shopper_messages

BILLING_ADDRESS = {
	"first_name": "ZZ",
	"last_name": "Shopper",
	"address_line1": "1 Billing Street",
	"city": "Riyadh",
	"country": test_cart_checkout.COUNTRY,
	"phone": "+966500000001",
}
SHIPPING_ADDRESS = {**BILLING_ADDRESS, "address_line1": "2 Shipping Street"}
GATEWAY_REQUEST_CLASS = "commera.commera_payment_gateways.doctype.gateway_payment_request.gateway_payment_request.GatewayPaymentRequest"


class TestSdkCheckout(IntegrationTestCase):
	create_shopper = test_cart_checkout.TestCartCheckout.create_shopper
	create_item = test_cart_checkout.TestCartCheckout.create_item
	set_commera_settings = test_cart_checkout.TestCartCheckout.set_commera_settings
	set_store_pickup = test_cart_checkout.TestCartCheckout.set_store_pickup
	create_pickup_warehouse = test_cart_checkout.TestCartCheckout.create_pickup_warehouse
	create_shop_address = test_cart_checkout.TestCartCheckout.create_shop_address
	create_payment_request = test_cart_checkout.TestCartCheckout.create_payment_request
	quote_express = test_cart_checkout.TestCartCheckout.quote_express
	list_item = test_plugin_events.TestPluginEvents.list_item

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		commera_settings = frappe.get_cached_doc("Commera Settings")
		cls.default_price_list = commera_settings.get_default_price_list()
		cls.sale_price_list = commera_settings.get_sale_price_list()
		cls.warehouse = commera_settings.ecommerce_warehouse
		ensure_fiscal_year()

	def setUp(self):
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.cache.delete_keys("rl:*127.0.0.1*")
		self.shopper = self.create_shopper()
		self.item = self.create_item(sale_rate=test_cart_checkout.SALE_RATE)
		self.list_item(self.item)

	def fill_cart(self, user: str | None = None, qty: int = 1):
		frappe.set_user(user or self.shopper)
		cart_sdk.add_lines([{"item_code": self.item, "qty": qty}])

	def send_cart_token(self, token: str):
		if not hasattr(frappe.local, "request"):
			self.addCleanup(delattr, frappe.local, "request")
		frappe.local.request = Request(
			EnvironBuilder(
				path="/api/v2/method/commera.api.storefront.checkout.set_addresses",
				headers={CART_TOKEN_HEADER: token},
			).get_environ()
		)
		frappe.local.request_ip = "127.0.0.1"
		frappe.local.cookie_manager = CookieManager()
		frappe.set_user("Guest")

	def allow_guest_checkout(self, allow: int = 1):
		frappe.db.set_single_value("Commera Settings", "allow_guest_checkout", allow)
		frappe.clear_document_cache("Commera Settings", "Commera Settings")
		self.addCleanup(frappe.clear_document_cache, "Commera Settings", "Commera Settings")

	def assert_shape(self, result: dict, shape):
		self.assertEqual(set(result), shape.__required_keys__ | shape.__optional_keys__)

	def test_a_shopper_books_their_cart_to_a_new_address(self):
		self.fill_cart(qty=2)

		state = checkout_api.set_addresses(frappe.as_json(BILLING_ADDRESS))

		self.assert_shape(state, CheckoutState)
		quotation = get_cart_quotation()
		self.assertEqual(state["cart"], quotation.name)
		self.assertEqual([(row.item_code, row.qty) for row in quotation.items], [(self.item, 2)])
		self.assertEqual(state["billing_address"], state["shipping_address"])
		self.assertEqual(state["billing_address"]["address_line1"], "1 Billing Street")
		self.assertEqual(
			frappe.db.get_value("Dynamic Link", {"parent": quotation.customer_address}, "link_name"),
			quotation.party_name,
		)
		self.assertEqual(state["summary"]["items_total"], 2 * test_cart_checkout.SALE_RATE)

	def test_a_phone_in_arabic_digits_is_booked_in_western_digits(self):
		self.fill_cart()

		state = checkout.set_addresses({**BILLING_ADDRESS, "phone": "+٩٦٦٥٠٠٠٠٠٠٠١"})

		contact = frappe.db.get_value("Quotation", state["cart"], "contact_person")
		self.assertEqual(state["billing_address"]["phone"], "+966500000001")
		self.assertIn("+966500000001", frappe.get_all("Contact Phone", {"parent": contact}, pluck="phone"))

	def test_the_checkout_reads_back_after_the_address_step(self):
		self.fill_cart(qty=2)
		self.assertIsNone(checkout_api.get())

		saved_state = checkout.set_addresses(BILLING_ADDRESS)

		self.assertEqual(checkout_api.get(), saved_state)

	def test_a_shopper_ships_to_a_saved_address(self):
		self.fill_cart()
		saved_address = checkout.set_addresses(SHIPPING_ADDRESS)["billing_address"]["name"]

		state = checkout.set_addresses(BILLING_ADDRESS, saved_address)

		self.assertEqual(state["shipping_address"]["name"], saved_address)
		self.assertEqual(state["billing_address"]["address_line1"], "1 Billing Street")

	def test_another_shoppers_address_is_refused(self):
		self.fill_cart()
		saved_address = checkout.set_addresses(BILLING_ADDRESS)["billing_address"]["name"]
		frappe.set_user("Administrator")
		other_shopper = self.create_shopper()
		self.fill_cart(other_shopper)

		frappe.local.message_log = []
		with self.assertRaises(frappe.DoesNotExistError):
			checkout.set_addresses(saved_address)
		self.assertEqual(get_shopper_messages(), [f"Address {saved_address} not found"])

	def test_a_guest_books_their_cart_to_the_email_they_typed(self):
		self.allow_guest_checkout()
		self.send_cart_token(frappe.generate_hash(length=32))
		cart_sdk.add_lines([{"item_code": self.item, "qty": 1}])

		state = checkout.set_addresses(BILLING_ADDRESS, email="zz-guest@example.com")

		self.assertEqual(state["email"], "zz-guest@example.com")
		self.assertTrue(frappe.db.get_value("Quotation", state["cart"], "custom_guest_cart_key"))

	def test_a_guest_must_type_an_email_and_cannot_use_a_saved_address(self):
		self.allow_guest_checkout()
		self.send_cart_token(frappe.generate_hash(length=32))
		cart_sdk.add_lines([{"item_code": self.item, "qty": 1}])

		with self.assertRaises(frappe.ValidationError):
			checkout.set_addresses(BILLING_ADDRESS)
		state = checkout.set_addresses(BILLING_ADDRESS, email="zz-guest@example.com")
		with self.assertRaises(frappe.PermissionError):
			checkout.set_addresses(state["billing_address"]["name"], email="zz-guest@example.com")

	def test_a_guest_is_refused_while_guest_checkout_is_off(self):
		self.allow_guest_checkout(0)
		self.send_cart_token(frappe.generate_hash(length=32))

		for call in (
			lambda: checkout.set_addresses(BILLING_ADDRESS, email="zz-guest@example.com"),
			checkout.list_payment_methods,
		):
			with self.subTest(call=call), self.assertRaises(frappe.PermissionError):
				call()

	def test_a_shopper_picks_up_in_store(self):
		self.set_store_pickup(1)
		warehouse = self.create_pickup_warehouse()
		self.fill_cart()

		state = checkout_api.set_store_pickup(warehouse)

		self.assertTrue(state["is_store_pickup"])
		self.assertEqual(state["store"], warehouse)
		self.assertEqual(checkout.list_shipping_options()["reason"], "store_pickup")

	def test_pickup_locations_list_warehouses_with_a_shop_address(self):
		self.set_store_pickup(1)
		warehouse = self.create_pickup_warehouse()
		without_address = self.create_pickup_warehouse(with_address=False)

		locations = {location["id"]: location for location in checkout_api.list_pickup_locations()}

		self.assert_shape(locations[warehouse], PickupLocation)
		self.assertEqual(
			(locations[warehouse]["title"], locations[warehouse]["address_line1"]),
			("ZZ Pickup Counter", "1 Pickup Street"),
		)
		self.assertNotIn(without_address, locations)

	def test_no_pickup_locations_while_store_pickup_is_off(self):
		self.set_store_pickup(0)
		self.create_pickup_warehouse()

		self.assertEqual(checkout.list_pickup_locations(), [])

	def test_pickup_is_refused_while_store_pickup_is_off(self):
		self.set_store_pickup(0)
		warehouse = self.create_pickup_warehouse()
		self.fill_cart()

		with self.assertRaisesRegex(frappe.ValidationError, "Store pickup is not available"):
			checkout.set_store_pickup(warehouse)

	def test_options_wait_for_an_address(self):
		self.fill_cart()

		self.assertEqual(
			checkout.list_shipping_options(), {"options": [], "selected": None, "reason": "address_missing"}
		)

	def test_a_shopper_picks_a_delivery_option_priced_on_the_server(self):
		self.fill_cart()
		checkout.set_addresses(BILLING_ADDRESS)
		self.set_commera_settings({})

		with self.quote_express(50.0):
			options = checkout_api.list_shipping_options()
			state = checkout_api.set_shipping_option("ZZ Express")

		self.assert_shape(options, ShippingOptions)
		self.assert_shape(options["options"][0], ShippingOption)
		self.assertEqual((options["options"][0]["id"], options["options"][0]["amount"]), ("ZZ Express", 50.0))
		self.assertEqual(state["shipping_option"], "ZZ Express")
		self.assertEqual(state["summary"]["shipping"], 50.0)

	def test_an_option_the_cart_was_not_quoted_is_refused(self):
		self.fill_cart()
		checkout.set_addresses(BILLING_ADDRESS)

		with (
			self.quote_express(),
			self.assertRaisesRegex(frappe.ValidationError, "is not available"),
		):
			checkout.set_shipping_option("ZZ Teleport")

	def test_picking_an_option_brings_a_changed_cart_into_checkout(self):
		self.fill_cart()
		checkout.set_addresses(BILLING_ADDRESS)
		self.set_commera_settings({})
		cart_sdk.add_lines([{"item_code": self.item, "qty": 2}])

		with self.quote_express():
			checkout.set_shipping_option("ZZ Express")

		self.assertEqual([row.qty for row in get_cart_quotation().items], [3])

	def test_cash_on_delivery_is_listed_last(self):
		self.set_commera_settings({"cod_enabled": 1, "cod_charge": 0})
		self.fill_cart()

		methods = checkout_api.list_payment_methods()

		self.assert_shape(methods[-1], PaymentMethod)
		self.assertEqual(
			methods[-1],
			{
				"id": COD_PAYMENT_MODE,
				"title": "Cash on Delivery",
				"is_cash_on_delivery": True,
				"collects_phone": False,
			},
		)

	def test_a_cash_on_delivery_order_is_placed_on_complete_and_owned_by_the_shopper(self):
		self.set_commera_settings({"cod_enabled": 1, "cod_charge": 0})
		self.fill_cart()
		state = checkout.set_addresses(BILLING_ADDRESS)

		session = checkout_api.start_payment(COD_PAYMENT_MODE, state["summary"]["cash_on_delivery"]["total"])
		self.assertFalse(frappe.db.exists("Sales Order Item", {"prevdoc_docname": session["reference_id"]}))
		result = checkout_api.complete(session["reference_id"])

		self.assert_shape(session, PaymentSession)
		self.assertIn("/account/orders/confirmation", session["redirect_url"])
		self.assert_shape(result, CheckoutResult)
		self.assert_shape(result["order"], PlacedOrder)
		self.assertEqual(result["status"], "Paid")
		self.assertEqual(frappe.db.get_value("Sales Order", result["order"]["name"], "owner"), self.shopper)

	def test_stock_lost_after_review_prevents_checkout_and_cod_completion(self):
		self.set_commera_settings({"cod_enabled": 1, "cod_charge": 0})
		self.fill_cart()
		reviewed = checkout.set_addresses(BILLING_ADDRESS)
		session = checkout.start_payment(COD_PAYMENT_MODE, expected_version=reviewed["version"])
		frappe.db.set_value("Bin", {"item_code": self.item, "warehouse": self.warehouse}, "actual_qty", 0)

		with self.assertRaisesRegex(frappe.ValidationError, "out of stock"):
			checkout.complete(session["reference_id"])
		with self.assertRaisesRegex(frappe.ValidationError, "out of stock"):
			checkout.start_payment(COD_PAYMENT_MODE, expected_version=reviewed["version"])
		self.assertFalse(frappe.db.exists("Sales Order Item", {"prevdoc_docname": session["reference_id"]}))

	def test_a_total_the_shopper_was_not_shown_is_refused(self):
		self.set_commera_settings({"cod_enabled": 1, "cod_charge": 0})
		self.fill_cart()
		checkout.set_addresses(BILLING_ADDRESS)

		with self.assertRaises(CheckoutPriceChangedError):
			checkout.start_payment(COD_PAYMENT_MODE, expected_total=1)

	def test_personalization_is_part_of_the_checkout_review(self):
		from commera.checkout.approval import get_checkout_version

		self.fill_cart()
		checkout.set_addresses(BILLING_ADDRESS)
		cart = get_cart_quotation()
		version = get_checkout_version(cart)
		cart.items[0].custom_line_attributes = '{"name": "Sam"}'
		self.assertNotEqual(version, get_checkout_version(cart))
		cart.items[0].custom_line_attributes = None
		cart.custom_cart_attributes = '{"gift": "yes"}'
		self.assertNotEqual(version, get_checkout_version(cart))

	def test_payment_needs_the_checkout_the_buyer_reviewed(self):
		self.set_commera_settings({"cod_enabled": 1, "cod_charge": 0})
		self.fill_cart()
		checkout.set_addresses(BILLING_ADDRESS)
		reviewed = checkout.get()
		self.assertEqual(checkout.get()["version"], reviewed["version"])

		checkout.set_addresses({**BILLING_ADDRESS, "address_line1": "9 Other Street"})
		changed = checkout.get()
		self.assertEqual(changed["summary"]["total"], reviewed["summary"]["total"])
		with self.assertRaisesRegex(CheckoutPriceChangedError, "checkout has changed"):
			checkout.start_payment(COD_PAYMENT_MODE, expected_version=reviewed["version"])

		session = checkout.start_payment(COD_PAYMENT_MODE, expected_version=changed["version"])
		self.assertEqual(session["reference_id"], changed["cart"])

	def test_an_edit_to_a_saved_address_changes_the_checkout_version(self):
		self.set_commera_settings({"cod_enabled": 1, "cod_charge": 0})
		self.fill_cart()
		reviewed = checkout.set_addresses(BILLING_ADDRESS)

		address = frappe.get_doc("Address", reviewed["billing_address"]["name"])
		address.address_line1 = "9 Other Street"
		address.save(ignore_permissions=True)

		self.assertNotEqual(checkout.get()["version"], reviewed["version"])
		with self.assertRaisesRegex(CheckoutPriceChangedError, "checkout has changed"):
			checkout.start_payment(COD_PAYMENT_MODE, expected_version=reviewed["version"])

	def test_cash_on_delivery_places_only_the_checkout_the_buyer_reviewed(self):
		self.set_commera_settings({"cod_enabled": 1, "cod_charge": 0})
		self.fill_cart()
		reviewed = checkout.set_addresses(BILLING_ADDRESS)
		session = checkout.start_payment(COD_PAYMENT_MODE, expected_version=reviewed["version"])

		checkout.set_addresses(SHIPPING_ADDRESS)
		with self.assertRaisesRegex(CheckoutPriceChangedError, "checkout has changed"):
			checkout.complete(session["reference_id"])
		self.assertFalse(frappe.db.exists("Sales Order Item", {"prevdoc_docname": session["reference_id"]}))

	def test_the_checkout_version_follows_content_not_timestamps(self):
		self.set_commera_settings({"cod_enabled": 1, "cod_charge": 0})
		self.fill_cart()
		reviewed = checkout.set_addresses(BILLING_ADDRESS)
		address_name = reviewed["billing_address"]["name"]

		frappe.db.set_value("Address", address_name, "address_line1", "9 Other Street", update_modified=False)
		self.assertNotEqual(checkout.get()["version"], reviewed["version"])
		frappe.db.set_value(
			"Address", address_name, "address_line1", "1 Billing Street", update_modified=False
		)
		self.assertEqual(checkout.get()["version"], reviewed["version"])

	def test_an_ordinary_cash_on_delivery_start_clears_an_agents_review(self):
		self.set_commera_settings({"cod_enabled": 1, "cod_charge": 0})
		self.fill_cart()
		reviewed = checkout.set_addresses(BILLING_ADDRESS)
		checkout.start_payment(COD_PAYMENT_MODE, expected_version=reviewed["version"])

		checkout.set_addresses(SHIPPING_ADDRESS)
		session = checkout.start_payment(COD_PAYMENT_MODE)

		self.assertEqual(checkout.complete(session["reference_id"])["status"], "Paid")

	def test_a_reviewed_cash_on_delivery_total_survives_a_lost_cache_key(self):
		self.set_commera_settings({"cod_enabled": 1, "cod_charge": 0})
		self.fill_cart()
		reviewed = checkout.set_addresses(BILLING_ADDRESS)
		session = checkout.start_payment(COD_PAYMENT_MODE, expected_version=reviewed["version"])

		frappe.cache.delete_value(get_cod_total_key(session["reference_id"]))
		self.set_commera_settings({"cod_charge": 25, "cod_charge_applicable_below": 10_000_000})
		# The confirmation page names the payment mode itself, so placement does not need the cache key.
		with self.assertRaisesRegex(CheckoutPriceChangedError, "total has changed"):
			resolve_checkout_payment(session["reference_id"], COD_PAYMENT_MODE)
		self.assertFalse(frappe.db.exists("Sales Order Item", {"prevdoc_docname": session["reference_id"]}))

	def test_a_reviewed_cash_on_delivery_order_completes_without_its_cache_key(self):
		self.set_commera_settings({"cod_enabled": 1, "cod_charge": 0})
		self.fill_cart()
		reviewed = checkout.set_addresses(BILLING_ADDRESS)
		session = checkout.start_payment(COD_PAYMENT_MODE, expected_version=reviewed["version"])

		frappe.cache.delete_value(get_cod_total_key(session["reference_id"]))

		self.assertEqual(checkout.complete(session["reference_id"])["status"], "Paid")

	def test_the_checkout_lists_the_lines_its_version_covers(self):
		self.fill_cart()
		state = checkout.set_addresses(BILLING_ADDRESS)
		quotation = frappe.get_doc("Quotation", state["cart"])

		self.assertEqual(
			[(item["item_code"], item["qty"]) for item in state["items"]],
			[(row.item_code, row.qty) for row in quotation.items],
		)
		self.assertEqual(state["currency"], quotation.currency)

	def test_cash_on_delivery_from_a_reviewed_checkout_is_placed(self):
		self.set_commera_settings({"cod_enabled": 1, "cod_charge": 0})
		self.fill_cart()
		reviewed = checkout.set_addresses(BILLING_ADDRESS)
		session = checkout.start_payment(COD_PAYMENT_MODE, expected_version=reviewed["version"])

		self.assertEqual(checkout.complete(session["reference_id"])["status"], "Paid")

	def test_payment_is_refused_for_a_cart_changed_since_checkout_began(self):
		self.set_commera_settings({"cod_enabled": 1, "cod_charge": 0})
		self.fill_cart()
		checkout.set_addresses(BILLING_ADDRESS)
		cart_sdk.add_lines([{"item_code": self.item, "qty": 1}])

		with self.assertRaises(CheckoutPriceChangedError):
			checkout.start_payment(COD_PAYMENT_MODE)

	def test_complete_never_places_cash_on_delivery_that_was_not_started(self):
		self.set_commera_settings({"cod_enabled": 1, "cod_charge": 0})
		self.fill_cart()
		checkout.set_addresses(BILLING_ADDRESS)
		quotation_name = get_cart_quotation().name
		# Redis can retain a COD total for the quotation name reused after a rollback.
		frappe.cache.delete_value(get_cod_total_key(quotation_name))

		with self.assertRaisesRegex(frappe.ValidationError, "No payment record"):
			checkout.complete()
		self.assertFalse(frappe.db.exists("Sales Order Item", {"prevdoc_docname": quotation_name}))

	def test_an_address_step_that_lost_a_deadlock_is_saved_on_the_retry(self):
		self.fill_cart()
		roll_back_retries_to_a_savepoint(self)
		save_contact_details = deadlock_once_after(checkout_addresses.save_contact_details)

		with patch("commera.checkout.addresses.save_contact_details", save_contact_details):
			state = checkout_api.set_addresses(BILLING_ADDRESS)

		self.assertEqual(save_contact_details.call_count, 2)
		self.assertEqual(state["billing_address"]["address_line1"], BILLING_ADDRESS["address_line1"])
		self.assertEqual(get_cart_quotation().customer_address, state["billing_address"]["name"])

	def test_complete_reports_a_gateway_payment_still_pending(self):
		self.fill_cart()
		cart_name = checkout.set_addresses(BILLING_ADDRESS)["cart"]
		self.create_payment_request(cart_name, "Pending")

		with patch(f"{GATEWAY_REQUEST_CLASS}.sync_status") as sync_status:
			result = checkout.complete()

		sync_status.assert_called_once()
		self.assertEqual(
			(result["status"], result["order"], result["gateway"], result["payment"]["collects_phone"]),
			("Pending", None, None, False),
		)

	def test_a_cart_with_a_payment_under_way_cannot_change(self):
		self.fill_cart()
		cart_name = checkout.set_addresses(BILLING_ADDRESS)["cart"]
		self.create_payment_request(cart_name, "Pending")

		with (
			patch(f"{GATEWAY_REQUEST_CLASS}.release_if_unpaid", return_value=False),
			self.assertRaisesRegex(frappe.ValidationError, "already in progress"),
		):
			checkout.set_addresses(SHIPPING_ADDRESS)

	def test_a_stale_payment_start_does_not_release_the_live_session(self):
		self.set_commera_settings({"cod_enabled": 1, "cod_charge": 0})
		self.fill_cart()
		cart_name = checkout.set_addresses(BILLING_ADDRESS)["cart"]
		with self.quote_express(50):
			checkout.set_shipping_option("ZZ Express")
		total = get_payable_total(get_cart_quotation(), COD_PAYMENT_MODE)
		self.create_payment_request(cart_name, "Pending")

		for start, expected, message in (
			(checkout.start_payment, {"expected_version": "stale"}, "checkout has changed"),
			(checkout.start_payment, {"expected_total": total}, "order total has changed"),
			(
				browser_checkout.initiate_checkout_with_mode,
				{"delivery_option": "ZZ Express", "expected_total": total},
				"order total has changed",
			),
		):
			with (
				self.subTest(start=start.__name__, expected=expected),
				self.quote_express(75),
				patch(f"{GATEWAY_REQUEST_CLASS}.release_if_unpaid", return_value=True) as release,
			):
				with self.assertRaisesRegex(CheckoutPriceChangedError, message):
					start(COD_PAYMENT_MODE, **expected)
				release.assert_not_called()

	def test_payment_preflight_checks_an_exhausted_coupon_without_locking_counters(self):
		from commera.discounts.usage import check_discount_capacity
		from commera.tests.test_admin_fulfilment import record_queries

		self.fill_cart()
		checkout.set_addresses(BILLING_ADDRESS)
		self.currency = get_cart_quotation().currency
		discount = test_discount_codes.DiscountCodeTestCase.create_discount(self, amount=10, usage_limit=1)
		code = add_code(discount, f"zz{frappe.generate_hash(length=8)}")
		cart_sdk.add_discount_code(code)
		quotation = get_cart_quotation()
		queries = record_queries(lambda: check_discount_capacity(quotation, for_update=False))
		counters = [query for query in queries if "tabcommera discount" in query]
		self.assertTrue(counters)
		self.assertFalse(any("for update" in query for query in counters))
		frappe.db.set_value("Commera Discount", discount, "times_used", 1)
		with self.assertRaisesRegex(frappe.ValidationError, "used up"):
			check_discount_capacity(quotation, for_update=False)

	def test_an_expired_coupon_keeps_the_pending_session_total(self):
		self.set_commera_settings({"cod_enabled": 1, "cod_charge": 0})
		self.fill_cart()
		cart_name = checkout.set_addresses(BILLING_ADDRESS)["cart"]
		self.currency = get_cart_quotation().currency
		fixtures = test_discount_codes.DiscountCodeTestCase
		discount = fixtures.create_discount(self, amount=10)
		code = add_code(discount, f"zz{frappe.generate_hash(length=8)}")
		cart_sdk.add_discount_code(code)
		quotation = get_cart_quotation()
		total = get_charge_amount(quotation)
		request_name = self.create_payment_request(cart_name, "Pending")
		frappe.db.set_value("Gateway Payment Request", request_name, "amount", total)
		frappe.db.set_value("Commera Discount", discount, "ends_on", add_days(today(), -1))
		frappe.clear_document_cache("Commera Discount", discount)

		with (
			patch.object(frappe.db, "commit"),
			patch(f"{GATEWAY_REQUEST_CLASS}.release_if_unpaid") as release,
			self.assertRaisesRegex(CheckoutPriceChangedError, "has expired"),
		):
			browser_checkout.initiate_checkout_with_mode(COD_PAYMENT_MODE)

		release.assert_not_called()
		quotation.reload()
		self.assertEqual(quotation.custom_discount_codes, code)
		self.assertEqual(get_charge_amount(quotation), total)
		self.assertEqual(
			frappe.db.get_value("Gateway Payment Request", request_name, ["status", "amount"]),
			("Pending", total),
		)

	def test_a_payment_found_during_delivery_repricing_places_the_original_order(self):
		StubStripeClient.reset()
		test_gateway_payment_request.configure_stripe_gateway()
		self.addCleanup(test_gateway_payment_request.remove_stripe_gateway)
		test_payment_hooks.TestPaymentHookIdempotency.ensure_mode_of_payment()
		self.set_commera_settings({"cod_enabled": 1, "cod_charge": 0})
		self.fill_cart()
		checkout.set_addresses(BILLING_ADDRESS)
		with self.quote_express(50), patch.object(frappe.db, "commit"):
			checkout.set_shipping_option("ZZ Express")
			checkout.start_payment(test_gateway_payment_request.GATEWAY)
		quotation = get_cart_quotation()
		total = get_charge_amount(quotation)
		request = get_gateway_payment_request(quotation.name)
		StubStripeClient.pay(request.order_ref)

		with (
			self.quote_express(75),
			patch.object(frappe.db, "commit") as commit,
			self.assertRaisesRegex(frappe.ValidationError, "already been paid"),
		):
			checkout.start_payment(COD_PAYMENT_MODE)

		commit.assert_called_once()
		quotation.reload()
		request.reload()
		self.assertEqual(get_charge_amount(quotation), total)
		self.assertEqual((request.status, request.ref_doctype), ("Paid", "Sales Order"))
		order = frappe.get_doc("Sales Order", request.ref_docname)
		self.assertEqual(get_charge_amount(order), total)

	def test_address_and_checkout_release_the_session_once(self):
		self.set_commera_settings({"cod_enabled": 1, "cod_charge": 0})
		self.fill_cart()
		cart_name = checkout.set_addresses(BILLING_ADDRESS)["cart"]
		self.create_payment_request(cart_name, "Pending")
		self.addCleanup(frappe.cache.delete_value, get_cod_total_key(cart_name))

		for name, edit in (
			("address", lambda: checkout.set_addresses(SHIPPING_ADDRESS)),
			("checkout", lambda: browser_checkout.initiate_checkout_with_mode(COD_PAYMENT_MODE)),
		):
			with (
				self.subTest(path=name),
				patch(f"{GATEWAY_REQUEST_CLASS}.release_if_unpaid", return_value=True) as release,
			):
				edit()
				release.assert_called_once()

	def test_shipping_uses_one_checkout_guard(self):
		from commera.checkout import session as checkout_session

		self.fill_cart()
		checkout.set_addresses(BILLING_ADDRESS)

		with patch.object(
			checkout_session, "recheck_cart_checkout", wraps=checkout_session.recheck_cart_checkout
		) as recheck:
			checkout.set_shipping_option(None)

		recheck.assert_called_once()

	def test_another_shoppers_payment_cannot_be_completed(self):
		self.set_commera_settings({"cod_enabled": 1, "cod_charge": 0})
		self.fill_cart()
		checkout.set_addresses(BILLING_ADDRESS)
		reference_id = checkout.start_payment(COD_PAYMENT_MODE)["reference_id"]
		frappe.set_user("Administrator")
		other_shopper = self.create_shopper()
		frappe.set_user(other_shopper)

		with self.assertRaises(frappe.PermissionError):
			checkout.complete(reference_id)

	configure_mpesa = test_gateway_payment_request.TestMpesaPaymentRequest.configure_mpesa

	def start_mpesa_payment(self, phone: str = "254712345678"):
		"""A pending M-Pesa request on the shopper's cart, as checkout opens one."""
		StubMpesaClient.reset()
		self.addCleanup(frappe.clear_document_cache, "Mpesa Gateway Settings", "Mpesa Gateway Settings")
		frappe.set_user("Administrator")
		self.configure_mpesa()
		self.fill_cart()
		cart_name = checkout.set_addresses(BILLING_ADDRESS)["cart"]
		frappe.set_user("Administrator")
		payment_request = frappe.get_doc(
			{
				"doctype": "Gateway Payment Request",
				"gateway": "M-Pesa",
				"amount": 500,
				"currency_code": "KES",
				"ref_doctype": "Quotation",
				"ref_docname": cart_name,
				"customer_phone": phone,
			}
		).insert(ignore_permissions=True)
		self.addCleanup(frappe.cache.delete_value, f"commera:mpesa_query:{payment_request.name}")
		frappe.set_user(self.shopper)
		return payment_request

	def test_only_a_method_that_charges_a_phone_collects_one(self):
		frappe.set_user("Administrator")
		self.configure_mpesa()
		test_gateway_payment_request.configure_stripe_gateway()
		self.addCleanup(test_gateway_payment_request.remove_stripe_gateway)
		methods = ["M-Pesa", "Stripe Test Gateway", COD_PAYMENT_MODE]

		with patch("commera.sdk.checkout.get_checkout_payment_methods", return_value=methods):
			listed = checkout.list_payment_methods()

		self.assertEqual(
			{method["id"]: method["collects_phone"] for method in listed},
			{"M-Pesa": True, "Stripe Test Gateway": False, COD_PAYMENT_MODE: False},
		)

	def test_the_payment_phone_does_not_change_the_checkout_version(self):
		self.set_commera_settings({"cod_enabled": 1, "cod_charge": 0})
		self.fill_cart()
		reviewed = checkout.set_addresses(BILLING_ADDRESS)

		session = checkout_api.start_payment(
			COD_PAYMENT_MODE, expected_version=reviewed["version"], payment_phone="0712345678"
		)

		self.assertEqual(session["reference_id"], reviewed["cart"])
		self.assertEqual(
			frappe.db.get_value("Address", reviewed["billing_address"]["name"], "phone"),
			BILLING_ADDRESS["phone"],
		)

	def test_a_pending_mpesa_payment_names_the_phone_to_its_owner_only(self):
		payment_request = self.start_mpesa_payment()

		result = checkout_api.complete(payment_request.ref_docname)

		self.assert_shape(result["payment"], CheckoutPayment)
		self.assertEqual(result["status"], "Pending")
		self.assertEqual(
			{
				key: result["payment"][key]
				for key in ("collects_phone", "phone", "amount", "currency", "message")
			},
			{
				"collects_phone": True,
				"phone": "0712 345 678",
				"amount": 500,
				"currency": "KES",
				"message": None,
			},
		)
		frappe.set_user("Administrator")
		frappe.set_user(self.create_shopper())
		with self.assertRaises(frappe.PermissionError):
			checkout.complete(payment_request.ref_docname)

	def test_a_failed_mpesa_payment_explains_itself_without_safaricoms_text(self):
		payment_request = self.start_mpesa_payment()
		StubMpesaClient.expire(payment_request.order_ref)
		key = f"commera:prompt_review:{payment_request.name}"
		frappe.cache.set_value(key, "original-review", expires_in_sec=60)
		self.addCleanup(frappe.cache.delete_value, key)

		result = checkout.complete(payment_request.ref_docname)
		self.assertEqual(result["payment"]["reviewed_version"], "original-review")

		self.assertEqual(result["status"], "Expired")
		self.assertNotIn("status_reason", result["payment"])
		self.assertNotIn("DS timeout", frappe.as_json(result))
		self.assertEqual(result["payment"]["reason_code"], "phone_unreachable")
		self.assertEqual(
			(result["payment"]["message"], result["payment"]["detail"]),
			(
				"The prompt did not reach \u20660712 345 678\u2069. Make sure that the phone is on and has"
				" network, and that the number is correct.",
				"No money was taken. Your cart is still saved.",
			),
		)

	def test_an_mpesa_prompt_in_progress_names_the_phone(self):
		payment_request = self.start_mpesa_payment()

		with self.assertRaises(frappe.ValidationError) as raised:
			validate_cart_is_not_in_checkout(payment_request.ref_docname)

		self.assertEqual(
			str(raised.exception),
			"We sent an M-Pesa prompt to \u20660712 345 678\u2069. Wait for it to end, then try again.",
		)
