"""Shopper, merchant, and URL text reaches storefront and print HTML escaped, never as markup."""

import json
import re
from unittest.mock import patch

import frappe
import html5lib
from frappe.tests import IntegrationTestCase
from frappe.utils.jinja import get_jenv

import commera.sdk
from commera.api.admin.theme import activate_theme
from commera.sdk import account
from commera.sdk.catalog import get_product, get_product_content
from commera.shop_themes.tests import test_commera_standard_catalog
from commera.shop_themes.theme_resolver import get_theme_environment, load_page_controller
from commera.tests.test_legacy_title_readers import render_page
from commera.tests.test_product_details import ProductDetailPriceTestCase
from commera.www import footer_editor_preview

PAYLOAD = "<img src=x onerror=alert(1)>"
ESCAPED_PAYLOAD = "&lt;img src=x onerror=alert(1)&gt;"
APOSTROPHE_TITLE = f'Men\'s "Test" {PAYLOAD}'
SHOP_TEXT = f"Ben & Jerry's {PAYLOAD}"
ESCAPED_SHOP_TEXT = f"Ben &amp; Jerry&#39;s {ESCAPED_PAYLOAD}"
STARTER_DIR = test_commera_standard_catalog.STARTER_DIR
ORDER_TEMPLATE = "pages/account/orders/detail.html"
ORDER_LIST_TEMPLATE = "pages/account/orders/index.html"
QUOTE_TEMPLATE = "pages/account/quotes/detail.html"
QUOTE_LIST_TEMPLATE = "pages/account/quotes/index.html"
CHECKOUT_TEMPLATE = "pages/cart/checkout.html"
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


class TestAccountListsEscaping(StandardThemeTestCase):
	def test_the_order_list_escapes_product_names_and_hold_reasons(self):
		order = {
			"name": "SAL-ORD-ESC-1",
			"short_id": "#0001",
			"currency": "SAR",
			"placed_on": "2026-04-01",
			"badge": {"key": "on_hold", "label": "On hold"},
			"next_step": f"Action needed · {SHOP_TEXT}",
			"hold_reason": f"Reason {SHOP_TEXT}",
			"is_urgent": True,
			"item_count_label": "1 item",
			"product_summary": {
				"primary_title": f"Shirt \u2014 {SHOP_TEXT}",
				"extra_count": 0,
				"thumbnails": [],
				"is_gift_card": False,
			},
			"total_amount": 10.0,
			"is_closed_total": False,
		}
		view = {
			"orders": [order],
			"total": 1,
			"all_total": 1,
			"page": 1,
			"page_size": 10,
			"page_count": 1,
			"filter": "all",
			"counts": {"all": 1, "attention": 1, "active": 0, "completed": 0, "closed": 0},
			"attention_orders": [order],
		}

		html = self.render_list(
			ORDER_LIST_TEMPLATE, "/en/account/orders", "build_order_list_view", frappe._dict(view)
		)

		self.assert_no_payload(html)
		self.assertIn(f"Shirt\u00a0\u2014 {ESCAPED_SHOP_TEXT}", html)
		self.assertIn(f"Action needed · {ESCAPED_SHOP_TEXT}", html)
		self.assertIn(f"Reason {ESCAPED_SHOP_TEXT}", html)

	def test_the_quote_list_escapes_product_names(self):
		quote = {
			"name": "QTN-ESC-1",
			"display_id": "Q-0001",
			"status": "Quoted",
			"date": "2026-04-01",
			"valid_till": None,
			"po_no": None,
			"first_item_title": f"Widget {SHOP_TEXT}",
			"first_item_image": None,
			"item_count": 1,
			"unit_count": 1,
			"currency": "SAR",
			"grand_total": 10.0,
		}
		page = {
			"quotes": [frappe._dict(quote)],
			"total": 1,
			"all_total": 1,
			"page": 1,
			"page_size": 20,
			"counts": {"all": 1, "quoted": 1, "requested": 0, "accepted": 0, "closed": 0},
			"ready_quotes": [],
			"filter": "all",
		}

		html = self.render_list(QUOTE_LIST_TEMPLATE, "/en/account/quotes", "list_buyer_quotes", page)

		self.assert_no_payload(html)
		self.assertIn(f"Widget {ESCAPED_SHOP_TEXT}", html)

	def render_list(self, template, path, loader, view):
		controller = load_page_controller([STARTER_DIR], template)
		with patch.object(controller, loader, return_value=view):
			status, html = self.render(template, path)
		self.assertEqual(status, 200)
		return html


class TestPickupLocationEscaping(StandardThemeTestCase):
	def test_a_pickup_store_name_and_address_are_escaped(self):
		location = {
			"id": f"Store {SHOP_TEXT}",
			"title": f"Title {SHOP_TEXT}",
			"address_line1": f"Street {SHOP_TEXT}",
			"address_line2": None,
			"city": "Riyadh",
			"state": None,
			"pincode": None,
			"directions_url": None,
		}
		with patch("commera.sdk.checkout.list_pickup_locations", return_value=[location]):
			status, html = self.render(CHECKOUT_TEMPLATE, "/en/cart/checkout")

		self.assertEqual(status, 200)
		self.assert_no_payload(html)
		self.assertIn(f'name="pickup_location" value="Store {ESCAPED_SHOP_TEXT}"', html)
		self.assertIn(f"Title {ESCAPED_SHOP_TEXT}", html)
		self.assertIn(f"Street {ESCAPED_SHOP_TEXT}, Riyadh", html)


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

	def test_a_product_card_escapes_the_brand_title_photo_and_unit(self):
		product = {
			"handle": "shirt",
			"title": f"Title {SHOP_TEXT}",
			"vendor": f"Brand {SHOP_TEXT}",
			"image": "/files/shirt.jpg",
			"hover_image": 'https://cdn.example.com/a.jpg?a=1&b=2"onerror="alert(1)',
			"price": 10.0,
			"compare_at_price": None,
			"price_varies": False,
			"unit": f"Kg {SHOP_TEXT}",
			"currency": "SAR",
			"available": True,
			"is_gift_card": False,
		}

		html = self.environment.from_string(
			'{% from "components/macros/product_card.html" import product_card with context %}{{ product_card(product) }}'
		).render(product=product, theme=frappe._dict(show_vendor=1), commera=commera.sdk)

		self.assertNotIn("<img src=x", html.lower())
		self.assertNotIn('"onerror=', html)
		for text in ("Title", "Brand", "per Kg"):
			with self.subTest(text):
				self.assertIn(f"{text} {ESCAPED_SHOP_TEXT}", html)
		self.assertIn('src="https://cdn.example.com/a.jpg?a=1&amp;b=2&#34;onerror=', html)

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

	def test_totals_and_tax_text_are_escaped(self):
		html = (
			get_jenv()
			.from_string(
				'{% import "templates/print/macros.html" as ui %}'
				"{{ ui.order_totals(totals, money) }}"
				"{{ ui.line_items_table(lines, money, 'Qty', 'Amount') }}"
				"{{ ui.tax_breakdown(doc, money, 'Taxes') }}"
				"{{ ui.invoice_totals(doc, money, 'Total', 'Total tax') }}"
			)
			.render(
				money=str,
				lines=[
					frappe._dict(item_name="Shirt", item_code="SKU", gst_hsn_code=f"HSN {SHOP_TEXT}", qty=1)
				],
				totals=frappe._dict(
					discounts=[],
					charges=[],
					included_taxes=[frappe._dict(label=f"Tax {SHOP_TEXT}", amount=1)],
					payment_breakdown=self.make_payment_breakdown("Order"),
				),
				doc=frappe._dict(
					discounts=[],
					charges=[],
					in_words=f"Words {SHOP_TEXT}",
					taxes_included=True,
					total_taxes=1,
					taxes=[frappe._dict(label=f"Tax line {SHOP_TEXT}", amount=1, taxable_value=10)],
					hsn_breakup=[],
					payment_breakdown=self.make_payment_breakdown("Invoice"),
				),
			)
		)

		self.assertNotIn("<img src=x", html.lower())
		for text in ("Tax", "HSN", "Words", "Tax line", "Order card", "Order gateway", "Invoice card"):
			with self.subTest(text):
				self.assertIn(f"{text} {ESCAPED_SHOP_TEXT}", html)

	def make_payment_breakdown(self, prefix):
		return frappe._dict(
			has_gift_cards=True,
			gift_cards=[frappe._dict(label=f"{prefix} card {SHOP_TEXT}", amount=1)],
			gateway_payments=[frappe._dict(label=f"{prefix} gateway {SHOP_TEXT}", amount=1)],
			remaining_due=0,
		)


class TestClassicMacrosEscaping(IntegrationTestCase):
	def test_an_order_line_escapes_its_photo_brand_and_size(self):
		html = self.render_macro(
			"user_dashboard_product.html",
			"dashboard_product",
			"(photo, brand, 'Shirt', 10, delivery_date=date, size=size, currency='SAR')",
			photo='/x.jpg"onerror="alert(1)',
			brand=f"Brand {SHOP_TEXT}",
			size=f"Size {SHOP_TEXT}",
			date=f"Date {SHOP_TEXT}",
		)

		self.assertNotIn("<img src=x", html.lower())
		self.assertNotIn('"onerror=', html)
		for text in ("Brand", "Size", "Date"):
			with self.subTest(text):
				self.assertIn(f"{text} {ESCAPED_SHOP_TEXT}", html)

	def test_the_return_form_keeps_item_codes_and_reasons_whole(self):
		item_code = f"ITEM-{SHOP_TEXT}"
		reason = f"Reason {SHOP_TEXT}"
		html = self.render_macro(
			"return_button.html",
			"return_button",
			"(order_id=order_id, delivery_status='Delivered', items=items, return_reasons=reasons, currency='SAR')",
			order_id="ORD-1'",
			items=[{"item_code": item_code, "item_name": "Shirt", "price": 10, "is_free_item": 0}],
			reasons=[{"display_name": reason}],
		)

		self.assertNotIn("<img src=x", html.lower())
		[checkbox] = attribute_values(html, "input", ":value")
		self.assertEqual(json.loads(checkbox), item_code)
		[disabled] = attribute_values(html, "input", ":disabled")
		self.assertEqual(
			disabled, "returned_items.includes({0}) || returned_items_in_draft.includes({0})".format(checkbox)
		)
		self.assertIn('return_items("ORD-1\\u0027", ', attribute_values(html, "button", "x-on:click")[-1])
		for name in ("comment", "reason"):
			self.assertIn(f'x-ref="ITEM-{ESCAPED_SHOP_TEXT}_return_{name}"', html)
		self.assertIn(f'<option value="Reason {ESCAPED_SHOP_TEXT}">Reason {ESCAPED_SHOP_TEXT}</option>', html)

	def test_the_address_combo_box_holds_its_options_as_data(self):
		options = [{"name": "ADDR-1", "display": SHOP_TEXT, "title": 'The "Shop"', "phone": None}]
		html = self.render_macro(
			"search_combo_box.html", "combo_box", "(options=options, id='billing')", options=options
		)

		self.assertNotIn("<img src=x", html.lower())
		[data] = attribute_values(html, "div", "x-data")
		parsed, _end = json.JSONDecoder().raw_decode(data.split("allOptions: ", 1)[1])
		self.assertEqual(parsed, options)
		self.assertIn("handleKeydownOnOptions", data)

	def test_the_checkout_lines_escape_the_photo_brand_and_size(self):
		item = frappe._dict(
			image='/x.jpg"onerror="alert(1)',
			brand=f"Brand {SHOP_TEXT}",
			size=f"Size {SHOP_TEXT}",
			title="Shirt",
			qty=1,
			rate=10,
			price_list_rate=10,
		)
		html = (
			get_jenv()
			.get_template("templates/components/checkout_product_details.html")
			.render(
				items=[item],
				cart_quotation=frappe._dict(currency="SAR"),
				checkout_summary=frappe._dict(items_total=10),
				cod_charge_applicable_below=0,
				cart_payable_total=10,
			)
		)

		self.assertNotIn("<img src=x", html.lower())
		self.assertNotIn('"onerror=', html)
		self.assertIn(f"Brand {ESCAPED_SHOP_TEXT}", html)
		self.assertIn(f"Size {ESCAPED_SHOP_TEXT}", html)

	def test_the_filter_panel_keeps_a_brand_with_an_apostrophe(self):
		filters = {"sizes": [], "brands": [{"value": SHOP_TEXT, "count": None}]}
		source = (
			get_jenv()
			.get_template("templates/components/product_filter.html")
			.render(
				filters=filters,
				selected_filters={},
				price_range=frappe._dict(min_price=0, max_price=10),
				swatches={},
			)
		)

		self.assertNotIn("<img src=x", source.lower())
		data = attribute_values(source, "div", "x-data")[0]
		parsed, _end = json.JSONDecoder().raw_decode(data.split("filters: ", 1)[1])
		self.assertEqual(list(parsed.items()), list(filters.items()))

	def render_macro(self, file, name, call, **values):
		return (
			get_jenv()
			.from_string(
				f'{{% from "templates/macros/{file}" import {name} with context %}}{{{{ {name}{call} }}}}'
			)
			.render(**values)
		)


class TestClassicFooterEscaping(IntegrationTestCase):
	def test_contact_details_and_logo_are_escaped_and_social_links_must_be_web_links(self):
		settings = frappe._dict(
			footer_logo='/logo.png"onerror="alert(1)',
			contact_phone=f"Phone {SHOP_TEXT}",
			contact_email=f"Email {SHOP_TEXT}",
			working_hours=f"Hours {SHOP_TEXT}",
			newsletter_description=f"News {SHOP_TEXT}",
			facebook_url="javascript:alert(1)",
			twitter_url="https://x.example/shop?a=1&b=2",
			instagram_url=' JaVaScRiPt:alert("2")',
			tiktok_url='https://tiktok.example/"><b>x',
		)

		html = get_jenv().get_template("templates/includes/footer.html").render(preview_settings=settings)

		self.assertNotIn("<img src=x", html.lower())
		self.assertNotIn("javascript:", html.lower())
		self.assertNotIn('"onerror=', html)
		self.assertNotIn("<b>x", html)
		for text in ("Phone", "Email", "Hours", "News"):
			with self.subTest(text):
				self.assertIn(f"{text} {ESCAPED_SHOP_TEXT}", html)
		self.assertIn('href="https://x.example/shop?a=1&amp;b=2"', html)

	def test_the_footer_preview_shows_an_ampersand_once(self):
		self.addCleanup(setattr, frappe.local, "form_dict", frappe.local.form_dict)
		frappe.local.form_dict = frappe._dict(
			lang="en", contact_phone="Ben & Jerry's", facebook_url="https://fb.example/?a=1&b=2"
		)
		context = frappe._dict()
		with patch("commera.www.footer_editor_preview.render_chrome_preview", return_value=None):
			footer_editor_preview.get_context(context)

		self.assertIn("Ben &amp; Jerry&#39;s", context.rendered_html)
		self.assertIn('href="https://fb.example/?a=1&amp;b=2"', context.rendered_html)
		self.assertNotIn("&amp;amp;", context.rendered_html)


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
		activate_theme("Shop Base Theme")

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

	def test_the_standard_product_page_and_listing_escape_catalog_names(self):
		activate_theme("Commera Standard")
		frappe.db.set_single_value("Commera Standard Settings", "show_vendor", 1)
		values = {"display_name": f"Title {SHOP_TEXT}", "attribute_value": f"Colour {SHOP_TEXT}"}
		frappe.db.set_value("Style Attribute Variant", self.product.name, values)
		frappe.db.set_value(
			"Item", self.item_code, {"brand": f"Brand {SHOP_TEXT}", "stock_uom": f"Kg {SHOP_TEXT}"}
		)
		frappe.db.set_value("Color Size Item", self.product.sizes[0].name, "size", f"Size {SHOP_TEXT}")
		frappe.clear_cache()

		product_page = render_page(self, f"/products/{self.route}")
		listing = render_page(self, "/products")

		for name, html in (("product page", product_page), ("listing", listing)):
			with self.subTest(name):
				self.assertNotIn("<img src=x", html.lower())
				self.assertNotIn("&amp;amp;", html)
		for text in ("Title", "Brand", "Size"):
			with self.subTest(text):
				self.assertIn(f"<bdi>{text} {ESCAPED_SHOP_TEXT}</bdi>", product_page)
		self.assertIn(f"Title {ESCAPED_SHOP_TEXT}", listing)
		self.assertIn(f"<bdi>Brand {ESCAPED_SHOP_TEXT}</bdi></span>", listing)

	def test_the_classic_listing_keeps_every_brand_in_its_filter_data(self):
		activate_theme("Shop Base Theme")

		html = render_page(self, "/products")

		self.assertNotIn("<img src=x", html.lower())
		panels = [data for data in attribute_values(html, "div", "x-data") if "filters: " in data]
		self.assertTrue(panels)
		for data in panels:
			filters, _end = json.JSONDecoder().raw_decode(data.split("filters: ", 1)[1])
			self.assertIn(APOSTROPHE_TITLE, json.dumps(filters, ensure_ascii=False).replace('\\"', '"'))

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
