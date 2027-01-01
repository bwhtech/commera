# Copyright (c) 2026, company@bwhstudios.com and Contributors

from html import unescape
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import flt

from commera.api.admin import b2b as admin_b2b
from commera.api.storefront import wholesale as b2b_api
from commera.b2b import quotes
from commera.checkout.approval import REVIEWED_CHECKOUT_FIELD, REVIEWED_TOTAL_FIELD, get_cod_total_key
from commera.checkout.cod import COD_PAYMENT_MODE
from commera.checkout.payments import resolve_checkout_payment
from commera.checkout.refusals import CheckoutPriceChangedError
from commera.checkout.totals import get_payable_total
from commera.emails import notifications
from commera.localization.formatter import email_money
from commera.sdk import cart as cart_sdk
from commera.tests import test_b2b_quotes, test_cart_checkout
from commera.tests.test_admin_orders import ensure_fiscal_year


class TestB2BQuoteCOD(IntegrationTestCase):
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
		test_b2b_quotes.TestB2BQuotes.setUp(self)
		charge_account = frappe.db.get_value(
			"Account", {"company": self.company, "root_type": "Income", "is_group": 0}
		)
		self.set_settings(cod_charge_applicable_below=100000, charge_account_head=charge_account)
		self.buyer, self.customer = self.make_approved_buyer()
		self.address = self.make_address(self.customer, "Bill", "1 Trade St", billing=True, shipping=True)
		cart_sdk.add_lines([{"item_code": self.item, "qty": 2}])
		created = b2b_api.request_quote(billing_address=self.address, shipping_address=self.address)
		frappe.set_user("Administrator")
		sent = admin_b2b.send_quote(
			created["name"], items=[{"name": created["items"][0]["name"], "qty": 2, "rate": 50}]
		)
		self.quote = sent["name"]
		self.total = flt(sent["grand_total"])
		self.addCleanup(frappe.cache.delete_value, get_cod_total_key(self.quote))
		frappe.set_user(self.buyer)

	def review(self, total=None):
		b2b_api.start_quote_payment(
			self.quote, COD_PAYMENT_MODE, expected_total=self.total if total is None else total
		)

	def confirm(self):
		return resolve_checkout_payment(self.quote, COD_PAYMENT_MODE)

	def count_orders(self) -> int:
		return frappe.db.count("Sales Order", {"commera_b2b_quote": self.quote})

	def assert_refused(self):
		with (
			patch("frappe.model.document.Document.insert", side_effect=AssertionError("reached insert")),
			self.assertRaisesRegex(CheckoutPriceChangedError, "Please review"),
		):
			self.confirm()
		self.assertEqual(self.count_orders(), 0)

	def test_a_revoked_buyer_cannot_confirm_a_previous_review(self):
		self.review()
		frappe.set_user("Administrator")
		frappe.db.set_value("Customer", self.customer, "commera_b2b_status", "Rejected")
		frappe.set_user(self.buyer)
		with self.assertRaises(frappe.PermissionError):
			self.confirm()
		self.assertEqual(self.count_orders(), 0)

	def test_a_mapped_order_with_another_total_is_refused_before_insert(self):
		self.review()
		original = quotes.map_quote_to_sales_order

		def map_at_higher_rate(*args):
			sales_order = original(*args)
			sales_order.items[0].rate = 55
			return sales_order

		with patch.object(quotes, "map_quote_to_sales_order", map_at_higher_rate):
			self.assert_refused()

	def test_a_difference_of_one_minor_unit_is_refused(self):
		self.review()
		frappe.db.set_value("Quotation", self.quote, REVIEWED_TOTAL_FIELD, self.total + 0.01)
		self.assert_refused()

	def test_a_total_changed_while_saving_is_refused(self):
		self.review()

		def add_fee(sales_order):
			sales_order.items[0].rate = 55
			sales_order.calculate_taxes_and_totals()

		with (
			patch(
				"erpnext.selling.doctype.sales_order.sales_order.SalesOrder.before_save",
				add_fee,
				create=True,
			),
			self.assertRaisesRegex(CheckoutPriceChangedError, "Please review"),
		):
			self.confirm()

	def test_a_changed_cod_fee_needs_a_new_review(self):
		self.review()
		self.set_settings(cod_charge=10)
		self.assert_refused()
		self.review(self.total + 10)
		order = frappe.get_doc("Sales Order", self.confirm()["order_name"])
		self.assertEqual(quotes.get_charge_amount(order), self.total + 10)

	def test_a_lost_or_expired_confirmation_needs_a_new_review(self):
		self.review()
		frappe.cache.delete_value(get_cod_total_key(self.quote))
		self.assert_refused()
		self.review()
		self.assertEqual(self.confirm()["status"], "Paid")

	def test_a_cached_total_alone_does_not_confirm(self):
		self.assert_refused()
		frappe.cache.set_value(get_cod_total_key(self.quote), self.total)
		self.assert_refused()

	def test_changed_quote_terms_need_a_new_review(self):
		other = self.make_address(self.customer, "Other", "2 Trade St", shipping=True)
		for field, value in (
			("shipping_address_name", other),
			("conversion_rate", 7.5),
			("commera_b2b_po_no", "PO-CHANGED"),
			("grand_total", self.total + 1),
		):
			with self.subTest(field=field):
				self.review()
				before = frappe.db.get_value("Quotation", self.quote, field)
				frappe.db.set_value("Quotation", self.quote, field, value)
				self.assert_refused()
				frappe.db.set_value("Quotation", self.quote, field, before)

	def test_an_edited_address_needs_a_new_review(self):
		self.review()
		frappe.db.set_value("Address", self.address, "city", "Jeddah")
		self.assert_refused()

	def test_a_revised_quote_does_not_inherit_the_confirmation(self):
		self.review()
		frappe.set_user("Administrator")
		revised = admin_b2b.revise_quote(self.quote)
		admin_b2b.send_quote(revised["name"])
		frappe.set_user(self.buyer)
		with self.assertRaises(frappe.ValidationError):
			self.confirm()
		self.assertFalse(frappe.db.get_value("Quotation", revised["name"], REVIEWED_CHECKOUT_FIELD))
		self.quote = revised["name"]
		self.assert_refused()

	def test_an_unchanged_retry_returns_the_first_order(self):
		self.review()
		first = self.confirm()
		frappe.cache.delete_value(get_cod_total_key(self.quote))
		self.set_settings(cod_charge=10)
		self.assertEqual(self.confirm()["order_name"], first["order_name"])
		self.assertEqual(self.count_orders(), 1)

	def get_cod_fees(self) -> dict:
		quotation = frappe.get_doc("Quotation", self.quote)
		buyer = quotes.format_quote_detail(quotation, for_buyer=True)
		owner = quotes.format_quote_detail(quotation)
		with patch.object(notifications, "send_customer_email") as send:
			notifications.send_quote_ready_email(quotation)
		context = send.call_args.args[2]
		return {
			"buyer": buyer["summary"]["cod_fee"],
			"owner": owner["summary"]["cod_fee"],
			"email": context["quote"]["cod_fee"],
			"html": notifications.render_customer_email("quote_ready", context)["html"],
			"totals": {owner["grand_total"], buyer["grand_total"], context["quote"]["total"]},
		}

	def assert_no_cod_fee(self):
		fees = self.get_cod_fees()
		self.assertEqual((fees["buyer"], fees["owner"], fees["email"]), (None, None, None))
		self.assertNotIn("cash on delivery", fees["html"].lower())

	def test_a_fee_for_cash_on_delivery_is_stated_apart_from_the_quote_total(self):
		self.set_settings(cod_charge=49.5)
		fees = self.get_cod_fees()
		fee = {"amount": 49.5, "total": get_payable_total(frappe.get_doc("Quotation", self.quote), "COD")}
		self.assertEqual((fees["buyer"], fees["owner"], fees["email"]), (fee, fee, fee))
		self.assertEqual(fees["totals"], {self.total})
		self.assertIn(
			f"a fee of {email_money(49.5, self.currency)} is added and you pay "
			f"{email_money(fee['total'], self.currency)}",
			unescape(fees["html"]),
		)

	def test_no_fee_is_stated_when_cash_on_delivery_costs_nothing_or_is_not_offered(self):
		for settings in (
			{"cod_charge": 0},
			{"cod_charge": 10, "cod_charge_applicable_below": self.total - 1},
			{"cod_charge": 10, "cod_charge_applicable_below": 100000, "cod_enabled": 0},
		):
			with self.subTest(settings):
				self.set_settings(**settings)
				self.assert_no_cod_fee()

	def test_an_expired_or_free_quote_states_no_fee(self):
		self.set_settings(cod_charge=10)
		frappe.db.set_value("Quotation", self.quote, "valid_till", "2020-01-01")
		self.assert_no_cod_fee()
		frappe.db.set_value("Quotation", self.quote, "valid_till", "2099-01-01")
		free = frappe.get_doc("Quotation", self.quote)
		free.grand_total = free.rounded_total = 0
		self.assertIsNone(quotes.get_quote_cod_fee(free))

	def test_an_accepted_quote_states_the_fee_its_order_has(self):
		self.set_settings(cod_charge=10)
		self.review(self.total + 10)
		order = frappe.get_doc("Sales Order", self.confirm()["order_name"])
		self.set_settings(cod_charge=25)
		fee = {"amount": 10, "total": quotes.get_charge_amount(order)}
		quotation = frappe.get_doc("Quotation", self.quote)
		for for_buyer in (True, False):
			detail = quotes.format_quote_detail(quotation, for_buyer=for_buyer)
			self.assertEqual(detail["summary"]["cod_fee"], fee)
			self.assertEqual(detail["grand_total"], self.total)
		self.assertEqual(fee["total"], self.total + 10)

	def test_an_order_paid_online_states_no_fee(self):
		self.set_settings(cod_charge=10)
		quotation = frappe.get_doc("Quotation", self.quote)
		frappe.set_user("Administrator")
		with patch.object(quotes, "invoice_settled_order", return_value=True):
			quotes.place_quote_paid_order(quotation, "")
		quotation.reload()
		self.assertIsNone(quotes.format_quote_detail(quotation)["summary"]["cod_fee"])
