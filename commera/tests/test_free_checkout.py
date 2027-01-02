from unittest.mock import patch

import frappe

from commera.api.admin.orders import get_orders
from commera.api.storefront import checkout as checkout_api
from commera.api.storefront.browser_checkout import initiate_checkout_with_mode
from commera.checkout.addresses import get_address_saved_response
from commera.checkout.cod import COD_PAYMENT_MODE
from commera.checkout.quotation import get_cart_quotation
from commera.checkout.refusals import CheckoutPriceChangedError
from commera.checkout.session import save_cart_quotation
from commera.discounts.codes import add_code
from commera.orders.payments import describe_payment, read_paid_orders
from commera.sdk import cart as cart_sdk
from commera.sdk import checkout
from commera.tests import test_cart_checkout, test_sdk_checkout
from commera.tests.test_checkout_charges import COD_FEE, ShippingRuleTestCase
from commera.tests.test_market_payment_methods import make_gateway
from commera.tests.test_sdk_checkout import BILLING_ADDRESS, GATEWAY_REQUEST_CLASS

GATEWAY = "ZZ Free Checkout Gateway"


class TestFreeCheckout(ShippingRuleTestCase):
	def setUp(self):
		super().setUp()
		self.set_settings(shipping_rule=None)

	def enable_gateway(self):
		make_gateway(GATEWAY, "Stripe Gateway Settings")
		self.set_stripe_success_url("https://example.com/paid")

	def set_stripe_success_url(self, success_url: str):
		self.addCleanup(frappe.clear_document_cache, "Stripe Gateway Settings", "Stripe Gateway Settings")
		frappe.db.set_single_value("Stripe Gateway Settings", "success_url", success_url)
		frappe.clear_document_cache("Stripe Gateway Settings", "Stripe Gateway Settings")

	def fill_discounted_cart(self, percentage: float):
		self.fill_cart()
		self.code = self.make_order_code(percentage)
		cart_sdk.add_discount_code(self.code)
		return checkout.set_addresses(BILLING_ADDRESS)

	def make_order_code(self, percentage: float) -> str:
		frappe.set_user("Administrator")
		discount = frappe.get_doc(
			{
				"doctype": "Commera Discount",
				"title": f"ZZ Free {frappe.generate_hash(length=6)}",
				"discount_type": "Amount Off Order",
				"applies_to": "All Products",
				"value_type": "Percentage",
				"value": percentage,
				"currency": frappe.get_cached_value("Company", self.company, "default_currency"),
			}
		).insert(ignore_permissions=True)
		frappe.set_user(self.shopper)
		return add_code(discount.name, f"zz{frappe.generate_hash(length=8)}")

	def gateway_requests(self, quotation: str) -> list[str]:
		return frappe.get_all("Gateway Payment Request", {"ref_docname": quotation}, pluck="name")

	def test_a_free_cart_skips_the_chosen_gateway_and_is_invoiced(self):
		self.enable_gateway()
		state = self.fill_discounted_cart(100)
		self.assertEqual(state["summary"]["total"], 0)

		with (
			patch(
				"commera.checkout.payments.get_checkout_payment_methods",
				side_effect=AssertionError("gateway lookup"),
			),
			patch(f"{GATEWAY_REQUEST_CLASS}.insert", side_effect=AssertionError("gateway request")),
		):
			session = checkout.start_payment(GATEWAY, 0, state["version"])
		result = checkout.complete(session["reference_id"])

		self.assertIn("/account/orders/confirmation", session["redirect_url"])
		self.assertEqual(result["status"], "Paid")
		sales_order = frappe.get_doc("Sales Order", result["order"]["name"])
		self.assertEqual((sales_order.docstatus, sales_order.grand_total), (1, 0))
		self.assertFalse(sales_order.custom_ecommerce_payment_mode)
		invoices = frappe.get_all(
			"Sales Invoice Item", {"sales_order": sales_order.name, "docstatus": 1}, pluck="parent"
		)
		self.assertEqual(len(set(invoices)), 1)
		invoice = frappe.get_doc("Sales Invoice", invoices[0])
		self.assertEqual((invoice.status, invoice.grand_total, invoice.outstanding_amount), ("Paid", 0, 0))
		self.assertFalse(frappe.db.exists("Payment Entry Reference", {"reference_name": invoice.name}))
		self.assertIn(sales_order.name, read_paid_orders([sales_order.name]))
		self.assertEqual(describe_payment(sales_order)["key"], "paid")
		self.assertEqual(self.gateway_requests(session["reference_id"]), [])
		self.assertEqual(
			frappe.db.count("Commera Event", {"event": "order_paid", "reference_name": sales_order.name}), 1
		)

	def test_no_payment_method_and_two_confirmations_place_one_order(self):
		self.set_settings(cod_enabled=0)
		state = self.fill_discounted_cart(100)
		with patch("commera.checkout.gateways.get_payment_modes_for_currency", side_effect=AssertionError):
			self.assertEqual(checkout.list_payment_methods(), [])
			session = checkout_api.start_payment(expected_total=0, expected_version=state["version"])

		first = checkout.complete(session["reference_id"])
		second = checkout.complete(session["reference_id"])

		self.assertEqual(first["order"]["name"], second["order"]["name"])
		self.assertEqual(
			frappe.db.count(
				"Commera Event", {"event": "order_paid", "reference_name": first["order"]["name"]}
			),
			1,
		)

	def test_legacy_address_and_payment_skip_gateway_selection(self):
		state = self.fill_discounted_cart(100)
		with patch("commera.checkout.gateways.get_payment_modes_for_currency", side_effect=AssertionError):
			self.assertEqual(get_address_saved_response(get_cart_quotation())["payment_methods"], [])
			session = initiate_checkout_with_mode(expected_total=0)
		self.assertIn("/account/orders/confirmation", session["order_url"])
		self.assertFalse(self.gateway_requests(state["cart"]))

	def test_a_guest_can_place_and_confirm_a_free_order(self):
		self.set_settings(allow_guest_checkout=1, cod_enabled=0)
		code = self.make_order_code(100)
		test_sdk_checkout.TestSdkCheckout.send_cart_token(self, frappe.generate_hash(length=32))
		cart_sdk.add_lines([{"item_code": self.item, "qty": 1}])
		cart_sdk.add_discount_code(code)
		state = checkout.set_addresses(BILLING_ADDRESS, email="zz-guest@example.com")
		with patch("commera.checkout.gateways.get_payment_modes_for_currency", side_effect=AssertionError):
			self.assertEqual(checkout.list_payment_methods(), [])
			session = checkout.start_payment(expected_total=0, expected_version=state["version"])
		result = checkout.complete(session["reference_id"])
		self.assertEqual(result["status"], "Paid")
		self.assertTrue(result["order"]["name"])
		self.assertFalse(self.gateway_requests(state["cart"]))

	def test_a_disabled_address_blocks_free_placement(self):
		state = self.fill_discounted_cart(100)
		frappe.db.set_value("Address", state["billing_address"]["name"], "disabled", 1)
		with self.assertRaises(frappe.ValidationError):
			checkout.start_payment(expected_total=0)
		self.assertFalse(frappe.db.exists("Sales Order Item", {"prevdoc_docname": state["cart"]}))

	def test_a_cash_on_delivery_fee_keeps_a_free_cart_on_cash_on_delivery(self):
		state = self.fill_discounted_cart(100)
		cod_total = state["summary"]["cash_on_delivery"]["total"]
		self.assertEqual(cod_total, COD_FEE)

		session = checkout.start_payment(COD_PAYMENT_MODE, cod_total)
		order = checkout.complete(session["reference_id"])["order"]

		sales_order = frappe.get_doc("Sales Order", order["name"])
		self.assertEqual(
			(sales_order.docstatus, sales_order.grand_total, sales_order.custom_ecommerce_payment_mode),
			(0, COD_FEE, COD_PAYMENT_MODE),
		)

	def test_a_cart_that_still_costs_something_goes_to_the_gateway(self):
		self.enable_gateway()
		state = self.fill_discounted_cart(50)
		self.assertGreater(state["summary"]["total"], 0)

		with patch.object(frappe.db, "commit"):
			session = checkout.start_payment(GATEWAY, state["summary"]["total"])

		self.assertEqual(len(self.gateway_requests(session["reference_id"])), 1)
		self.assertFalse(frappe.db.get_value("Quotation", session["reference_id"], "docstatus"))

	def test_an_empty_payment_method_is_refused_for_a_cart_that_costs_something(self):
		state = self.fill_discounted_cart(50)

		with self.assertRaisesRegex(frappe.ValidationError, "valid payment mode"):
			checkout.start_payment("", state["summary"]["total"])

	def test_a_pending_charge_blocks_free_placement_without_contacting_its_gateway(self):
		state = self.fill_discounted_cart(100)
		name = test_cart_checkout.TestCartCheckout.create_payment_request(self, state["cart"], "Pending")
		with (
			patch(
				f"{GATEWAY_REQUEST_CLASS}.release_if_unpaid", side_effect=AssertionError("gateway release")
			),
			patch(f"{GATEWAY_REQUEST_CLASS}.sync_status", side_effect=AssertionError("gateway sync")),
			self.assertRaisesRegex(frappe.ValidationError, "already in progress"),
		):
			checkout.start_payment("", 0)
		self.assertEqual(frappe.db.get_value("Gateway Payment Request", name, "status"), "Pending")
		self.assertFalse(frappe.db.exists("Sales Order Item", {"prevdoc_docname": state["cart"]}))

	def test_a_removed_discount_cannot_place_a_free_order_or_charge_the_old_method(self):
		state = self.fill_discounted_cart(100)
		cart_sdk.remove_discount_code(self.code)
		with self.assertRaises(CheckoutPriceChangedError):
			checkout.start_payment(GATEWAY, 0, state["version"])
		with self.assertRaises(CheckoutPriceChangedError):
			checkout.start_payment(GATEWAY, 0)
		self.assertFalse(self.gateway_requests(state["cart"]))
		self.assertFalse(frappe.db.exists("Sales Order Item", {"prevdoc_docname": state["cart"]}))

	def test_free_goods_with_freight_still_require_payment(self):
		self.set_settings(shipping_rule=self.rule.name)
		state = self.fill_discounted_cart(100)
		self.assertGreater(state["summary"]["total"], 0)
		with self.assertRaises(CheckoutPriceChangedError):
			checkout.start_payment("", 0)
		with self.assertRaisesRegex(frappe.ValidationError, "valid payment mode"):
			checkout.start_payment("", state["summary"]["total"])
		self.assertFalse(frappe.db.exists("Sales Order Item", {"prevdoc_docname": state["cart"]}))

	def test_new_shipping_charges_restore_payment_choices_for_a_saved_free_cart(self):
		self.fill_discounted_cart(100)
		self.set_settings(shipping_rule=self.rule.name)
		self.assertGreater(checkout.get()["summary"]["total"], 0)
		self.assertIn(COD_PAYMENT_MODE, [method["id"] for method in checkout.list_payment_methods()])

	def test_a_tax_left_on_free_goods_cannot_be_skipped(self):
		self.fill_discounted_cart(100)
		quotation = get_cart_quotation()
		quotation.append(
			"taxes",
			{
				"charge_type": "Actual",
				"account_head": self.rule_account,
				"description": "Fixed levy",
				"tax_amount": 7,
			},
		)
		save_cart_quotation(quotation)
		self.assertGreater(quotation.grand_total, 0)
		with self.assertRaises(CheckoutPriceChangedError):
			checkout.start_payment(GATEWAY, 0)
		self.assertFalse(self.gateway_requests(quotation.name))
		self.assertFalse(frappe.db.exists("Sales Order Item", {"prevdoc_docname": quotation.name}))

	def test_free_order_is_not_in_the_unpaid_tab(self):
		state = self.fill_discounted_cart(100)
		session = checkout.start_payment("", 0)
		order = checkout.complete(session["reference_id"])["order"]["name"]
		with self.assertRaises(frappe.ValidationError):
			checkout.start_payment("", 0, state["version"])
		self.assertEqual(frappe.db.count("Sales Order Item", {"prevdoc_docname": state["cart"]}), 1)
		frappe.set_user("Administrator")
		self.assertFalse(get_orders(status="unpaid", search=order)["orders"])
		self.assertEqual(get_orders(search=order)["orders"][0]["payment_state"]["key"], "paid")
