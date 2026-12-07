import frappe

from commera.api.admin.orders import describe_payment, read_paid_orders
from commera.api.payments import COD_PAYMENT_MODE
from commera.discounts.codes import add_code
from commera.sdk import cart as cart_sdk
from commera.sdk import checkout
from commera.tests.test_checkout_charges import COD_FEE, ShippingRuleTestCase
from commera.tests.test_market_payment_methods import make_gateway
from commera.tests.test_sdk_checkout import BILLING_ADDRESS

GATEWAY = "ZZ Free Checkout Gateway"


class TestFreeCheckout(ShippingRuleTestCase):
	def setUp(self):
		super().setUp()
		self.set_settings(shipping_rule=None)
		make_gateway(GATEWAY, "Stripe Gateway Settings")
		self.set_stripe_success_url("https://example.com/paid")

	def set_stripe_success_url(self, success_url: str):
		self.addCleanup(frappe.clear_document_cache, "Stripe Gateway Settings", "Stripe Gateway Settings")
		frappe.db.set_single_value("Stripe Gateway Settings", "success_url", success_url)
		frappe.clear_document_cache("Stripe Gateway Settings", "Stripe Gateway Settings")

	def fill_discounted_cart(self, percentage: float):
		self.fill_cart()
		cart_sdk.add_discount_code(self.make_order_code(percentage))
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
		state = self.fill_discounted_cart(100)
		self.assertEqual(state["summary"]["total"], 0)

		session = checkout.start_payment(GATEWAY, 0)
		result = checkout.complete(session["reference_id"])

		self.assertIn("/account/orders/confirmation", session["redirect_url"])
		self.assertEqual(result["status"], "Paid")
		sales_order = frappe.get_doc("Sales Order", result["order"]["name"])
		self.assertEqual((sales_order.docstatus, sales_order.grand_total), (1, 0))
		self.assertEqual(sales_order.custom_ecommerce_payment_mode, "")
		invoices = frappe.get_all(
			"Sales Invoice Item", {"sales_order": sales_order.name, "docstatus": 1}, pluck="parent"
		)
		self.assertEqual(len(set(invoices)), 1)
		self.assertEqual(frappe.db.get_value("Sales Invoice", invoices[0], "status"), "Paid")
		self.assertEqual(read_paid_orders([sales_order.name]), {sales_order.name})
		self.assertEqual(describe_payment(sales_order)["key"], "paid")
		self.assertEqual(self.gateway_requests(session["reference_id"]), [])
		self.assertEqual(
			frappe.db.count("Commera Event", {"event": "order_paid", "reference_name": sales_order.name}), 1
		)

	def test_completing_a_free_order_twice_places_it_once(self):
		self.fill_discounted_cart(100)
		session = checkout.start_payment(GATEWAY, 0)

		first = checkout.complete(session["reference_id"])
		second = checkout.complete(session["reference_id"])

		self.assertEqual(first["order"]["name"], second["order"]["name"])
		self.assertEqual(
			frappe.db.count(
				"Commera Event", {"event": "order_paid", "reference_name": first["order"]["name"]}
			),
			1,
		)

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
		state = self.fill_discounted_cart(50)
		self.assertGreater(state["summary"]["total"], 0)

		session = checkout.start_payment(GATEWAY, state["summary"]["total"])

		self.assertEqual(len(self.gateway_requests(session["reference_id"])), 1)
		self.assertFalse(frappe.db.get_value("Quotation", session["reference_id"], "docstatus"))

	def test_an_empty_payment_method_is_refused_for_a_cart_that_costs_something(self):
		state = self.fill_discounted_cart(50)

		with self.assertRaisesRegex(frappe.ValidationError, "valid payment mode"):
			checkout.start_payment("", state["summary"]["total"])
