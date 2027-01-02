# Copyright (c) 2026, company@bwhstudios.com and Contributors

from unittest.mock import patch

import frappe
from bwh_payments_core.connectors.stripe.stub import StubStripeClient
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, flt, nowdate

from commera.api.admin import b2b as admin_b2b
from commera.api.admin import orders as admin_orders
from commera.api.storefront import checkout as checkout_api
from commera.api.storefront import wholesale as b2b_api
from commera.b2b.quotes import effective_quote_status
from commera.checkout.cod import COD_PAYMENT_MODE
from commera.checkout.payment_request import on_payment_request_update
from commera.checkout.payments import resolve_checkout_payment
from commera.checkout.stock import MAX_CART_LINES
from commera.commera.doctype.commera_cart.commera_cart import get_session_cart
from commera.commera_payment_gateways.doctype.gateway_payment_request.test_gateway_payment_request import (
	GATEWAY,
	configure_stripe_gateway,
)
from commera.customers.party import get_party
from commera.platform.compat import get_company_account
from commera.sdk import cart as cart_sdk
from commera.tests import test_cart_checkout, test_market_taxes
from commera.tests.test_admin_orders import ensure_fiscal_year
from commera.tests.test_market_prices import make_price_list
from commera.tests.test_order_access import make_staff_user

ADDRESS = {
	"first_name": "Verve",
	"last_name": "Buyer",
	"address_line1": "42 Trade Park",
	"city": "Riyadh",
	"country": test_cart_checkout.COUNTRY,
	"phone": "+966500000123",
}


class TestB2BQuotes(IntegrationTestCase):
	create_shopper = test_cart_checkout.TestCartCheckout.create_shopper
	create_item = test_cart_checkout.TestCartCheckout.create_item

	def publish_variant(self, item_code: str) -> str:
		slug = f"zz-q-{frappe.generate_hash(length=8)}"
		variant = frappe.get_doc(
			{
				"doctype": "Style Attribute Variant",
				"name": slug.upper(),
				"item_style": item_code,
				"attribute_value": "Red",
				"display_name": "ZZ Quote Product",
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
		self.wholesale_list = make_price_list(
			f"ZZ Quote List {frappe.generate_hash(length=5)}", self.currency
		)
		self.item = self.create_item(sale_rate=100.0, stock_qty=50.0)
		self.second_item = self.create_item(sale_rate=80.0, stock_qty=50.0)
		self.set_price(self.item, self.wholesale_list, 75.0)
		self.set_price(self.second_item, self.wholesale_list, 60.0)
		self.publish_variant(self.item)
		self.publish_variant(self.second_item)
		self.set_settings(
			b2b_enabled=1,
			b2b_allow_quotes=1,
			b2b_default_price_list=self.wholesale_list,
			b2b_require_po_number=0,
			cod_enabled=1,
			cod_charge=0,
		)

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

	def make_approved_buyer(self):
		buyer = self.create_shopper()
		frappe.set_user(buyer)
		b2b_api.apply_for_b2b("Verve Trade LLC", "Bulk orders")
		customer = get_party().name
		frappe.set_user("Administrator")
		admin_b2b.save_customer_b2b(customer, "Approved")
		frappe.set_user(buyer)
		return buyer, customer

	def make_address(
		self, customer: str, title: str, line1: str, *, billing: bool = False, shipping: bool = False
	):
		addr = frappe.get_doc(
			{
				"doctype": "Address",
				"address_title": title,
				"address_type": "Billing" if billing else "Shipping",
				"address_line1": line1,
				"city": "Riyadh",
				"country": test_cart_checkout.COUNTRY,
				"phone": "+966500000123",
				"is_primary_address": int(billing),
				"is_shipping_address": int(shipping),
				"links": [{"link_doctype": "Customer", "link_name": customer}],
			}
		).insert(ignore_permissions=True)
		return addr.name

	def test_a_store_without_its_gst_address_refuses_a_quote_in_plain_words(self):
		self.make_approved_buyer()
		cart_sdk.add_lines([{"item_code": self.item, "qty": 1}])

		with (
			patch("commera.taxes.regional.india.is_gst_address_missing", return_value=True),
			self.assertRaisesRegex(frappe.ValidationError, "This store can't take orders right now"),
		):
			b2b_api.request_quote()

	def test_request_preserves_custom_lines_addresses_and_unticked_cart_items(self):
		buyer, customer = self.make_approved_buyer()
		frappe.set_user("Administrator")
		billing = self.make_address(customer, "HQ Billing", "1 Finance St", billing=True)
		shipping = self.make_address(customer, "Warehouse Dock", "99 Depot Rd", shipping=True)
		frappe.set_user(buyer)

		cart_sdk.add_lines(
			[
				{"item_code": self.item, "qty": 2, "attributes": {"Embroidery": "Logo A"}, "selected": 1},
				{"item_code": self.item, "qty": 3, "attributes": {"Embroidery": "Logo B"}, "selected": 1},
				{"item_code": self.second_item, "qty": 1, "selected": 0},
			]
		)
		quote = b2b_api.request_quote(
			po_no="PO-300",
			needed_by=add_days(nowdate(), 7),
			buyer_note="Need logo packs",
			billing_address=billing,
			shipping_address=shipping,
		)
		self.assertEqual(quote["status"], "Requested")
		self.assertEqual(len(quote["items"]), 2)
		self.assertEqual(
			[row["attributes"] for row in quote["items"]],
			[{"Embroidery": "Logo A"}, {"Embroidery": "Logo B"}],
		)
		self.assertEqual(quote["billing_address"]["name"], billing)
		self.assertEqual(quote["shipping_address"]["name"], shipping)

		# Unticked line remains in the cart while quoted lines were cleared.
		remaining = get_session_cart()
		self.assertEqual(len(remaining.lines), 1)
		self.assertEqual(remaining.lines[0].item_code, self.second_item)

	def test_merchant_preview_send_revise_and_supersede_flow(self):
		buyer, _customer = self.make_approved_buyer()
		cart_sdk.add_lines([{"item_code": self.item, "qty": 4}])
		created = b2b_api.request_quote(po_no="PO-400")
		line_name = created["items"][0]["name"]

		frappe.set_user("Administrator")
		staff = make_staff_user("Commera Admin")
		frappe.set_user(staff)

		preview = admin_b2b.save_quote_pricing(
			created["name"],
			items=[{"name": line_name, "qty": 4, "rate": 60}],
			shipping_charge=25,
			preview_only=1,
		)
		self.assertEqual(flt(preview["subtotal"]), 240.0)
		self.assertEqual(flt(preview["shipping_charge"]), 25.0)
		self.assertEqual(flt(preview["grand_total"]), 265.0)
		# Preview did not persist changes.
		self.assertEqual(flt(admin_b2b.get_quote(created["name"])["grand_total"]), 300.0)

		sent = admin_b2b.send_quote(
			created["name"],
			items=[{"name": line_name, "qty": 4, "rate": 60}],
			shipping_charge=25,
			valid_till=add_days(nowdate(), 10),
			merchant_note="Includes pallet delivery",
		)
		self.assertEqual(sent["status"], "Quoted")
		self.assertEqual(sent["docstatus"], 1)
		self.assertEqual(flt(sent["grand_total"]), 265.0)
		with self.assertRaises(frappe.ValidationError):
			admin_b2b.save_quote_pricing(created["name"], shipping_charge=10)

		revised = admin_b2b.revise_quote(created["name"])
		self.assertEqual(revised["status"], "Requested")
		self.assertEqual(revised["revision"]["previous_name"], created["name"])

		old_after = admin_b2b.get_quote(created["name"])
		self.assertEqual(old_after["status"], "Superseded")
		self.assertEqual(old_after["superseded_by"], revised["name"])

		# Superseded quote cannot be paid by buyer.
		frappe.set_user(buyer)
		with self.assertRaises(frappe.ValidationError):
			b2b_api.start_quote_payment(created["name"], COD_PAYMENT_MODE)

		# Merchant updates revised rate and resends; revision summary reflects delta.
		frappe.set_user(staff)
		rev_line = revised["items"][0]["name"]
		resent = admin_b2b.send_quote(
			revised["name"],
			items=[{"name": rev_line, "qty": 4, "rate": 55}],
			shipping_charge=25,
		)
		self.assertEqual(resent["status"], "Quoted")
		self.assertEqual(flt(resent["grand_total"]), 245.0)
		self.assertEqual(flt(resent["revision"]["old_total"]), 265.0)
		self.assertEqual(flt(resent["revision"]["new_total"]), 245.0)
		self.assertEqual(flt(resent["revision"]["delta"]), -20.0)

	def quote_without_address(self, shipping_charge=0):
		buyer, customer = self.make_approved_buyer()
		cart_sdk.add_lines([{"item_code": self.item, "qty": 2}])
		created = b2b_api.request_quote()
		frappe.set_user("Administrator")
		sent = admin_b2b.send_quote(created["name"], shipping_charge=shipping_charge)
		frappe.set_user(buyer)
		self.assertFalse(sent["shipping_address"])
		return sent, customer

	def test_no_payment_starts_without_a_destination(self):
		sent, _customer = self.quote_without_address()
		checkout = b2b_api.get_buyer_quote(sent["name"])["checkout"]
		self.assertTrue(checkout["needs_address"])
		self.assertFalse(checkout["saved_addresses"])
		buyer = frappe.session.user
		frappe.set_user("Administrator")
		configure_stripe_gateway()
		frappe.set_user(buyer)
		for mode in (GATEWAY, COD_PAYMENT_MODE):
			with self.subTest(mode=mode), self.assertRaisesRegex(frappe.ValidationError, "delivery address"):
				b2b_api.start_quote_payment(sent["name"], mode)
		self.assertFalse(frappe.db.exists("Gateway Payment Request", {"ref_docname": sent["name"]}))
		self.assertFalse(frappe.db.get_value("Quotation", sent["name"], "custom_reviewed_checkout"))

	def render_quote(self, name):
		return self.render_account_page("/account/quotes/detail", "pages/account/quotes/detail.html", id=name)

	def render_account_page(self, path, template_path, **form):
		from werkzeug.test import EnvironBuilder
		from werkzeug.wrappers import Request

		from commera.shop_themes.doctype.shop_theme.shop_theme import get_theme_context, render_theme_context
		from commera.shop_themes.theme_resolver import ThemePageRenderer

		theme = get_theme_context("Commera Standard")
		request = Request(EnvironBuilder(path=path).get_environ())
		with (
			patch.object(frappe.local, "request", request, create=True),
			patch.dict(frappe.local.form_dict, form),
			render_theme_context(theme),
		):
			renderer = ThemePageRenderer(path.strip("/"))
			renderer.theme_dirs = theme["dirs"]
			renderer.template_path = template_path
			return renderer.render().get_data(as_text=True)

	def test_a_missing_quote_links_back_to_the_quotes(self):
		self.make_approved_buyer()
		html = self.render_quote(f"ZZ-MISSING-{frappe.generate_hash(length=6)}")
		self.assertIn("Quote not available", html)
		self.assertIn("Back to quotes</a>", html)

	def test_a_buyer_without_quotes_is_sent_shopping(self):
		self.make_approved_buyer()
		html = self.render_account_page("/account/quotes", "pages/account/quotes/index.html")
		self.assertIn("No quotes yet", html)
		self.assertIn("Continue shopping</a>", html)

	def test_an_empty_filter_offers_every_quote(self):
		self.make_approved_buyer()
		cart_sdk.add_lines([{"item_code": self.item, "qty": 1}])
		b2b_api.request_quote()
		html = self.render_account_page("/account/quotes", "pages/account/quotes/index.html", status="closed")
		self.assertIn("No quotes in this view", html)
		self.assertIn("View all quotes</a>", html)

	def test_standard_offers_an_address_form_on_the_quote(self):
		sent, _customer = self.quote_without_address()
		html = self.render_quote(sent["name"])
		self.assertIn('x-ref="addressForm"', html)
		self.assertIn('x-model="form.address_line1"', html)
		self.assertIn('x-model="form.country"', html)
		self.assertIn(':disabled="address_pending"', html)

	def test_a_new_address_keeps_the_negotiated_shipping_charge(self):
		from commera.sdk import account

		sent, _customer = self.quote_without_address(shipping_charge=14)
		address = account.save_address(ADDRESS)["name"]
		b2b_api.start_quote_payment(
			sent["name"],
			COD_PAYMENT_MODE,
			expected_total=sent["grand_total"],
			billing_address=address,
			shipping_address=address,
		)
		result = resolve_checkout_payment(sent["name"], COD_PAYMENT_MODE)
		order = frappe.get_doc("Sales Order", result["order_name"])
		self.assertEqual(order.shipping_address_name, address)
		self.assertEqual(order.customer_address, address)
		self.assertIn(ADDRESS["address_line1"], order.shipping_address)
		self.assertEqual(order.grand_total, sent["grand_total"])
		self.assertEqual(sent["shipping_charge"], 14)

	def test_a_saved_destination_must_still_be_serviceable(self):
		from commera.tests.test_admin_orders import make_shipping_rule

		buyer, customer = self.make_approved_buyer()
		self.make_address(customer, "Dock", "2 Dock Road", billing=True, shipping=True)
		cart_sdk.add_lines([{"item_code": self.item, "qty": 2}])
		created = b2b_api.request_quote()
		frappe.set_user("Administrator")
		sent = admin_b2b.send_quote(created["name"], shipping_charge=14)
		rule = make_shipping_rule(99)
		rule.append("countries", {"country": "Egypt"})
		rule.save()
		self.set_settings(shipping_rule=rule.name)
		frappe.set_user(buyer)
		checkout = b2b_api.get_buyer_quote(sent["name"])["checkout"]
		self.assertIn("revised quote", checkout["address_error"])
		html = self.render_quote(sent["name"])
		self.assertIn(checkout["address_error"], html)
		self.assertNotIn("No payment methods are available for this currency.", html)
		self.assertFalse(checkout["payment_methods"])
		with self.assertRaisesRegex(frappe.ValidationError, "do not deliver"):
			b2b_api.start_quote_payment(sent["name"], COD_PAYMENT_MODE)

	def test_an_unlinked_or_invalid_address_is_refused(self):
		sent, customer = self.quote_without_address()
		address = self.make_address(customer, "Dock", "2 Dock Road")
		with self.assertRaises(frappe.PermissionError):
			b2b_api.start_quote_payment(sent["name"], COD_PAYMENT_MODE, shipping_address="Unknown")
		for field, value in (("city", " "), ("country", "Invalid Country")):
			original = frappe.db.get_value("Address", address, field)
			frappe.db.set_value("Address", address, field, value)
			with self.subTest(field=field), self.assertRaises(frappe.ValidationError):
				b2b_api.start_quote_payment(
					sent["name"], COD_PAYMENT_MODE, billing_address=address, shipping_address=address
				)
			frappe.db.set_value("Address", address, field, original)

	def test_another_markets_address_is_hidden_and_refused_at_payment(self):
		from commera.localization.address_countries import AddressCountryError
		from commera.tests.test_markets import make_market, use_markets

		use_markets(self)
		make_market("Egypt", ["Egypt"], "en", handle="egypt")
		sent, customer = self.quote_without_address()
		address = self.make_address(customer, "Dock", "2 Dock Road")
		frappe.db.set_value("Address", address, "country", "Egypt")
		self.assertFalse(b2b_api.get_buyer_quote(sent["name"])["checkout"]["saved_addresses"])
		with self.assertRaises(AddressCountryError):
			b2b_api.start_quote_payment(
				sent["name"], COD_PAYMENT_MODE, billing_address=address, shipping_address=address
			)

	def test_a_stale_tab_cannot_pay_for_a_different_destination(self):
		sent, customer = self.quote_without_address()
		first = self.make_address(customer, "Dock", "2 Dock Road")
		second = self.make_address(customer, "Office", "3 Office Road")
		b2b_api.start_quote_payment(sent["name"], COD_PAYMENT_MODE, shipping_address=first)
		with self.assertRaisesRegex(frappe.ValidationError, "Please review"):
			b2b_api.start_quote_payment(sent["name"], COD_PAYMENT_MODE, shipping_address=second)
		self.assertEqual(frappe.db.get_value("Quotation", sent["name"], "shipping_address_name"), first)

	def test_a_disabled_destination_blocks_confirmation_after_review(self):
		sent, customer = self.quote_without_address()
		address = self.make_address(customer, "Dock", "2 Dock Road", shipping=True)
		b2b_api.start_quote_payment(
			sent["name"], COD_PAYMENT_MODE, billing_address=address, shipping_address=address
		)
		frappe.db.set_value("Address", address, "disabled", 1)
		with self.assertRaises(frappe.ValidationError):
			resolve_checkout_payment(sent["name"], COD_PAYMENT_MODE)
		self.assertFalse(frappe.db.exists("Sales Order", {"commera_b2b_quote": sent["name"]}))

	def test_a_different_tax_zone_requires_a_revised_quote(self):
		from commera.tests.test_cart_tax_rules import TestCartTaxRules

		sent, customer = self.quote_without_address(shipping_charge=14)
		buyer = frappe.session.user
		frappe.set_user("Administrator")
		self.account = test_market_taxes.make_tax_account(self.company)
		template = test_market_taxes.MarketTaxTestCase.make_template(self, 15)
		TestCartTaxRules.make_tax_rule(self, template, shipping_country="Egypt")
		address = self.make_address(customer, "Depot", "2 Depot Road")
		frappe.db.set_value("Address", address, "country", "Egypt")
		frappe.set_user(buyer)
		with self.assertRaisesRegex(frappe.ValidationError, "revised quote"):
			b2b_api.start_quote_payment(
				sent["name"], COD_PAYMENT_MODE, billing_address=address, shipping_address=address
			)
		quote = frappe.get_doc("Quotation", sent["name"])
		self.assertFalse(quote.shipping_address_name)
		self.assertEqual(quote.grand_total, sent["grand_total"])

	def test_gateway_payment_preserves_negotiated_rates_and_dedupes_retries(self):
		buyer, customer = self.make_approved_buyer()
		self.make_address(customer, "Trade", "1 Trade St", billing=True, shipping=True)
		cart_sdk.add_lines(
			[
				{"item_code": self.item, "qty": 2, "attributes": {"Finish": "Matte"}},
				{"item_code": self.item, "qty": 3, "attributes": {"Finish": "Gloss"}},
			]
		)
		created = b2b_api.request_quote(po_no="PO-500")

		frappe.set_user("Administrator")
		StubStripeClient.reset()
		configure_stripe_gateway()
		gateway = GATEWAY
		if not frappe.db.exists("Mode of Payment", gateway):
			cash_account = get_company_account(self.company, "default_cash_account")
			frappe.get_doc(
				{
					"doctype": "Mode of Payment",
					"mode_of_payment": gateway,
					"enabled": 1,
					"type": "Bank",
					"accounts": [{"company": self.company, "default_account": cash_account}],
				}
			).insert(ignore_permissions=True)
		sent = admin_b2b.send_quote(
			created["name"],
			items=[
				{"name": created["items"][0]["name"], "qty": 2, "rate": 50},
				{"name": created["items"][1]["name"], "qty": 3, "rate": 62},
			],
			shipping_charge=14,
		)
		# Even if catalog wholesale price changes after quote is sent, quote rates must hold.
		frappe.db.set_value(
			"Item Price", {"item_code": self.item, "price_list": self.wholesale_list}, "price_list_rate", 95
		)

		frappe.set_user(buyer)
		b2b_api.start_quote_payment(sent["name"], COD_PAYMENT_MODE, expected_total=sent["grand_total"])
		with patch.object(frappe.db, "commit"):
			first_try = b2b_api.start_quote_payment(
				sent["name"], gateway, po_no="PO-500", expected_total=sent["grand_total"]
			)
		with self.assertRaisesRegex(frappe.ValidationError, "already in progress"):
			resolve_checkout_payment(sent["name"], COD_PAYMENT_MODE)
		self.assertFalse(frappe.db.exists("Sales Order", {"commera_b2b_quote": sent["name"]}))
		# Failed payment keeps the quote Quoted and recoverable.
		pr_fail = frappe.get_doc("Gateway Payment Request", first_try["reference_id"])
		pr_fail.db_set("status", "Not Paid")
		self.assertEqual(b2b_api.get_buyer_quote(sent["name"])["status"], "Quoted")
		with self.assertRaisesRegex(frappe.ValidationError, "Please review"):
			resolve_checkout_payment(sent["name"], COD_PAYMENT_MODE)

		with patch.object(frappe.db, "commit"):
			second_try = b2b_api.start_quote_payment(
				sent["name"], gateway, po_no="PO-501", expected_total=sent["grand_total"]
			)

		frappe.set_user("Administrator")
		pr_ok = frappe.get_doc("Gateway Payment Request", second_try["reference_id"])
		pr_ok.status = "Paid"
		pr_ok.save(ignore_permissions=True)

		# Replay webhook / hook call to verify strict idempotency.
		on_payment_request_update(pr_ok)

		orders = frappe.get_all("Sales Order", filters={"commera_b2b_quote": sent["name"]}, pluck="name")
		self.assertEqual(len(orders), 1)
		so = frappe.get_doc("Sales Order", orders[0])
		self.assertEqual(so.docstatus, 1)
		self.assertEqual(so.po_no, "PO-501")
		self.assertEqual(flt(so.grand_total), flt(sent["grand_total"]))
		self.assertEqual(
			[(r.rate, r.custom_line_attributes) for r in so.items],
			[(50.0, '{"Finish": "Matte"}'), (62.0, '{"Finish": "Gloss"}')],
		)
		self.assertEqual(admin_orders.get_order(so.name)["b2b_quote"], sent["name"])

		# Duplicate payment attempt on accepted quote is refused.
		frappe.set_user(buyer)
		with self.assertRaises(frappe.ValidationError):
			b2b_api.start_quote_payment(sent["name"], gateway, po_no="PO-501")

	def test_a_zero_quote_is_accepted_without_a_gateway(self):
		buyer, customer = self.make_approved_buyer()
		address = self.make_address(customer, "Buyer", "42 Trade Park", billing=True, shipping=True)
		cart_sdk.add_lines([{"item_code": self.item, "qty": 1}])
		created = b2b_api.request_quote()
		frappe.set_user("Administrator")
		sent = admin_b2b.send_quote(
			created["name"],
			items=[{"name": created["items"][0]["name"], "qty": 1, "rate": 0}],
		)
		self.assertEqual(sent["grand_total"], 0)

		frappe.set_user(buyer)
		with patch("commera.checkout.gateways.get_payment_modes_for_currency", side_effect=AssertionError):
			detail = b2b_api.get_buyer_quote(sent["name"])
			self.assertEqual(detail["checkout"]["payment_methods"], [])
			session = b2b_api.start_quote_payment(
				sent["name"], GATEWAY, expected_total=0, billing_address=address, shipping_address=address
			)
		result = resolve_checkout_payment(session["reference_id"])
		self.assertEqual(result["status"], "Paid")
		self.assertEqual(result["grand_total"], 0)
		self.assertFalse(frappe.db.exists("Gateway Payment Request", {"ref_docname": sent["name"]}))

	def test_cod_checkout_expiry_po_policy_and_revocation(self):
		buyer, customer = self.make_approved_buyer()
		self.make_address(customer, "Trade", "1 Trade St", billing=True, shipping=True)
		colleague = self.create_shopper()
		frappe.set_user("Administrator")
		cust_doc = frappe.get_doc("Customer", customer)
		cust_doc.append("portal_users", {"user": colleague})
		cust_doc.save()

		frappe.set_user(buyer)
		cart_sdk.add_lines([{"item_code": self.item, "qty": 2}])
		created = b2b_api.request_quote()

		frappe.set_user("Administrator")
		sent = admin_b2b.send_quote(
			created["name"],
			items=[{"name": created["items"][0]["name"], "qty": 2, "rate": 65}],
		)

		# Expired quote refuses payment.
		frappe.db.set_value("Quotation", sent["name"], "valid_till", add_days(nowdate(), -1))
		self.assertEqual(effective_quote_status(frappe.get_doc("Quotation", sent["name"])), "Expired")
		frappe.set_user(buyer)
		with self.assertRaises(frappe.ValidationError):
			b2b_api.start_quote_payment(sent["name"], COD_PAYMENT_MODE)

		# Restore valid date and enforce required PO.
		frappe.set_user("Administrator")
		frappe.db.set_value("Quotation", sent["name"], "valid_till", add_days(nowdate(), 5))
		self.set_settings(b2b_require_po_number=1)

		# Colleague on same customer can view and start COD checkout, but must supply PO.
		frappe.set_user(colleague)
		self.assertEqual(b2b_api.get_buyer_quote(sent["name"])["status"], "Quoted")
		with self.assertRaises(frappe.ValidationError):
			b2b_api.start_quote_payment(sent["name"], COD_PAYMENT_MODE)

		b2b_api.start_quote_payment(sent["name"], COD_PAYMENT_MODE, po_no="PO-COD-1", expected_total=130.0)
		first_confirm = resolve_checkout_payment(sent["name"], COD_PAYMENT_MODE)
		second_confirm = resolve_checkout_payment(sent["name"], COD_PAYMENT_MODE)
		self.assertEqual(first_confirm["order_name"], second_confirm["order_name"])
		self.assertEqual(len(frappe.get_all("Sales Order", filters={"commera_b2b_quote": sent["name"]})), 1)

		# Removing colleague from portal_users revokes quote access immediately.
		frappe.set_user("Administrator")
		cust_doc.reload()
		cust_doc.portal_users = [row for row in cust_doc.portal_users if row.user != colleague]
		cust_doc.save()
		frappe.set_user(colleague)
		with self.assertRaises(frappe.PermissionError):
			b2b_api.get_buyer_quote(sent["name"])

	def test_buyer_withdraw_and_merchant_decline(self):
		_buyer, _customer = self.make_approved_buyer()
		cart_sdk.add_lines([{"item_code": self.item, "qty": 1}])
		q1 = b2b_api.request_quote()
		withdrawn = b2b_api.decline_quote(q1["name"], reason="No longer needed")
		self.assertEqual(withdrawn["status"], "Declined")

		cart_sdk.add_lines([{"item_code": self.item, "qty": 2}])
		q2 = b2b_api.request_quote()
		frappe.set_user("Administrator")
		sent = admin_b2b.send_quote(q2["name"])
		declined = admin_b2b.decline_quote(sent["name"], reason="Out of stock")
		self.assertEqual(declined["status"], "Declined")
		self.assertEqual(declined["docstatus"], 2)

	def test_a_quote_request_refuses_an_item_no_published_product_sells(self):
		internal = self.create_item(sale_rate=40.0, stock_qty=10.0)
		self.set_price(internal, self.wholesale_list, 30.0)
		self.make_approved_buyer()

		with self.assertRaisesRegex(frappe.ValidationError, "is not for sale"):
			b2b_api.request_quote(lines=[{"item_code": internal, "qty": 1}])
		with self.assertRaisesRegex(frappe.ValidationError, "at most"):
			b2b_api.request_quote(lines=[{"item_code": self.item, "qty": 1000}])

	def test_a_quote_with_more_lines_than_a_cart_can_be_paid(self):
		buyer, customer = self.make_approved_buyer()
		frappe.set_user("Administrator")
		address = self.make_address(customer, "Dock", "2 Dock Road", billing=True, shipping=True)
		frappe.set_user(buyer)
		created = b2b_api.request_quote(lines=[{"item_code": self.item, "qty": 1}])
		frappe.set_user("Administrator")
		quotation = frappe.get_doc("Quotation", created["name"])
		for _row in range(MAX_CART_LINES):
			quotation.append("items", {"item_code": self.second_item, "qty": 1, "warehouse": self.warehouse})
		quotation.save()
		sent = admin_b2b.send_quote(created["name"])
		self.assertGreater(len(sent["items"]), MAX_CART_LINES)
		frappe.set_user(buyer)

		b2b_api.start_quote_payment(
			sent["name"],
			COD_PAYMENT_MODE,
			expected_total=sent["grand_total"],
			billing_address=address,
			shipping_address=address,
		)
		result = resolve_checkout_payment(sent["name"], COD_PAYMENT_MODE)

		order = frappe.get_doc("Sales Order", result["order_name"])
		self.assertEqual(len(order.items), MAX_CART_LINES + 1)

	def test_declining_a_sent_quote_needs_the_right_to_cancel_it(self):
		self.make_approved_buyer()
		cart_sdk.add_lines([{"item_code": self.item, "qty": 1}])
		created = b2b_api.request_quote()
		frappe.set_user("Administrator")
		sent = admin_b2b.send_quote(created["name"])

		def refuse_cancel(quote=None, permission="read"):
			if permission == "cancel":
				raise frappe.PermissionError

		with patch("commera.api.admin.b2b.check_quote_access", side_effect=refuse_cancel):
			with self.assertRaises(frappe.PermissionError):
				admin_b2b.decline_quote(sent["name"])
		self.assertEqual(frappe.db.get_value("Quotation", sent["name"], "docstatus"), 1)

	def test_revoking_wholesale_access_cancels_pending_quote_payment_and_blocks_late_capture(self):
		buyer, customer = self.make_approved_buyer()
		address = self.make_address(customer, "Dock", "2 Dock Road", billing=True, shipping=True)
		configure_stripe_gateway()
		frappe.set_user(buyer)
		cart_sdk.add_lines([{"item_code": self.item, "qty": 1}])
		created = b2b_api.request_quote()
		frappe.set_user("Administrator")
		sent = admin_b2b.send_quote(created["name"])

		with patch(
			"bwh_payments_core.connectors.stripe.gateway.StripeGateway.get_client",
			return_value=StubStripeClient(),
		):
			frappe.set_user(buyer)
			with patch.object(frappe.db, "commit"):
				session = b2b_api.start_quote_payment(
					sent["name"], GATEWAY, billing_address=address, shipping_address=address
				)
			payment_request = frappe.get_doc("Gateway Payment Request", session["reference_id"])
			self.assertEqual(payment_request.status, "Pending")

			# Revoking wholesale approval cancels the pending gateway payment request.
			frappe.set_user("Administrator")
			with patch.object(frappe.db, "commit"):
				admin_b2b.save_customer_b2b(customer, "Rejected")
			payment_request.reload()
			self.assertEqual(payment_request.status, "Cancelled")

			# Re-approve, open a second session that cannot cancel, then revoke and capture late.
			admin_b2b.save_customer_b2b(customer, "Approved")
			frappe.set_user(buyer)
			with patch.object(frappe.db, "commit"):
				second = b2b_api.start_quote_payment(
					sent["name"], GATEWAY, billing_address=address, shipping_address=address
				)
			second_request = frappe.get_doc("Gateway Payment Request", second["reference_id"])
			frappe.set_user("Administrator")
			with (
				patch.object(frappe.db, "commit"),
				patch(
					"bwh_payments_core.connectors.stripe.gateway.StripeGateway.cancel_session",
					return_value=False,
				),
			):
				admin_b2b.save_customer_b2b(customer, "Rejected")
			second_request.reload()
			second_request.status = "Paid"
			second_request.save(ignore_permissions=True)
			second_request.reload()

		self.assertEqual(second_request.ref_doctype, "Quotation")
		self.assertEqual(second_request.status_reason_code, "wholesale_revoked")
		self.assertFalse(frappe.db.get_value("Quotation", sent["name"], "commera_b2b_sales_order"))

	def test_expired_quote_does_not_place_order_when_gateway_payment_settles_late(self):
		buyer, customer = self.make_approved_buyer()
		address = self.make_address(customer, "Dock", "2 Dock Road", billing=True, shipping=True)
		configure_stripe_gateway()
		frappe.set_user(buyer)
		cart_sdk.add_lines([{"item_code": self.item, "qty": 1}])
		created = b2b_api.request_quote()
		frappe.set_user("Administrator")
		sent = admin_b2b.send_quote(created["name"])

		with patch(
			"bwh_payments_core.connectors.stripe.gateway.StripeGateway.get_client",
			return_value=StubStripeClient(),
		):
			frappe.set_user(buyer)
			with patch.object(frappe.db, "commit"):
				session = b2b_api.start_quote_payment(
					sent["name"], GATEWAY, billing_address=address, shipping_address=address
				)

		frappe.set_user("Administrator")
		frappe.db.set_value("Quotation", sent["name"], "valid_till", add_days(nowdate(), -1))
		payment_request = frappe.get_doc("Gateway Payment Request", session["reference_id"])
		payment_request.status = "Paid"
		payment_request.save(ignore_permissions=True)
		payment_request.reload()

		self.assertEqual(payment_request.ref_doctype, "Quotation")
		self.assertEqual(payment_request.status_reason_code, "quote_not_payable")
		self.assertFalse(frappe.db.get_value("Quotation", sent["name"], "commera_b2b_sales_order"))

	def test_quote_gateway_payment_holds_stock_until_paid_or_cancelled(self):
		from commera.catalog.stock import get_available_stock

		frappe.db.set_value("Bin", {"item_code": self.item, "warehouse": self.warehouse}, "actual_qty", 1)
		buyer, customer = self.make_approved_buyer()
		address = self.make_address(customer, "Dock", "2 Dock Road", billing=True, shipping=True)
		configure_stripe_gateway()
		frappe.set_user(buyer)
		cart_sdk.add_lines([{"item_code": self.item, "qty": 1}])
		first = b2b_api.request_quote()
		cart_sdk.add_lines([{"item_code": self.item, "qty": 1}])
		second = b2b_api.request_quote()
		frappe.set_user("Administrator")
		sent_first = admin_b2b.send_quote(first["name"])
		sent_second = admin_b2b.send_quote(second["name"])

		with patch(
			"bwh_payments_core.connectors.stripe.gateway.StripeGateway.get_client",
			return_value=StubStripeClient(),
		):
			frappe.set_user(buyer)
			with patch.object(frappe.db, "commit"):
				session = b2b_api.start_quote_payment(
					sent_first["name"], GATEWAY, billing_address=address, shipping_address=address
				)
			frappe.set_user("Administrator")
			self.assertEqual(get_available_stock(self.item, self.warehouse)["stock_qty"], 0)

			frappe.set_user(buyer)
			with (
				patch.object(frappe.db, "commit"),
				self.assertRaisesRegex(frappe.ValidationError, "out of stock"),
			):
				b2b_api.start_quote_payment(
					sent_second["name"], GATEWAY, billing_address=address, shipping_address=address
				)

			frappe.set_user("Administrator")
			payment_request = frappe.get_doc("Gateway Payment Request", session["reference_id"])
			payment_request.status = "Cancelled"
			payment_request.save(ignore_permissions=True)
			self.assertEqual(get_available_stock(self.item, self.warehouse)["stock_qty"], 1)


class TestQuoteDirectParity(test_market_taxes.MarketTaxTestCase):
	def test_unchanged_quote_matches_direct_wholesale_checkout_totals(self):
		template = self.make_template(10)
		self.set_market_template(template)
		wholesale = make_price_list("Parity Wholesale", self.currency)
		self.make_item_price(self.item_code, wholesale, 200)
		self.set_single("Commera Settings", "b2b_default_price_list", wholesale)
		self.set_single("Commera Settings", "b2b_enabled", 1)
		self.set_single("Commera Settings", "b2b_allow_quotes", 1)
		self.set_single("Commera Settings", "cod_enabled", 1)
		self.set_single("Commera Settings", "cod_charge", 0)

		self.sign_in_shopper()
		buyer = frappe.session.user
		b2b_api.apply_for_b2b("Parity Studio")
		customer = get_party().name
		frappe.set_user("Administrator")
		admin_b2b.save_customer_b2b(customer, "Approved")
		frappe.set_user(buyer)

		address = {**ADDRESS, "country": "United Arab Emirates", "city": "Dubai"}
		with self.in_market():
			self.add(self.item_code)
			checkout_api.set_addresses(frappe.as_json(address))
			direct = cart_sdk.get_open_cart_quotation()

			created = b2b_api.request_quote(
				lines=[{"item_code": self.item_code, "qty": 1}],
				billing_address=direct.customer_address,
				shipping_address=direct.shipping_address_name,
			)
			frappe.set_user("Administrator")
			sent = admin_b2b.send_quote(created["name"])
			self.assertEqual(flt(sent["subtotal"]), flt(direct.net_total))
			self.assertEqual(flt(sent["tax"]), flt(direct.total_taxes_and_charges))
			self.assertEqual(flt(sent["grand_total"]), flt(direct.grand_total))

			# Revising negotiated rate updates tax and total accurately.
			revised = admin_b2b.revise_quote(sent["name"])
			resent = admin_b2b.send_quote(
				revised["name"],
				items=[{"name": revised["items"][0]["name"], "qty": 1, "rate": 150}],
			)
			self.assertEqual(
				(flt(resent["subtotal"]), flt(resent["tax"]), flt(resent["grand_total"])),
				(150.0, 15.0, 165.0),
			)


class TestB2BQuoteRequestConcurrency(IntegrationTestCase):
	def setUp(self):
		self.addCleanup(frappe.set_user, "Administrator")
		ensure_fiscal_year()

	def test_request_quote_retries_when_cart_changes_concurrently(self):
		from commera.tests import get_test_configurator
		from commera.tests.test_order_access import make_website_user
		from commera.tests.test_server_cart import commit_on_other_connection

		frappe.db.rollback()
		if frappe.db.db_type == "mariadb":
			frappe.db.sql("SET SESSION innodb_snapshot_isolation = ON")
			self.addCleanup(frappe.db.sql, "SET SESSION innodb_snapshot_isolation = DEFAULT")

		settings = frappe.get_cached_doc("Commera Settings")
		currency = frappe.db.get_value("Price List", settings.get_default_price_list(), "currency")
		saved_settings = {
			field: settings.get(field)
			for field in (
				"b2b_enabled",
				"b2b_allow_quotes",
				"b2b_default_price_list",
				"b2b_require_po_number",
			)
		}
		suffix = frappe.generate_hash(length=8).upper()
		wholesale_list = make_price_list(f"ZZ Quote Race {suffix}", currency)
		item = frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": f"ZZ-QRACE-{suffix}",
				"item_name": f"ZZ-QRACE-{suffix}",
				"item_group": "All Item Groups",
				"stock_uom": "Nos",
				"is_stock_item": 0,
			}
		).insert(ignore_permissions=True)
		item_price = frappe.get_doc(
			{
				"doctype": "Item Price",
				"item_code": item.name,
				"price_list": wholesale_list,
				"price_list_rate": 75.0,
			}
		).insert(ignore_permissions=True)
		variant = frappe.get_doc(
			{
				"doctype": "Style Attribute Variant",
				"configurator": get_test_configurator(),
				"item_style": item.name,
				"attribute_value": f"Race {suffix}",
				"display_name": f"ZZ Quote Race {suffix}",
				"route": f"zz-qrace-{suffix.lower()}",
				"sizes": [{"size": "Standard", "item_code": item.name}],
				"is_published": 1,
			}
		).insert(ignore_permissions=True)
		frappe.db.set_single_value(
			"Commera Settings",
			{
				"b2b_enabled": 1,
				"b2b_allow_quotes": 1,
				"b2b_default_price_list": wholesale_list,
				"b2b_require_po_number": 0,
			},
		)
		frappe.clear_document_cache("Commera Settings", "Commera Settings")

		buyer = make_website_user()
		frappe.set_user(buyer)
		b2b_api.apply_for_b2b("Race Trade LLC")
		customer = get_party().name
		frappe.set_user("Administrator")
		admin_b2b.save_customer_b2b(customer, "Approved")
		frappe.set_user(buyer)
		cart_sdk.add_lines([{"item_code": item.name, "qty": 2}])
		cart_name = get_session_cart(for_update=False).name

		# Commit fixtures so another connection can edit the cart while request_quote runs.
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		self.addCleanup(
			self.cleanup_committed,
			saved_settings=saved_settings,
			buyer=buyer,
			customer=customer,
			cart_name=cart_name,
			variant=variant.name,
			item_price=item_price.name,
			item=item.name,
			wholesale_list=wholesale_list,
		)

		frappe.set_user(buyer)
		self.assertEqual(frappe.get_all("Commera Cart Line", filters={"parent": cart_name}, pluck="qty"), [2])
		commit_on_other_connection(
			"update `tabCommera Cart` set revision = revision + 1 where name = %s", cart_name
		)
		commit_on_other_connection("update `tabCommera Cart Line` set qty = 3 where parent = %s", cart_name)

		quote = b2b_api.request_quote()

		self.assertEqual(quote["status"], "Requested")
		remaining = frappe.get_all("Commera Cart Line", filters={"parent": cart_name}, pluck="qty")
		expected = (3.0, []) if frappe.db.db_type == "postgres" else (2.0, [1])
		self.assertEqual((flt(quote["items"][0]["qty"]), remaining), expected)

	def cleanup_committed(
		self, *, saved_settings, buyer, customer, cart_name, variant, item_price, item, wholesale_list
	):
		frappe.db.rollback()
		frappe.set_user("Administrator")
		for name in frappe.get_all("Quotation", filters={"party_name": customer}, pluck="name"):
			frappe.delete_doc("Quotation", name, force=True, ignore_permissions=True)
		frappe.db.delete("Commera Cart Line", {"parent": cart_name})
		frappe.db.delete("Commera Cart", {"name": cart_name})
		frappe.delete_doc("Style Attribute Variant", variant, force=True, ignore_permissions=True)
		frappe.delete_doc("Item Price", item_price, force=True, ignore_permissions=True)
		frappe.delete_doc("Item", item, force=True, ignore_permissions=True)
		frappe.db.set_single_value("Commera Settings", saved_settings)
		frappe.clear_document_cache("Commera Settings", "Commera Settings")
		frappe.delete_doc("Customer", customer, force=True, ignore_permissions=True)
		frappe.delete_doc("Price List", wholesale_list, force=True, ignore_permissions=True)
		for contact in frappe.get_all("Contact", filters={"user": buyer}, pluck="name"):
			frappe.delete_doc("Contact", contact, force=True, ignore_permissions=True)
		frappe.delete_doc("User", buyer, force=True, ignore_permissions=True)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
