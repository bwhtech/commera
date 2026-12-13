# Copyright (c) 2026, company@bwhstudios.com and Contributors

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, getdate

from commera.api import b2b as b2b_api
from commera.api.admin import b2b as admin_b2b
from commera.api.admin import customers as admin_customers
from commera.api.admin import orders as admin_orders
from commera.api.admin import settings as admin_settings
from commera.api.payments import INVOICE_PAYMENT_MODE
from commera.api.storefront import checkout as checkout_api
from commera.b2b.settings import get_b2b_context
from commera.core import _get_cart_quotation
from commera.guest import is_guest_checkout_enabled
from commera.sdk import cart as cart_sdk
from commera.sdk import catalog as catalog_sdk
from commera.sdk import checkout as checkout_sdk
from commera.tests import test_cart_checkout
from commera.tests.test_admin_orders import ensure_fiscal_year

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
		frappe.cache.delete_keys("rl:*127.0.0.1*")
		frappe.local.request_ip = "127.0.0.1"
		self.wholesale_list = self.make_price_list(self.currency)
		self.net_30 = self.make_payment_terms_template()
		self.item = self.create_item(sale_rate=90.0, stock_qty=50.0)
		self.set_price(self.item, self.wholesale_list, 60.0)
		self.route = self.publish_variant(self.item)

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

	def make_payment_terms_template(self) -> str:
		term_name = f"ZZ Net 30 Term {frappe.generate_hash(length=5)}"
		frappe.get_doc(
			{
				"doctype": "Payment Term",
				"payment_term_name": term_name,
				"invoice_portion": 100,
				"due_date_based_on": "Day(s) after invoice date",
				"credit_days": 30,
			}
		).insert(ignore_permissions=True)
		template_name = f"ZZ Net 30 {frappe.generate_hash(length=5)}"
		frappe.get_doc(
			{
				"doctype": "Payment Terms Template",
				"template_name": template_name,
				"terms": [
					{
						"payment_term": term_name,
						"invoice_portion": 100,
						"due_date_based_on": "Day(s) after invoice date",
						"credit_days": 30,
					}
				],
			}
		).insert(ignore_permissions=True)
		return template_name

	def set_settings(self, **values):
		frappe.db.set_single_value("Commera Settings", values)
		frappe.clear_document_cache("Commera Settings", "Commera Settings")

	def enable_b2b(self, **overrides):
		values = {
			"b2b_enabled": 1,
			"b2b_store_mode": "Hybrid (D2C + B2B)",
			"b2b_hide_prices_from_guests": 0,
			"b2b_require_account_approval": 1,
			"b2b_allow_quote_requests": 1,
			"b2b_allow_invoice_checkout": 1,
			"b2b_require_po_number": 0,
			"b2b_min_order_amount": 0,
			"b2b_default_price_list": self.wholesale_list,
			"b2b_default_payment_terms": self.net_30,
			**overrides,
		}
		self.set_settings(**values)

	def make_approved_b2b_buyer(self, *, allow_net_terms: int = 1, price_list: str | None = None):
		email = self.create_shopper()
		customer = frappe.get_doc(
			{
				"doctype": "Customer",
				"customer_name": f"ZZ Acme Wholesale {frappe.generate_hash(length=6)}",
				"customer_type": "Company",
				"email_id": email,
				"custom_b2b_status": "Approved",
				"custom_b2b_allow_net_terms": allow_net_terms,
				"default_price_list": price_list or "",
			}
		)
		customer.append("portal_users", {"user": email})
		customer.insert(ignore_permissions=True)
		return email, customer.name

	def test_admin_b2b_settings_and_b2b_only_disables_guest_checkout(self):
		self.set_settings(allow_guest_checkout=1, b2b_enabled=0)
		self.assertTrue(is_guest_checkout_enabled())

		admin_settings.save_tab_settings(
			tab="b2b",
			b2b_enabled=1,
			b2b_store_mode="B2B Only",
			b2b_hide_prices_from_guests=1,
			b2b_default_price_list=self.wholesale_list,
			b2b_default_payment_terms=self.net_30,
			b2b_min_order_amount=250,
		)

		self.assertFalse(is_guest_checkout_enabled())
		loaded = admin_settings.get_tab_settings(tab="b2b")
		self.assertEqual(loaded["b2b_store_mode"], "B2B Only")
		self.assertEqual(loaded["b2b_default_price_list"], self.wholesale_list)
		self.assertEqual(loaded["b2b_default_payment_terms"], self.net_30)

	def test_b2b_registration_approval_and_multi_buyer_company(self):
		self.enable_b2b(b2b_require_account_approval=1)
		applicant = self.create_shopper()
		frappe.set_user(applicant)

		company_name = f"ZZ Horizon Distributors {frappe.generate_hash(length=5)}"
		applied = b2b_api.apply_for_b2b(
			company_name=company_name,
			contact_name="Nadia Buyer",
			email=applicant,
			tax_id="VAT-998877",
			notes="Monthly bulk restock",
		)
		self.assertEqual(applied["status"], "Pending")
		ctx_pending = get_b2b_context(applicant)
		self.assertFalse(ctx_pending["is_approved_buyer"])
		self.assertEqual(ctx_pending["b2b_status"], "Pending")

		frappe.set_user("Administrator")
		pending_list = admin_customers.get_customers(tab="b2b_pending", search=company_name)
		self.assertEqual([row["id"] for row in pending_list["customers"]], [applied["customer"]])
		self.assertGreaterEqual(pending_list["tab_counts"]["b2b_pending"], 1)

		approved = admin_b2b.approve_b2b_customer(applied["customer"])
		self.assertEqual(approved["b2b_status"], "Approved")
		updated = admin_b2b.save_customer_b2b(
			applied["customer"],
			default_price_list=self.wholesale_list,
			payment_terms=self.net_30,
			allow_net_terms=1,
		)
		self.assertEqual(updated["default_price_list"], self.wholesale_list)
		self.assertEqual(updated["payment_terms"], self.net_30)

		second_buyer = self.create_shopper()
		admin_b2b.add_company_buyer(applied["customer"], second_buyer, first_name="Omar Procurement")
		ctx_second = get_b2b_context(second_buyer)
		self.assertTrue(ctx_second["is_approved_buyer"])
		self.assertEqual(ctx_second["customer"], applied["customer"])

		rejected = admin_b2b.reject_b2b_customer(applied["customer"])
		self.assertEqual(rejected["b2b_status"], "Rejected")
		self.assertFalse(rejected["allow_net_terms"])

	def test_price_gating_wholesale_price_list_moq_and_volume_tiers(self):
		self.enable_b2b(b2b_hide_prices_from_guests=1)
		frappe.db.set_value("Item", self.item, "min_order_qty", 5)
		frappe.get_doc(
			{
				"doctype": "Pricing Rule",
				"title": f"ZZ Bulk Tier {frappe.generate_hash(length=5)}",
				"apply_on": "Item Code",
				"price_or_product_discount": "Price",
				"selling": 1,
				"min_qty": 10,
				"max_qty": 24,
				"rate_or_discount": "Rate",
				"rate": 52.0,
				"currency": self.currency,
				"items": [{"item_code": self.item}],
			}
		).insert(ignore_permissions=True)

		# Guest sees hidden prices and cannot add to cart.
		frappe.set_user("Guest")
		guest_product = catalog_sdk.get_product(self.route)
		self.assertIsNone(guest_product["price"])
		self.assertTrue(guest_product.get("price_hidden"))
		self.assertTrue(guest_product["available"])
		with self.assertRaises(frappe.PermissionError):
			cart_sdk.add_lines([{"item_code": self.item, "qty": 5}])

		# Approved B2B buyer sees wholesale list price, retail compare-at, MOQ, and volume tiers.
		buyer, _customer = self.make_approved_b2b_buyer()
		frappe.set_user(buyer)
		b2b_product = catalog_sdk.get_product(self.route)
		self.assertEqual(b2b_product["price"], 60.0)
		self.assertFalse(b2b_product.get("price_hidden"))
		variant = b2b_product["variants"][0]
		self.assertEqual(variant["price"], 60.0)
		self.assertEqual(variant["compare_at_price"], 90.0)
		self.assertEqual(variant["min_order_qty"], 5.0)
		self.assertEqual(len(variant["volume_pricing"]), 1)
		self.assertEqual(variant["volume_pricing"][0]["min_qty"], 10.0)
		self.assertEqual(variant["volume_pricing"][0]["rate"], 52.0)

	def test_full_rfq_lifecycle_cart_to_quote_to_sales_order(self):
		self.enable_b2b(b2b_min_order_amount=5000, b2b_require_po_number=1)
		buyer, customer = self.make_approved_b2b_buyer()
		frappe.set_user(buyer)
		cart_sdk.add_lines([{"item_code": self.item, "qty": 3}])

		# Quotes stay allowed even below the direct B2B checkout MOV.
		created = b2b_api.submit_quote(
			po_no="PO-RFQ-01",
			needed_by=str(add_days(getdate(), 14)),
			buyer_note="Please offer 10% bulk discount",
		)
		self.assertEqual(created["status"], "Requested")
		self.assertEqual(created["po_no"], "PO-RFQ-01")
		self.assertEqual(frappe.db.get_value("Quotation", created["name"], "order_type"), "Sales")

		# Merchant reviews, revises unit price & terms, and sends the quote.
		frappe.set_user("Administrator")
		requested_tab = admin_b2b.get_quotes(tab="requested", search=created["name"])
		self.assertEqual([row["name"] for row in requested_tab["quotes"]], [created["name"]])

		detail = admin_b2b.get_quote(created["name"])
		row_name = detail["items"][0]["name"]
		admin_b2b.save_quote_pricing(
			quote=created["name"],
			items=frappe.as_json([{"name": row_name, "qty": 3, "rate": 50.0}]),
			payment_terms=self.net_30,
			valid_till=str(add_days(getdate(), 21)),
			merchant_note="Approved at 50 per unit on Net 30.",
		)
		sent = admin_b2b.send_quote(created["name"])
		self.assertEqual(sent["status"], "Quoted")
		self.assertEqual(sent["docstatus"], 1)
		self.assertEqual(sent["subtotal"], 150.0)

		# Buyer views the sent quote and accepts it into a Sales Order.
		frappe.set_user(buyer)
		my_quotes = b2b_api.list_quotes()
		self.assertEqual([q["name"] for q in my_quotes["quotes"]], [created["name"]])
		buyer_view = b2b_api.get_quote(created["name"])
		self.assertTrue(buyer_view["can_accept"])

		accepted = b2b_api.accept_quote(created["name"], po_no="PO-FINAL-99")
		so_name = accepted["sales_order"]
		self.assertTrue(so_name)

		so = frappe.get_doc("Sales Order", so_name)
		self.assertEqual(so.docstatus, 1)
		self.assertEqual(so.customer, customer)
		self.assertEqual(so.order_type, "Shopping Cart")
		self.assertEqual(so.po_no, "PO-FINAL-99")
		self.assertEqual(so.payment_terms_template, self.net_30)
		self.assertEqual(so.custom_ecommerce_payment_mode, INVOICE_PAYMENT_MODE)
		self.assertEqual(so.items[0].rate, 50.0)
		self.assertEqual(
			frappe.db.get_value("Quotation", created["name"], "custom_b2b_quote_status"), "Accepted"
		)

		frappe.set_user("Administrator")
		admin_order = admin_orders.get_order(so_name)
		self.assertEqual(admin_order["po_no"], "PO-FINAL-99")
		self.assertEqual(admin_order["payment_terms"], self.net_30)
		self.assertTrue(admin_order["is_invoice"])

	def test_expired_and_declined_quotes_cannot_be_accepted(self):
		self.enable_b2b()
		buyer, _customer = self.make_approved_b2b_buyer()
		frappe.set_user(buyer)
		cart_sdk.add_lines([{"item_code": self.item, "qty": 2}])
		created = b2b_api.submit_quote()

		frappe.set_user("Administrator")
		admin_b2b.send_quote(created["name"])
		frappe.db.set_value("Quotation", created["name"], "valid_till", str(add_days(getdate(), -1)))

		frappe.set_user(buyer)
		with self.assertRaises(frappe.ValidationError):
			b2b_api.accept_quote(created["name"])

		# A live sent quote can be declined by the buyer and can no longer be accepted.
		cart_sdk.add_lines([{"item_code": self.item, "qty": 2}])
		second = b2b_api.submit_quote()
		frappe.set_user("Administrator")
		admin_b2b.send_quote(second["name"])
		frappe.set_user(buyer)
		declined = b2b_api.decline_quote(second["name"], reason="Changed project scope")
		self.assertEqual(declined["status"], "Declined")
		with self.assertRaises(frappe.ValidationError):
			b2b_api.accept_quote(second["name"])

	def test_invoice_checkout_enforces_moq_mov_po_and_credit_limit(self):
		self.enable_b2b(b2b_require_po_number=1, b2b_min_order_amount=300)
		frappe.db.set_value("Item", self.item, "min_order_qty", 4)
		buyer, customer = self.make_approved_b2b_buyer(allow_net_terms=1)

		frappe.set_user(buyer)
		cart_sdk.add_lines([{"item_code": self.item, "qty": 2}])
		checkout_api.set_addresses(frappe.as_json(BILLING_ADDRESS))

		methods = checkout_sdk.list_payment_methods()
		invoice_methods = [m for m in methods if m["id"] == INVOICE_PAYMENT_MODE]
		self.assertEqual(len(invoice_methods), 1)
		self.assertTrue(invoice_methods[0]["is_invoice"])

		# Below MOQ (2 < 4) is refused at start_payment.
		with self.assertRaises(frappe.ValidationError):
			checkout_sdk.start_payment(INVOICE_PAYMENT_MODE)

		# Meet MOQ (4 * 60 = 240) but still below MOV (300) is refused.
		cart_sdk.add_lines([{"item_code": self.item, "qty": 2}])
		checkout_api.set_addresses(frappe.as_json(BILLING_ADDRESS))
		with self.assertRaises(frappe.ValidationError):
			checkout_sdk.start_payment(INVOICE_PAYMENT_MODE)

		# Meet MOV (6 * 60 = 360) but missing mandatory PO number is refused.
		cart_sdk.add_lines([{"item_code": self.item, "qty": 2}])
		checkout_api.set_addresses(frappe.as_json(BILLING_ADDRESS))
		with self.assertRaises(frappe.ValidationError):
			checkout_sdk.start_payment(INVOICE_PAYMENT_MODE)

		# Set PO number, then set tight credit limit (200 < 360) to verify credit enforcement.
		b2b_api.set_checkout_po_number("PO-INV-2026")
		frappe.set_user("Administrator")
		admin_b2b.save_customer_b2b(customer, credit_limit=200)
		frappe.set_user(buyer)
		with self.assertRaises(frappe.ValidationError):
			checkout_sdk.start_payment(INVOICE_PAYMENT_MODE)

		# Raise credit limit and complete the Pay on Invoice checkout.
		frappe.set_user("Administrator")
		admin_b2b.save_customer_b2b(customer, credit_limit=1000)
		frappe.set_user(buyer)
		quotation = _get_cart_quotation()
		self.assertEqual(quotation.custom_b2b_po_no, "PO-INV-2026")

		session = checkout_sdk.start_payment(INVOICE_PAYMENT_MODE)
		completed = checkout_sdk.complete(session["reference_id"])
		self.assertEqual(completed["status"], "Paid")
		so = frappe.get_doc("Sales Order", completed["order"]["name"])
		self.assertEqual(so.docstatus, 1)
		self.assertEqual(so.order_type, "Shopping Cart")
		self.assertEqual(so.po_no, "PO-INV-2026")
		self.assertEqual(so.payment_terms_template, self.net_30)
		self.assertEqual(so.custom_ecommerce_payment_mode, INVOICE_PAYMENT_MODE)

	def test_quick_order_requires_approval_and_returns_wholesale_rates(self):
		self.enable_b2b()
		frappe.db.set_value("Item", self.item, "min_order_qty", 3)

		unapproved = self.create_shopper()
		frappe.set_user(unapproved)
		with self.assertRaises(frappe.PermissionError):
			b2b_api.get_quick_order_items()

		buyer, _customer = self.make_approved_b2b_buyer()
		frappe.set_user(buyer)
		result = b2b_api.get_quick_order_items(query=self.item)
		matching = [row for row in result["items"] if row["item_code"] == self.item]
		self.assertEqual(len(matching), 1)
		self.assertEqual(matching[0]["price"], 60.0)
		self.assertEqual(matching[0]["min_order_qty"], 3.0)
