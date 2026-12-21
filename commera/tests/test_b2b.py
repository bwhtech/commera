# Copyright (c) 2026, company@bwhstudios.com and Contributors

import frappe
from frappe.tests import IntegrationTestCase

from commera.api.admin import b2b as admin_b2b
from commera.api.admin import customers as admin_customers
from commera.api.admin import orders as admin_orders
from commera.api.admin import settings as admin_settings
from commera.api.storefront import checkout as checkout_api
from commera.api.storefront import wholesale as b2b_api
from commera.b2b.settings import get_b2b_context
from commera.core import COD_PAYMENT_MODE, get_cart_quotation, get_party
from commera.localization.market_prices import MarketPrices
from commera.merchant_feed import MerchantFeed
from commera.sdk import cart as cart_sdk
from commera.sdk import catalog as catalog_sdk
from commera.sdk import checkout as checkout_sdk
from commera.tests import test_cart_checkout, test_market_taxes
from commera.tests.test_admin_orders import ensure_fiscal_year
from commera.tests.test_market_prices import make_price_list
from commera.tests.test_order_access import make_staff_user

BILLING_ADDRESS = {
	"first_name": "Acme",
	"last_name": "Buyer",
	"address_line1": "100 Industrial Ave",
	"city": "Riyadh",
	"country": test_cart_checkout.COUNTRY,
	"phone": "+966500000099",
}


class TestB2BMode(IntegrationTestCase):
	create_shopper = test_cart_checkout.TestCartCheckout.create_shopper
	create_item = test_cart_checkout.TestCartCheckout.create_item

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
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(frappe.clear_document_cache, "Commera Settings", "Commera Settings")
		self.addCleanup(frappe.db.rollback)
		self.wholesale_list = self.make_price_list(self.currency)
		self.item = self.create_item(sale_rate=90.0, stock_qty=50.0)
		self.set_price(self.item, self.wholesale_list, 60.0)
		self.route = self.publish_variant(self.item)
		self.set_settings(
			b2b_enabled=1,
			b2b_default_price_list=self.wholesale_list,
			b2b_require_po_number=0,
			cod_enabled=1,
			cod_charge=0,
		)

	def publish_variant(self, item_code: str) -> str:
		slug = f"zz-b2b-{frappe.generate_hash(length=8)}"
		variant = frappe.get_doc(
			{
				"doctype": "Style Attribute Variant",
				"name": slug.upper(),
				"item_style": item_code,
				"attribute_value": "Red",
				"display_name": "ZZ B2B Product",
				"route": slug,
				"is_published": 1,
			}
		)
		variant.db_insert()
		frappe.get_doc(
			{
				"doctype": "Color Size Item",
				"name": frappe.generate_hash(length=10),
				"parent": variant.name,
				"parenttype": "Style Attribute Variant",
				"parentfield": "sizes",
				"size": "Standard",
				"item_code": item_code,
			}
		).db_insert()
		return slug

	def make_price_list(self, currency: str) -> str:
		name = f"ZZ B2B Wholesale {frappe.generate_hash(length=6)}"
		frappe.get_doc(
			{
				"doctype": "Price List",
				"price_list_name": name,
				"currency": currency,
				"selling": 1,
				"enabled": 1,
			}
		).insert(ignore_permissions=True)
		return name

	def set_price(self, item_code: str, price_list: str, rate: float):
		frappe.get_doc(
			{
				"doctype": "Item Price",
				"item_code": item_code,
				"price_list": price_list,
				"price_list_rate": rate,
			}
		).insert(ignore_permissions=True)

	def set_settings(self, **values):
		frappe.db.set_single_value("Commera Settings", values)
		frappe.clear_document_cache("Commera Settings", "Commera Settings")

	def apply(self):
		buyer = self.create_shopper()
		frappe.set_user(buyer)
		self.assertEqual(b2b_api.apply_for_b2b("Loom Studio", "Trade")["status"], "Pending")
		return buyer, get_party().name

	def approve(self, **kwargs):
		buyer, customer = self.apply()
		frappe.set_user("Administrator")
		admin_b2b.save_customer_b2b(customer, "Approved", **kwargs)
		frappe.set_user(buyer)
		return customer

	def test_only_merchant_can_grant_access_and_application_preserves_identity(self):
		frappe.set_user("Guest")
		with self.assertRaises(frappe.PermissionError):
			b2b_api.apply_for_b2b("Other")
		frappe.set_user("Administrator")
		buyer, customer = self.apply()
		self.assertEqual(get_party().customer_type, "Individual")
		self.assertNotEqual(get_party().customer_name, "Loom Studio")
		self.assertEqual(b2b_api.apply_for_b2b("Different")["company_name"], "Loom Studio")
		self.assertEqual(catalog_sdk.get_product(self.route)["price"], 90)
		with self.assertRaises(frappe.PermissionError):
			admin_b2b.save_customer_b2b(customer, "Approved")
		frappe.set_user("Administrator")
		frappe.set_user(make_staff_user("Commera Admin"))
		pending = admin_customers.get_customers(search=customer, tab="b2b_pending")
		self.assertEqual(pending["customers"][0]["id"], customer)
		self.assertEqual(pending["customers"][0]["company_name"], "Loom Studio")
		self.assertEqual(admin_customers.get_customer(customer)["b2b_status"], "Pending")
		application = admin_b2b.get_customer_b2b(customer)
		self.assertEqual(application["notes"], "Trade")
		self.assertIn(self.wholesale_list, application["price_list_options"])
		admin_b2b.save_customer_b2b(customer, "Approved")
		self.assertEqual(admin_customers.get_customer(customer)["b2b_status"], "Approved")
		self.assertEqual(admin_customers.get_customers(search=customer, tab="b2b")["total"], 1)
		frappe.set_user(buyer)
		self.assertTrue(get_b2b_context()["is_approved_buyer"])
		self.assertEqual(b2b_api.apply_for_b2b("Other")["status"], "Approved")
		self.assertEqual(catalog_sdk.get_product(self.route)["price"], 60)
		self.assertIsNone(catalog_sdk.get_product(self.route)["variants"][0]["compare_at_price"])
		self.assertEqual(MerchantFeed().prices.sale_price_list, self.sale_price_list)
		frappe.set_user("Guest")
		self.assertEqual(catalog_sdk.get_product(self.route)["price"], 90)

	def test_price_override_missing_skus_and_revocation(self):
		special = self.make_price_list(self.currency)
		self.set_price(self.item, special, 52)
		unlisted = self.create_item(sale_rate=90)
		customer = self.approve(price_list=special)
		self.assertEqual(catalog_sdk.get_product(self.route)["price"], 52)
		with self.assertRaises(frappe.ValidationError):
			cart_sdk.add_lines([{"item_code": unlisted, "qty": 1}])
		cart_sdk.add_lines([{"item_code": self.item, "qty": 2}])
		checkout_api.set_addresses(frappe.as_json(BILLING_ADDRESS))
		self.assertEqual(get_cart_quotation().items[0].rate, 52)
		buyer = frappe.session.user
		frappe.set_user("Administrator")
		admin_b2b.save_customer_b2b(customer, "Rejected")
		frappe.set_user(buyer)
		self.assertFalse(MarketPrices.current().wholesale)
		with self.assertRaises(frappe.ValidationError):
			checkout_sdk.start_payment(COD_PAYMENT_MODE)

	def test_checkout_requires_po_and_preserves_it_on_order(self):
		self.set_settings(b2b_require_po_number=1)
		self.approve()
		cart_sdk.add_lines([{"item_code": self.item, "qty": 2}])
		checkout_api.set_addresses(frappe.as_json(BILLING_ADDRESS))
		self.assertEqual(get_cart_quotation().items[0].rate, 60)
		with self.assertRaisesRegex(frappe.ValidationError, "purchase order"):
			checkout_sdk.start_payment(COD_PAYMENT_MODE)
		before = checkout_sdk.get()["version"]
		b2b_api.set_checkout_po_number(" PO-104 ")
		state = checkout_sdk.get()
		self.assertNotEqual(state["version"], before)
		self.assertEqual(state["po_no"], "PO-104")
		session = checkout_sdk.start_payment(COD_PAYMENT_MODE, expected_version=state["version"])
		order = checkout_sdk.complete(session["reference_id"])["order"]["name"]
		doc = frappe.get_doc("Sales Order", order)
		self.assertEqual(doc.po_no, "PO-104")
		self.assertEqual(doc.items[0].rate, 60)
		self.assertEqual(doc.custom_ecommerce_payment_mode, COD_PAYMENT_MODE)
		frappe.set_user("Administrator")
		self.assertEqual(admin_orders.get_order(order)["po_no"], "PO-104")

	def test_another_currency_keeps_retail_prices_and_no_po(self):
		self.set_settings(b2b_require_po_number=1)
		foreign_list = self.make_price_list("USD" if self.currency != "USD" else "EUR")
		self.approve(price_list=foreign_list)
		context = get_b2b_context()
		self.assertTrue(context["is_approved_buyer"])
		self.assertFalse(context["wholesale_available"])
		self.assertFalse(context["require_po_number"])
		self.assertEqual(catalog_sdk.get_product(self.route)["price"], 90)
		cart_sdk.add_lines([{"item_code": self.item, "qty": 1}])
		checkout_api.set_addresses(frappe.as_json(BILLING_ADDRESS))
		with self.assertRaises(frappe.PermissionError):
			b2b_api.set_checkout_po_number("PO-103")
		self.assertTrue(checkout_sdk.start_payment(COD_PAYMENT_MODE)["reference_id"])

	def test_approval_requires_an_active_selling_list(self):
		_buyer, customer = self.apply()
		frappe.set_user("Administrator")
		frappe.db.set_value("Price List", self.wholesale_list, "enabled", 0)
		with self.assertRaises(frappe.ValidationError):
			admin_b2b.save_customer_b2b(customer, "Approved")
		self.assertEqual(frappe.db.get_value("Customer", customer, "commera_b2b_status"), "Pending")

	def test_a_removed_portal_user_cannot_rejoin_through_their_contact_email(self):
		customer = self.approve()
		buyer = frappe.session.user
		frappe.set_user("Administrator")
		doc = frappe.get_doc("Customer", customer)
		doc.set("portal_users", [])
		doc.save()
		frappe.set_user(buyer)
		self.assertFalse(MarketPrices.current().wholesale)
		self.assertIsNone(get_party(create=False))
		retail = get_party()
		self.assertNotEqual(retail.name, customer)
		self.assertEqual(get_party().name, retail.name)
		self.assertFalse(frappe.db.exists("Portal User", {"parent": customer, "user": buyer}))
		self.assertEqual(catalog_sdk.get_product(self.route)["price"], 90)

	def test_two_buyers_share_prices_but_keep_their_own_carts(self):
		colleague = self.create_shopper()
		customer = self.approve()
		buyer = frappe.session.user
		frappe.set_user("Administrator")
		doc = frappe.get_doc("Customer", customer)
		doc.append("portal_users", {"user": colleague})
		doc.save()
		frappe.set_user(buyer)
		first = cart_sdk.add_lines([{"item_code": self.item, "qty": 2}])
		checkout_api.set_addresses(frappe.as_json(BILLING_ADDRESS))
		first_checkout = cart_sdk.get_open_cart_quotation()
		frappe.set_user(colleague)
		self.assertEqual(catalog_sdk.get_product(self.route)["price"], 60)
		self.assertIsNone(cart_sdk.get_priced_cart())
		self.assertIsNone(cart_sdk.get_open_cart_quotation())
		second = cart_sdk.add_lines([{"item_code": self.item, "qty": 1}])
		self.assertNotEqual(first["name"], second["name"])
		self.assertEqual(second["lines"][0]["qty"], 1)
		checkout_api.set_addresses(frappe.as_json(BILLING_ADDRESS))
		self.assertNotEqual(first_checkout.name, cart_sdk.get_open_cart_quotation().name)
		frappe.set_user(buyer)
		self.assertEqual(cart_sdk.get_priced_cart()["lines"][0]["qty"], 2)
		self.assertEqual(cart_sdk.get_open_cart_quotation().name, first_checkout.name)

	def test_product_wholesale_price_reaches_an_approved_buyer(self):
		saved = admin_b2b.save_product_price(self.item, 48)
		self.assertEqual((saved["price_list"], saved["rates"]), (self.wholesale_list, {self.item: 48}))
		self.assertEqual(admin_b2b.get_product_prices(self.item)["rates"], {self.item: 48})
		self.approve()
		self.assertEqual(catalog_sdk.get_product(self.route)["price"], 48)
		frappe.set_user("Guest")
		self.assertEqual(catalog_sdk.get_product(self.route)["price"], 90)

	def test_first_wholesale_price_adds_a_row_and_a_foreign_variant_is_refused(self):
		unpriced = self.create_item(sale_rate=90)
		self.publish_variant(unpriced)
		self.assertEqual(admin_b2b.get_product_prices(unpriced)["rates"], {})
		self.assertEqual(admin_b2b.save_product_price(unpriced, 55)["rates"], {unpriced: 55})
		variant = frappe.db.get_value("Style Attribute Variant", {"item_style": unpriced})
		with self.assertRaises(frappe.ValidationError):
			admin_b2b.save_product_price(self.item, 10, style_attribute_variant=variant)
		self.assertEqual(admin_b2b.get_product_prices(unpriced)["rates"], {unpriced: 55})

	def test_product_wholesale_price_never_edits_a_list_shoppers_use(self):
		self.set_settings(b2b_default_price_list=self.sale_price_list)
		prices = admin_b2b.get_product_prices(self.item)
		self.assertEqual((prices["price_list"], prices["retail_price_list"]), (None, self.sale_price_list))
		with self.assertRaises(frappe.ValidationError):
			admin_b2b.save_product_price(self.item, 10)
		self.assertEqual(catalog_sdk.get_product(self.route)["price"], 90)

	def test_product_wholesale_price_needs_wholesale_on_a_rate_and_staff(self):
		with self.assertRaises(frappe.ValidationError):
			admin_b2b.save_product_price(self.item, 0)
		frappe.set_user(self.create_shopper())
		with self.assertRaises(frappe.PermissionError):
			admin_b2b.save_product_price(self.item, 10)
		frappe.set_user("Administrator")
		self.set_settings(b2b_enabled=0)
		with self.assertRaises(frappe.PermissionError):
			admin_b2b.get_product_prices(self.item)

	def test_a_pricing_rule_on_the_wholesale_list_gives_quantity_breaks_to_buyers_only(self):
		company = frappe.db.get_single_value("Commera Settings", "company") or self.company
		frappe.get_doc(
			{
				"doctype": "Pricing Rule",
				"title": f"ZZ Wholesale 10+ {frappe.generate_hash(length=6)}",
				"apply_on": "Item Code",
				"items": [{"item_code": self.item}],
				"selling": 1,
				"for_price_list": self.wholesale_list,
				"min_qty": 10,
				"rate_or_discount": "Discount Percentage",
				"discount_percentage": 10,
				"company": company,
				"currency": self.currency,
			}
		).insert()
		self.approve()
		cart_sdk.add_lines([{"item_code": self.item, "qty": 9}])
		self.assertEqual(cart_sdk.get_priced_cart()["lines"][0]["price"], 60)
		cart_sdk.add_lines([{"item_code": self.item, "qty": 1}])
		checkout_api.set_addresses(frappe.as_json(BILLING_ADDRESS))
		self.assertEqual(get_cart_quotation().items[0].rate, 54)

		frappe.set_user(self.create_shopper())
		cart_sdk.add_lines([{"item_code": self.item, "qty": 10}])
		checkout_api.set_addresses(frappe.as_json(BILLING_ADDRESS))
		self.assertEqual(get_cart_quotation().items[0].rate, 90)

	def test_disabled_keeps_retail_checkout(self):
		admin_settings.save_tab_settings(tab="b2b", b2b_enabled=0)
		buyer = self.create_shopper()
		frappe.set_user(buyer)
		with self.assertRaises(frappe.PermissionError):
			b2b_api.apply_for_b2b("Example")
		self.assertFalse(get_b2b_context()["enabled"])
		self.assertEqual(catalog_sdk.get_product(self.route)["price"], 90)
		with self.assertRaises(frappe.PermissionError):
			b2b_api.set_checkout_po_number("PO")


class TestWholesaleMarketTax(test_market_taxes.MarketTaxTestCase):
	def test_wholesale_changes_the_taxable_amount_but_keeps_the_market_template(self):
		template = self.make_template(10)
		self.set_market_template(template)
		wholesale = make_price_list("Gulf Wholesale", self.currency)
		self.make_item_price(self.item_code, wholesale, 200)
		self.set_single("Commera Settings", "b2b_default_price_list", wholesale)
		self.set_single("Commera Settings", "b2b_enabled", 1)
		self.sign_in_shopper()
		buyer = frappe.session.user
		b2b_api.apply_for_b2b("Loom Studio")
		customer = get_party().name
		address = {**BILLING_ADDRESS, "country": "United Arab Emirates", "city": "Dubai"}
		with self.in_market():
			self.add(self.item_code)
			checkout_api.set_addresses(frappe.as_json(address))
			retail = cart_sdk.get_open_cart_quotation()
			self.assertEqual((retail.taxes_and_charges, retail.grand_total), (template, 330))

		frappe.set_user("Administrator")
		admin_b2b.save_customer_b2b(customer, "Approved")
		frappe.set_user(buyer)
		with self.in_market():
			checkout_api.set_addresses(frappe.as_json(address))
			b2b_api.set_checkout_po_number("PO-106")
			trade = cart_sdk.get_open_cart_quotation()
			self.assertEqual((trade.taxes_and_charges, trade.grand_total), (template, 220))
			self.assertEqual((trade.net_total, trade.total_taxes_and_charges), (200, 20))
			self.assertEqual(trade.commera_b2b_po_no, "PO-106")
