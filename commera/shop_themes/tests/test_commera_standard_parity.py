import json
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from commera.orders.pickup import get_pickup_stores
from commera.shop_themes.doctype.shop_theme.shop_theme import render_theme_context
from commera.shop_themes.tests import test_commera_standard_catalog
from commera.shop_themes.theme_resolver import load_page_controller
from commera.storefront import plugins as storefront_plugins

DETAIL_TEMPLATE = "pages/account/orders/detail.html"


class IntegrationTestCommeraStandardParity(IntegrationTestCase):
	setUp = test_commera_standard_catalog.IntegrationTestCommeraStandardCatalog.setUp
	restore_locals = test_commera_standard_catalog.IntegrationTestCommeraStandardCatalog.restore_locals
	render = test_commera_standard_catalog.IntegrationTestCommeraStandardCatalog.render

	def test_pdp_renders_analytics_hex_swatches_and_option_agnostic_warning(self):
		product = {
			"id": "ZZ-PARITY-PROD",
			"handle": "zz-parity-prod",
			"title": "ZZ Parity Phone",
			"vendor": "Commera",
			"color": "Midnight",
			"images": [],
			"currency": "SAR",
			"price": 199.0,
			"unit": None,
			"available": True,
			"selected_variant_id": "ZZ-SKU-128",
			"description_html": "<p>Test description</p>",
			"rating": {"average": 0, "count": 0},
			"collection": None,
			"seo": {"title": "ZZ Parity Phone", "custom_title": False, "description": "", "noindex": 0},
			"options": [
				{
					"name": "Color",
					"values": [
						{
							"name": "Midnight",
							"handle": "zz-parity-prod",
							"selected": True,
							"available": True,
							"swatch": {"color": "#111827", "image": None},
						},
						{
							"name": "Injected",
							"handle": "zz-parity-bad",
							"selected": False,
							"available": True,
							"swatch": {"color": "red; background:url(x)", "image": None},
						},
					],
				},
				{"name": "Storage", "values": [{"name": "128GB", "handle": None}]},
			],
			"variants": [
				{
					"id": "ZZ-SKU-128",
					"title": "128GB",
					"size": "128GB",
					"price": 199.0,
					"compare_at_price": None,
					"available": True,
					"quantity_available": 5,
				}
			],
		}
		with (
			patch("commera.sdk.catalog.get_product", return_value=product),
			patch("commera.sdk.wishlist.get_wishlist", return_value={"products": []}),
		):
			status, html = self.render(
				"pages/products/details.html", "/en/products/zz-parity-prod", route="zz-parity-prod"
			)

		self.assertEqual(status, 200)
		self.assertIn("ViewContent", html)
		self.assertIn("view_item", html)
		self.assertIn("window.lsAnalytics?.track", html)
		self.assertIn('style="background-color: #111827"', html)
		self.assertEqual(html.count('style="background-color:'), 1)
		self.assertIn("Choose Storage first.", html)

	def test_checkout_renders_plugin_banner_and_url_prefill(self):
		frappe.set_user("Guest")
		self.addCleanup(frappe.set_user, "Administrator")

		class FakeTemplate:
			def render(self, _ctx):
				return '<div class="zz-checkout-banner">Promo</div>'

		with (
			patch.object(
				storefront_plugins,
				"get_storefront_plugins",
				return_value={"css": [], "js": [], "blocks": {"checkout_banner": ["fake/banner.html"]}},
			),
			patch("frappe.get_template", return_value=FakeTemplate()),
		):
			status, html = self.render(
				"pages/cart/checkout.html",
				"/en/cart/checkout",
				**{
					"checkout[email]": "guest@example.com",
					"checkout[shipping_address][first_name]": "Layla",
					"checkout[shipping_address][address1]": "42 Palm St",
					"checkout[shipping_address][city]": "Riyadh",
					"checkout[shipping_address][zip]": "11564",
				},
			)

		self.assertEqual(status, 200)
		self.assertIn("zz-checkout-banner", html)
		self.assertIn('"email": "guest@example.com"', html)
		self.assertIn('"first_name": "Layla"', html)
		self.assertIn('"address_line1": "42 Palm St"', html)
		self.assertIn('"pincode": "11564"', html)

	def test_shop_web_page_includes_og_image_and_breadcrumbs_json_ld(self):
		page = {
			"handle": "about-us",
			"title": "About Us",
			"body_html": "<p>Our story</p>",
			"seo": {"title": "About Us", "custom_title": False, "description": "About page", "noindex": 0},
			"updated_at": "2026-01-01",
		}
		real_get_value = frappe.db.get_value

		def stub_og_image(doctype, *args, **kwargs):
			if doctype == "Shop Web Page":
				return "/files/about-og.jpg"
			return real_get_value(doctype, *args, **kwargs)

		with (
			patch("commera.sdk.shop.get_page", return_value=page),
			patch("frappe.db.get_value", side_effect=stub_og_image),
		):
			status, html = self.render("pages/shop_web_page.html", "/en/about-us", route="about-us")

		self.assertEqual(status, 200)
		self.assertIn("/files/about-og.jpg", html)
		self.assertIn("BreadcrumbList", html)
		self.assertIn('aria-label="Breadcrumb"', html)
		self.assertIn("About Us", html)

	def test_confirmation_supports_owned_order_id_shipping_discounts_and_escape_hatches(self):
		owned_order = {
			"name": "SAL-ORD-2026-0001",
			"currency": "SAR",
			"total": 100.0,
			"shipping": 0.0,
			"plugin_fees": [],
			"taxes": [],
			"cod_charge": 0.0,
			"rounding_adjustment": 0.0,
			"payment_mode": "Card",
			"rounded_total": 90.0,
			"grand_total": 90.0,
			"discounts": [
				{"discount_class": "Order", "code": "SAVE10", "amount": 10.0},
				{"discount_class": "Shipping", "code": "FREESHIP", "amount": 15.0},
			],
			"items": [
				{
					"line_id": "row-1",
					"image": None,
					"title": "Linen Shirt",
					"size": "M",
					"qty": 1,
					"amount": 100.0,
				}
			],
		}
		with (
			patch("commera.orders.access.get_order_access", return_value="owner"),
			patch("commera.sdk.account.get_order", return_value=owned_order),
		):
			status, html = self.render(
				"pages/account/orders/confirmation.html",
				"/en/account/orders/confirmation",
				order_id="SAL-ORD-2026-0001",
			)

		self.assertEqual(status, 200)
		self.assertIn("SAL-ORD-2026-0001", html)
		self.assertIn("FREESHIP", html)
		self.assertIn("Shipping discount", html)
		self.assertIn("Check again", html)
		self.assertIn("Try again", html)
		self.assertIn("My orders", html)

		frappe.set_user("Guest")
		self.addCleanup(frappe.set_user, "Administrator")
		status, guest_html = self.render(
			"pages/account/orders/confirmation.html",
			"/en/account/orders/confirmation",
			order_id="SAL-ORD-2026-0001",
		)
		self.assertEqual(status, 200)
		self.assertNotIn("SAL-ORD-2026-0001", guest_html)
		self.assertIn("Sign in", guest_html)
		self.assertIn("Track your order", guest_html)

	def test_pickup_store_shows_only_an_enabled_shop_address(self):
		warehouse, warehouse_name = frappe.db.get_value(
			"Warehouse", {"is_group": 0}, ["name", "warehouse_name"]
		)
		address = frappe.get_doc(
			{
				"doctype": "Address",
				"address_title": "ZZ Pickup Counter",
				"address_type": "Shop",
				"address_line1": "1 ZZ Street",
				"city": "Pune",
				"state": "Maharashtra",
				"pincode": "411001",
				"country": "India",
				"links": [{"link_doctype": "Warehouse", "link_name": warehouse}],
			}
		).insert(ignore_permissions=True)
		self.assertEqual(get_pickup_stores([warehouse])[warehouse]["address_line1"], "1 ZZ Street")

		for values in ({"disabled": 1}, {"disabled": 0, "address_type": "Billing"}):
			with self.subTest(values):
				address.db_set(values)
				store = get_pickup_stores([warehouse])[warehouse]
				self.assertEqual((store["title"], store["address_line1"]), (warehouse_name, ""))

	def test_order_detail_renders_pickup_store_and_return_comment_input(self):
		view = {
			"order": {
				"name": "SAL-ORD-PICKUP-1",
				"currency": "SAR",
				"placed_on": "2026-04-01",
				"is_cancelled": False,
				"total": 100.0,
				"shipping": 0.0,
				"cod_charge": 0.0,
				"taxes": [],
				"plugin_fees": [],
				"rounded_total": 100.0,
				"rounding_adjustment": 0.0,
				"shipping_address": None,
				"email": "pickup@example.com",
			},
			"short_id": "#0001",
			"is_owner": True,
			"is_limited": False,
			"is_store_pickup": True,
			"pickup_store": {
				"title": "Flagship Riyadh",
				"address_line1": "Olaya St",
				"address_line2": "",
				"city": "Riyadh",
				"state": "",
				"pincode": "11564",
				"country": "Saudi Arabia",
				"phone": "+966 500000000",
				"directions_url": "https://maps.example.com/riyadh",
			},
			"is_terminal": False,
			"badge": {"key": "delivered", "label": "Delivered"},
			"hero_headline": "Your order has been delivered",
			"hero_subline": "",
			"stepper": [],
			"hold_alert": None,
			"hold_is_address": False,
			"packages": [],
			"unfulfilled_items": [],
			"unfulfilled_count_label": "0 units",
			"cancelled_items": [],
			"cancelled_count_label": "0 units",
			"discount_rows": [],
			"total_amount": 100.0,
			"payment_summary": {
				"state_key": "paid",
				"label": "Paid",
				"method": "Card",
				"paid_amount": 100.0,
				"refunded_amount": 0.0,
				"net_paid": 100.0,
				"refunded_on_label": "",
				"cod_due_amount": 0.0,
				"is_not_charged": False,
			},
			"delivery_option": None,
			"recipient_name": None,
			"invoice_url": None,
			"can_cancel": False,
			"cancel_notice": "",
			"can_return": True,
			"returnable_items": [
				{
					"item_code": "SKU-1",
					"title": "Linen Shirt",
					"size": "M",
					"image": None,
					"max_qty": 1,
					"rate": 100.0,
					"refund_per_unit": 100.0,
				}
			],
			"has_return_tax_adjustment": False,
			"return_info": {
				"can_return": True,
				"return_by": None,
				"return_by_label": "",
				"reasons": [{"name": "Size", "label": "Wrong size"}],
				"returned_items": [],
				"pending_items": [],
			},
			"support": {"email": None, "href": "/en/contact", "is_email": False},
			"cancelled_on_label": "",
		}
		# The controller keeps the function it imported, so patching order_detail misses a loaded one.
		controller = load_page_controller([test_commera_standard_catalog.STARTER_DIR], DETAIL_TEMPLATE)
		with patch.object(controller, "build_order_detail_view", return_value=view):
			status, html = self.render(
				DETAIL_TEMPLATE,
				"/en/account/orders/detail",
				order_id="SAL-ORD-PICKUP-1",
			)

		self.assertEqual(status, 200)
		self.assertIn("Pickup from", html)
		self.assertNotIn("Delivery address", html)
		self.assertIn("Flagship Riyadh", html)
		self.assertIn("Olaya St", html)
		self.assertIn("+966 500000000", html)
		self.assertIn("https://maps.example.com/riyadh", html)
		self.assertIn('x-model="comments[item.item_code]"', html)
		self.assertIn("Add a note (optional)", html)
		# Verify JSON config parses cleanly.
		self.assertIn(json.dumps("SAL-ORD-PICKUP-1"), html)

	def test_the_homepage_reads_products_only_for_a_shown_product_list(self):
		controller = load_page_controller([test_commera_standard_catalog.STARTER_DIR], "pages/index.html")
		product_list = {"id": "products", "type": "product_list"}
		for sections, expected in (
			([product_list], 1),
			([{**product_list, "hidden": True}], 0),
			([{"id": "news", "type": "newsletter"}], 0),
		):
			layouts = {"index": {"sections": sections}}
			with (
				self.subTest(sections=sections),
				render_theme_context(self.theme_context),
				patch.object(
					frappe.local, "theme_editor_preview", frappe._dict(layouts=layouts), create=True
				),
				patch.object(controller, "populate_listing_context") as populate,
			):
				controller.get_context(frappe._dict())
				self.assertEqual(populate.call_count, expected)
