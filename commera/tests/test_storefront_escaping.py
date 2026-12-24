"""Shopper, merchant, and URL text reaches storefront and print HTML escaped, never as markup."""

import re
from unittest.mock import patch

import frappe
import html5lib
from frappe.tests import IntegrationTestCase
from frappe.utils.jinja import get_jenv

from commera.api.admin.theme import activate_theme
from commera.sdk import account
from commera.sdk.catalog import get_product, get_product_content
from commera.shop_themes.tests import test_commera_standard_catalog
from commera.shop_themes.theme_resolver import get_theme_environment, load_page_controller
from commera.tests.test_legacy_title_readers import render_page
from commera.tests.test_product_details import ProductDetailPriceTestCase

PAYLOAD = "<img src=x onerror=alert(1)>"
ESCAPED_PAYLOAD = "&lt;img src=x onerror=alert(1)&gt;"
APOSTROPHE_TITLE = f'Men\'s "Test" {PAYLOAD}'
STARTER_DIR = test_commera_standard_catalog.STARTER_DIR
ORDER_TEMPLATE = "pages/account/orders/detail.html"
QUOTE_TEMPLATE = "pages/account/quotes/detail.html"
APPLY_TEMPLATE = "pages/b2b/apply.html"


class StandardThemeTestCase(IntegrationTestCase):
	setUp = test_commera_standard_catalog.IntegrationTestCommeraStandardCatalog.setUp
	restore_locals = test_commera_standard_catalog.IntegrationTestCommeraStandardCatalog.restore_locals
	render = test_commera_standard_catalog.IntegrationTestCommeraStandardCatalog.render

	def assert_no_payload(self, html):
		self.assertNotIn("<img src=x", html.lower())
		self.assertNotIn("<script>alert", html.lower())


class TestReflectedSearch(StandardThemeTestCase):
	def test_a_search_query_cannot_break_out_of_the_heading_or_the_search_fields(self):
		query = f'zzqq"><script>alert(1)</script>{PAYLOAD}'

		status, html = self.render("pages/products/list.html", "/en/products", search=query)

		self.assertEqual(status, 200)
		self.assert_no_payload(html)
		self.assertIn("Nothing matches your search.", html)
		self.assertIn('value="zzqq&#34;&gt;&lt;script&gt;', html)

	def test_the_product_grid_keeps_the_query_in_its_hidden_field_escaped(self):
		query = f'zzqq"{PAYLOAD}'

		# A selected size adds a chip, so the grid and its filter form render with no results.
		status, html = self.render("pages/products/list.html", "/en/products", search=query, sizes="M")

		self.assertEqual(status, 200)
		self.assert_no_payload(html)
		self.assertIn(f'name="search" value="zzqq&#34;{ESCAPED_PAYLOAD}"', html)


class TestOrderDetailEscaping(StandardThemeTestCase):
	def test_shopper_courier_and_item_text_is_escaped(self):
		html = self.render_order(make_order_view())

		self.assert_no_payload(html)
		for text in ("Recipient", "Line 1", "Riyadh", "Courier", "TRK", "Shirt", "Scanned", "Hub", "Card"):
			with self.subTest(text):
				self.assertIn(f"{text} {ESCAPED_PAYLOAD}", html)
		self.assertIn(f"Men&#39;s &#34;Test&#34; {ESCAPED_PAYLOAD}", html)

	def render_order(self, view):
		controller = load_page_controller([STARTER_DIR], ORDER_TEMPLATE)
		with patch.object(controller, "build_order_detail_view", return_value=view):
			status, html = self.render(
				ORDER_TEMPLATE, "/en/account/orders/detail", order_id=view["order"]["name"]
			)
		self.assertEqual(status, 200)
		return html


class TestQuoteDetailEscaping(StandardThemeTestCase):
	def test_notes_addresses_po_number_and_items_are_escaped(self):
		html = self.render_quote(make_quote_detail())

		self.assert_no_payload(html)
		for text in (
			"Buyer note",
			"Merchant note",
			"PO",
			"Ship line",
			"Bill line",
			"Widget",
			"Colour",
			"Red",
		):
			with self.subTest(text):
				self.assertIn(f"{text} {ESCAPED_PAYLOAD}", html)

	def test_quote_status_pill_and_po_number_macros_escape_their_text(self):
		environment = get_theme_environment(get_jenv(), [STARTER_DIR])
		html = environment.from_string(
			'{% from "components/macros/quote_status.html" import format_po, quote_status %}'
			"{{ quote_status(status) }}|{{ format_po(po) }}|{{ format_po(prefixed) }}"
		).render(status=f"Odd {PAYLOAD}", po=f"1 {PAYLOAD}", prefixed=f"PO-1 {PAYLOAD}")

		self.assert_no_payload(html)
		self.assertIn(f"Odd {ESCAPED_PAYLOAD}", html)
		self.assertIn(f"PO 1 {ESCAPED_PAYLOAD}", html)
		self.assertIn(f"PO-1 {ESCAPED_PAYLOAD}", html)

	def render_quote(self, detail):
		controller = load_page_controller([STARTER_DIR], QUOTE_TEMPLATE)
		with (
			patch.object(controller, "load_buyer_quote", return_value=(None, None)),
			patch.object(controller, "format_quote_detail", return_value=detail),
		):
			status, html = self.render(QUOTE_TEMPLATE, "/en/account/quotes/detail", id=detail["name"])
		self.assertEqual(status, 200)
		return html


class TestWholesaleApplyEscaping(StandardThemeTestCase):
	def test_the_applicant_name_and_email_are_escaped(self):
		controller = load_page_controller([STARTER_DIR], APPLY_TEMPLATE)
		b2b = frappe._dict(enabled=True, is_approved_buyer=False, b2b_status="Not Applied")
		profile = {"full_name": f"Applicant {PAYLOAD}", "email": f"a{PAYLOAD}@example.com"}
		with (
			patch.object(controller, "get_b2b_context", return_value=b2b),
			patch.object(account, "get_profile", return_value=profile),
		):
			status, html = self.render(APPLY_TEMPLATE, "/en/b2b/apply")

		self.assertEqual(status, 200)
		self.assert_no_payload(html)
		self.assertIn(f"Applicant {ESCAPED_PAYLOAD}", html)
		self.assertIn(f"a{ESCAPED_PAYLOAD}@example.com", html)


class TestThemeMacrosEscaping(IntegrationTestCase):
	def setUp(self):
		self.environment = get_theme_environment(get_jenv(), [STARTER_DIR])

	def test_a_saved_checkout_address_is_escaped(self):
		address = frappe._dict(
			name="ADDR-1",
			recipient_name="Recipient",
			address_line1=f"Line 1 {PAYLOAD}",
			address_line2="",
			city=f"City {PAYLOAD}",
			state="",
			pincode="",
			country="Saudi Arabia",
			address_type="Shipping",
		)
		html = self.environment.from_string(
			'{% from "components/macros/address_picker.html" import address_picker %}'
			'{{ address_picker("shipping", [], [address]) }}'
		).render(address=address)

		self.assertNotIn("<img src=x", html.lower())
		self.assertIn(f"Line 1 {ESCAPED_PAYLOAD}, City {ESCAPED_PAYLOAD}, Saudi Arabia", html)

	def test_the_footer_only_links_web_urls_and_escapes_them(self):
		theme = frappe._dict(
			instagram_url="javascript:alert(1)",
			facebook_url=" JaVaScRiPt:alert(2)",
			x_url='https://x.example/shop?a="><b>x',
			pinterest_url="data:text/html,<script>alert(3)</script>",
			youtube_url="http://youtube.example/shop",
		)
		section = frappe._dict(
			settings=frappe._dict(copyright="Shop"),
			blocks=[
				frappe._dict(type="social", settings=frappe._dict(heading="Follow"), editor_attributes="")
			],
		)
		html = self.environment.get_template("theme://sections/footer.html").render(
			section=section, theme=theme, shop_name="Shop", commera=frappe._dict()
		)

		self.assertNotIn("javascript:", html.lower())
		self.assertNotIn("data:text", html)
		self.assertNotIn("<b>x", html)
		self.assertIn('href="https://x.example/shop?a=&#34;&gt;&lt;b&gt;x"', html)
		self.assertIn('href="http://youtube.example/shop"', html)
		self.assertEqual(len(re.findall(r'target="_blank" rel="noopener"', html)), 2)


class TestPrintMacrosEscaping(IntegrationTestCase):
	def test_hero_and_masthead_escape_every_text(self):
		html = (
			get_jenv()
			.from_string(
				'{% import "templates/print/macros.html" as ui %}'
				"{{ ui.masthead(brand, kind, when) }}"
				"{{ ui.hero(heading, lines, number_label, number, label=label) }}"
				"{{ ui.seller_hero(brand, number_label, number) }}"
			)
			.render(
				brand=frappe._dict(
					name=f"Brand {PAYLOAD}",
					legal_name=f"Legal {PAYLOAD}",
					initial="<",
					address=f"Seller street {PAYLOAD}",
					tax_id=f"TAX {PAYLOAD}",
					tax_id_label="VAT",
				),
				kind=f"Kind {PAYLOAD}",
				when=f"When {PAYLOAD}",
				heading=f"Thanks, Customer {PAYLOAD}. Your order is in.",
				lines=[f"Line {PAYLOAD}", None],
				number_label=f"Label {PAYLOAD}",
				number=f"Number {PAYLOAD}",
				label=f"Caption {PAYLOAD}",
			)
		)

		self.assertNotIn("<img src=x", html.lower())
		for text in ("Brand", "Legal", "Seller street", "Kind", "When", "Line", "Label", "Number", "Caption"):
			with self.subTest(text):
				self.assertIn(f"{text} {ESCAPED_PAYLOAD}", html)
		self.assertIn(f"<h1>Thanks, Customer {ESCAPED_PAYLOAD}. Your order is in.</h1>", html)
		self.assertIn('<span class="mark">&lt;</span>', html)

	def test_product_cells_escape_item_names_and_codes(self):
		row = frappe._dict(item_name=f"Shirt {PAYLOAD}", item_code=f"SKU {PAYLOAD}", variant=f"Red {PAYLOAD}")
		html = (
			get_jenv()
			.from_string('{% import "templates/print/macros.html" as ui %}{{ ui.product_cell(row) }}')
			.render(row=row)
		)

		self.assertNotIn("<img src=x", html.lower())
		for text in ("Shirt", "SKU", "Red"):
			self.assertIn(f"{text} {ESCAPED_PAYLOAD}", html)


class TestClassicProductCardEscaping(IntegrationTestCase):
	def test_an_apostrophe_in_the_card_data_keeps_the_wishlist_attribute_whole(self):
		product = {"name": "SAV-1", "display_name": APOSTROPHE_TITLE, "brand": "Men's"}
		html = (
			get_jenv()
			.from_string(
				'{% from "templates/macros/item_card.html" import item_card %}'
				"{{ item_card(image, brand, title, 10, product_obj=product, attribute_value=colour) }}"
			)
			.render(
				image='/x.jpg"onerror="alert(1)',
				brand=APOSTROPHE_TITLE,
				title=APOSTROPHE_TITLE,
				product=product,
				colour=f"Red {PAYLOAD}",
			)
		)

		self.assertNotIn("<img src=x", html.lower())
		self.assertNotIn('"onerror=', html)
		# The card title-cases the brand and the name.
		self.assertIn("Men&#39;s &#34;test&#34; &lt;Img Src=x Onerror=alert(1)&gt;", html)
		attributes = [attribute_of(html, "button", "@click.prevent"), attribute_of(html, "div", "x-data")]
		for attribute in attributes:
			self.assertIn("\\u0027s", attribute)
			self.assertNotIn("<img", attribute)
		self.assertIn("$store.wishlist.add(", attributes[0])
		self.assertTrue(attributes[0].strip().endswith(")"))


class TestProductDescriptionAndClassicPage(ProductDetailPriceTestCase):
	def setUp(self):
		super().setUp()
		self.route = self.make_priced_variant("ESCAPE", default_rate=30)
		self.product = frappe.get_doc("Style Attribute Variant", {"route": self.route})
		self.item_code = self.product.item_style
		description = (
			'<p>Soft <b>linen</b>.</p><script>alert(1)</script><img src="/x.jpg" onerror="alert(2)">'
		)
		frappe.db.set_value("Item", self.item_code, {"description": description, "brand": APOSTROPHE_TITLE})
		frappe.db.set_value("Style Attribute Variant", self.product.name, "display_name", APOSTROPHE_TITLE)
		frappe.clear_document_cache("Item", self.item_code)
		frappe.local.request_cache.clear()

	def test_the_description_keeps_its_formatting_without_scripts_or_handlers(self):
		item = frappe.get_doc("Item", self.item_code)
		content = get_product_content(frappe.get_doc("Style Attribute Variant", self.product.name), item)

		self.assert_sanitized(content["description"])
		self.assert_sanitized(get_product(self.route)["description_html"])

	def test_the_classic_product_page_keeps_its_alpine_data_whole_and_escapes_the_brand(self):
		activate_theme("Shop Default Theme")

		html = render_page(self, f"/products/{self.route}")

		self.assertNotIn("<img src=x", html.lower())
		self.assertNotIn("<script>alert(1)", html)
		self.assertNotIn('onerror="alert(2)"', html)
		self.assertIn("<b>linen</b>", html)
		self.assertIn(f"Men&#39;s &#34;Test&#34; {ESCAPED_PAYLOAD}", html)
		data = next(
			value
			for value in attribute_values(html, "div", "x-data")
			if value.lstrip().startswith("{") and "product:" in value
		)
		self.assertIn("\\u0027s", data)
		self.assertNotIn("<img", data)
		# The whole object survives, so an apostrophe did not end the attribute early.
		self.assertIn("decrement()", data)

	def assert_sanitized(self, description):
		self.assertIn("<p>Soft <b>linen</b>.</p>", description)
		self.assertNotIn("<script", description)
		self.assertNotIn("onerror", description)


def attribute_values(html, tag, name):
	document = html5lib.parse(html, namespaceHTMLElements=False)
	return [element.get(name) for element in document.iter(tag) if element.get(name) is not None]


def attribute_of(html, tag, name):
	return attribute_values(html, tag, name)[0]


def make_order_view():
	address = {
		"address_line1": f"Line 1 {PAYLOAD}",
		"address_line2": "",
		"city": f"Riyadh {PAYLOAD}",
		"state": "",
		"pincode": "",
		"country": "Saudi Arabia",
		"phone": "",
	}
	line = {
		"item_code": "SKU-1",
		"title": f"Shirt {PAYLOAD}",
		"size": APOSTROPHE_TITLE,
		"image": None,
		"qty": 1,
		"rate": 10.0,
		"amount": 10.0,
	}
	package = {
		"no": 1,
		"title": "Package 1",
		"subtitle": "Shipped",
		"item_count_label": "1 item",
		"badge": {"key": "shipped", "label": "Shipped"},
		"status": "shipped",
		"tracking": {"courier": f"Courier {PAYLOAD}", "number": f"TRK {PAYLOAD}", "url": None},
		"events": [{"message": f"Scanned {PAYLOAD}", "time_label": "Today", "location": f"Hub {PAYLOAD}"}],
		"older_events": [],
		"lines": [line],
		"all_returned": False,
	}
	return {
		"order": {
			"name": "SAL-ORD-ESC-1",
			"currency": "SAR",
			"placed_on": "2026-04-01",
			"is_cancelled": False,
			"total": 10.0,
			"shipping": 0.0,
			"cod_charge": 0.0,
			"taxes": [],
			"plugin_fees": [],
			"rounded_total": 10.0,
			"rounding_adjustment": 0.0,
			"shipping_address": address,
			"email": "shopper@example.com",
		},
		"short_id": "#0001",
		"is_owner": True,
		"is_limited": False,
		"is_store_pickup": False,
		"pickup_store": None,
		"is_terminal": False,
		"badge": {"key": "shipped", "label": "Shipped"},
		"hero_headline": "On its way",
		"hero_subline": "",
		"stepper": [],
		"hold_alert": None,
		"hold_is_address": False,
		"packages": [package],
		"unfulfilled_items": [],
		"unfulfilled_count_label": "0 units",
		"cancelled_items": [],
		"cancelled_count_label": "0 units",
		"discount_rows": [],
		"total_amount": 10.0,
		"payment_summary": {
			"state_key": "paid",
			"label": "Paid",
			"method": f"Card {PAYLOAD}",
			"paid_amount": 10.0,
			"refunded_amount": 0.0,
			"net_paid": 10.0,
			"refunded_on_label": "",
			"cod_due_amount": 0.0,
			"is_not_charged": False,
		},
		"delivery_option": "Standard",
		"recipient_name": f"Recipient {PAYLOAD}",
		"invoice_url": None,
		"can_cancel": False,
		"cancel_notice": "",
		"can_return": False,
		"returnable_items": [],
		"has_return_tax_adjustment": False,
		"return_info": {
			"can_return": False,
			"return_by": None,
			"return_by_label": "",
			"reasons": [],
			"returned_items": [],
			"pending_items": [],
		},
		"support": {"email": None, "href": "/en/contact", "is_email": False},
		"cancelled_on_label": "",
	}


def make_quote_detail():
	return frappe._dict(
		name="QTN-ESC-1",
		display_id="Q-0001",
		status="Quoted",
		date="2026-04-01",
		valid_till=None,
		needed_by=None,
		po_no=f"PO {PAYLOAD}",
		require_po=False,
		currency="SAR",
		subtotal=10.0,
		shipping_charge=0.0,
		grand_total=10.0,
		savings=0,
		merchant_note=f"Merchant note {PAYLOAD}",
		buyer_note=f"Buyer note {PAYLOAD}",
		shipping_address=frappe._dict(name="ADDR-S", lines=[f"Ship line {PAYLOAD}"]),
		billing_address=frappe._dict(name="ADDR-B", lines=[f"Bill line {PAYLOAD}"]),
		summary={"taxes": [], "rounding_adjustment": 0},
		checkout={"payment_methods": [], "saved_addresses": []},
		items=[
			{
				"title": f"Widget {PAYLOAD}",
				"image": None,
				"qty": 1,
				"rate": 10.0,
				"list_rate": 0,
				"amount": 10.0,
				"attributes": {f"Colour {PAYLOAD}": f"Red {PAYLOAD}"},
			}
		],
		can_pay=False,
		can_decline=False,
	)


class TestThemeColorValidation(IntegrationTestCase):
	def setUp(self):
		self.settings = frappe.get_doc("Commera Settings")

	def test_a_saved_theme_color_must_be_a_hex_color(self):
		for value in ("red", "#12345", "#fff};body{display:none", "#fff</style><script>alert(1)</script>"):
			with self.subTest(value), self.assertRaises(frappe.ValidationError):
				self.settings.primary_color = value
				self.settings.validate_theme_colors()

	def test_short_long_and_alpha_hex_colors_are_accepted(self):
		for value in ("#fff", "#B91C1C", "#b91c1c80", None, ""):
			with self.subTest(value):
				self.settings.footer_bg_color = value
				self.settings.validate_theme_colors()

	def test_the_save_rejects_a_color_that_breaks_out_of_the_style_block(self):
		self.settings.accent_color = "#fff;}</style><script>alert(1)</script>"
		with self.assertRaises(frappe.ValidationError):
			self.settings.save(ignore_permissions=True)

	def test_theme_css_falls_back_to_the_default_for_an_invalid_stored_color(self):
		self.settings.primary_color = "#123456"
		self.settings.accent_color = "#fff;}</style><script>alert(1)</script>"
		self.settings.footer_text_color = "expression(alert(1))"

		css = self.settings.generate_theme_css()

		self.assertNotIn("<script>", css)
		self.assertNotIn("expression(", css)
		self.assertEqual(css.count("</style>"), 1)
		self.assertIn("--ls-primary: #123456;", css)
		self.assertIn("--ls-accent: #b91c1c;", css)
		self.assertIn("--ls-carousel-dot: #b91c1c;", css)
		self.assertIn("--ls-footer-text: #ffffff;", css)
