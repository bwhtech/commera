# Pre-launch hardening: catalog visibility, routes, imports, analytics, webhooks, guest carts and admin gates.
# Real-DB, auto-rolled-back.

import base64
import hashlib
import hmac
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request

from commera.analytics import events, queries
from commera.api.admin import inventory, settings
from commera.builder_themes.page_data import get_page_seo
from commera.builder_themes.pages import PRODUCT_DETAIL
from commera.catalog.grid import get_product_list
from commera.catalog.option_rules import DEFAULT_OPTION_ATTRIBUTE
from commera.catalog.product_page import get_product_detail
from commera.checkout import guest
from commera.events import webhooks
from commera.importers.erpnext_items import add_product, get_option_attribute
from commera.shipping.base_class import get_header
from commera.tests.test_product_details import ProductDetailPriceTestCase

ANALYTICS_DAY = "2031-03-03"
NO_ROLE_USER = "zz-hardening-no-role@example.com"


class TestUnpublishedProducts(ProductDetailPriceTestCase):
	def test_a_named_list_leaves_out_a_product_unpublished_since(self):
		route = self.make_priced_variant("UNPUB", default_rate=10)
		name = frappe.db.get_value("Style Attribute Variant", {"route": route})
		self.assertEqual([card["name"] for card in get_product_list(product_list=[name])], [name])

		frappe.db.set_value("Style Attribute Variant", name, "is_published", 0)

		self.assertEqual(get_product_list(product_list=[name]), [])


class TestProductRoutes(ProductDetailPriceTestCase):
	def test_a_taken_route_gets_a_number(self):
		route = f"hardening-route-{self.suffix.lower()}"
		first = self.make_variant(self.make_item("ROUTE1"), route)
		second = self.make_variant(self.make_item("ROUTE2"), route)
		third = self.make_variant(self.make_item("ROUTE3"), route)

		self.assertEqual([first.route, second.route, third.route], [route, f"{route}-2", f"{route}-3"])

	def test_saving_again_keeps_the_route(self):
		route = f"hardening-keep-{self.suffix.lower()}"
		variant = self.make_variant(self.make_item("KEEP"), route)
		variant.display_name = "Renamed"
		variant.save(ignore_permissions=True)
		self.assertEqual(variant.route, route)

	def test_an_unknown_size_is_not_echoed_back(self):
		route = self.make_priced_variant("SIZE", default_rate=10)
		self.assertEqual(get_product_detail(route, selected_size="<script>")["selected_size"], "M")


class TestBulkPublish(ProductDetailPriceTestCase):
	def toggle(self, publish, names=None, item_code=None):
		bulk = frappe.get_doc("Bulk Publish Variants")
		bulk.item_code = item_code
		return bulk.bulk_toggle_publish(publish=publish, style_attribute_variant_list=names)

	def test_a_text_zero_unpublishes(self):
		route = self.make_priced_variant("TEXT", default_rate=10)
		name = frappe.db.get_value("Style Attribute Variant", {"route": route})

		self.assertEqual(self.toggle("0", names=[name])["updated_count"], 1)
		self.assertEqual(frappe.db.get_value("Style Attribute Variant", name, "is_published"), 0)

	def test_an_item_code_matches_a_size_item_too(self):
		style, size_item = self.make_item("STYLE"), self.make_item("SIZE")
		variant = self.make_variant(style, f"bulk-size-{self.suffix.lower()}")
		variant.sizes = []
		variant.append("sizes", {"size": "M", "item_code": size_item})
		variant.save(ignore_permissions=True)

		self.assertEqual(self.toggle(False, item_code=size_item)["total_matched"], 1)


class TestBuilderProductPage(IntegrationTestCase):
	def test_a_missing_product_is_a_404_not_a_500(self):
		with self.assertRaises(frappe.PageDoesNotExistError):
			get_page_seo(PRODUCT_DETAIL, {"route": f"zz-missing-{frappe.generate_hash(length=8)}"})


class TestErpnextImportGuards(IntegrationTestCase):
	def test_a_template_without_attribute_rows_splits_by_the_default_option(self):
		self.assertEqual(get_option_attribute("other_attributes", []), DEFAULT_OPTION_ATTRIBUTE)

	def test_a_plan_without_options_is_refused_before_any_insert(self):
		plan = {"item_code": "ZZ-NO-OPTIONS", "options": {}}
		before = frappe.db.count("Style Attribute Configurator")
		with self.assertRaisesRegex(frappe.ValidationError, "no variants"):
			add_product(plan)
		self.assertEqual(frappe.db.count("Style Attribute Configurator"), before)


class TestAnalyticsAggregation(IntegrationTestCase):
	"""Three sessions on a day no other test writes to. s1 lands on /a and buys; s2 lands on /a;
	s3 lands on /b and /c at the same moment."""

	def setUp(self):
		self.prefix = f"/zz-{frappe.generate_hash(length=6)}"
		self.log("s1", "page_view", "a", "10:00:00")
		self.log("s1", "page_view", "b", "10:05:00")
		self.log("s1", "view_item", None, "10:06:00")
		self.log("s1", "purchase", None, "10:10:00")
		self.log("s2", "page_view", "a", "11:00:00")
		self.log("s3", "page_view", "b", "12:00:00")
		self.log("s3", "page_view", "c", "12:00:00")

	def log(self, session, event, page, time):
		doc = frappe.get_doc(
			doctype="Storefront Analytics Event",
			event=event,
			session_id=f"{self.prefix}-{session}",
			path=f"{self.prefix}/{page}" if page else None,
		).insert(ignore_permissions=True)
		frappe.db.set_value(
			doc.doctype, doc.name, "creation", f"{ANALYTICS_DAY} {time}", update_modified=False
		)

	def test_landing_pages_count_each_sessions_first_view(self):
		pages = {
			row["path"]: row for row in queries.get_landing_pages(ANALYTICS_DAY, ANALYTICS_DAY, limit=50)
		}
		a, b, c = (pages[f"{self.prefix}/{page}"] for page in "abc")
		self.assertEqual((a["sessions"], a["conversion_rate"]), (2, 50.0))
		self.assertEqual((b["sessions"], b["conversion_rate"]), (1, 0.0))
		self.assertEqual((c["sessions"], c["conversion_rate"]), (1, 0.0))

	def test_period_kpis_count_distinct_sessions_in_the_database(self):
		kpis = queries.get_period_kpis(ANALYTICS_DAY, ANALYTICS_DAY)
		self.assertEqual((kpis["sessions"], kpis["conversion_rate"]), (3, 33.3))

	def test_funnel_counts_sessions_per_stage(self):
		counts = {
			stage["key"]: stage["count"]
			for stage in queries.get_funnel(ANALYTICS_DAY, ANALYTICS_DAY)["stages"]
		}
		self.assertEqual(
			counts,
			{"sessions": 3, "viewed_product": 1, "added_to_cart": 0, "reached_checkout": 0, "purchased": 1},
		)

	def test_a_purchase_keeps_its_company_currency_total(self):
		frappe.db.set_single_value("Analytics Settings", "enable_first_party", 1)
		session = f"{self.prefix}-base"
		order = frappe._dict(
			custom_analytics_session_id=session, grand_total=100, base_grand_total=375, currency="USD"
		)
		events.log_purchase(order)
		value, base_value = frappe.db.get_value(
			"Storefront Analytics Event",
			{"session_id": session, "event": "purchase"},
			["value", "base_value"],
		)
		self.assertEqual((value, base_value), (100, 375))


class TestShippingWebhookHeaders(IntegrationTestCase):
	def test_a_header_matches_in_any_case(self):
		self.assertEqual(get_header({"aftership-hmac-sha256": "sig"}, "Aftership-Hmac-Sha256"), "sig")
		self.assertEqual(get_header({"X-Api-Key": "key"}, "x-api-key"), "key")
		self.assertIsNone(get_header({}, "X-Api-Key"))

	def test_aftership_reads_the_lowercase_signature_of_http2(self):
		aftership = frappe.new_doc("AfterShip Shipping Settings")
		aftership.webhook_secret = "zz-secret"
		payload = b'{"msg": {"tag": "InTransit", "tracking_number": "ZZAWB1"}}'
		signature = base64.b64encode(hmac.new(b"zz-secret", payload, hashlib.sha256).digest()).decode()

		result = aftership.handle_webhook(payload, {"aftership-hmac-sha256": signature})

		self.assertEqual((result["awb"], result["status"]), ("ZZAWB1", "In Transit"))


class TestWebhookAddressPinning(IntegrationTestCase):
	def resolving_to(self, address):
		return patch("commera.events.webhooks.socket.getaddrinfo", return_value=[(2, 1, 6, "", (address, 0))])

	def test_a_name_that_resolves_inside_is_never_connected_to(self):
		with self.resolving_to("10.0.0.7"), patch("requests.Session.post") as post:
			with self.assertRaises(webhooks.PrivateAddressError):
				webhooks.http_post("https://hooks.example.com/in", data="{}")
		post.assert_not_called()

	def test_the_post_connects_to_the_checked_address_with_the_hostname(self):
		with self.resolving_to("93.184.215.14"), patch("requests.Session.post") as post:
			webhooks.http_post("https://hooks.example.com:8443/in?x=1", data="{}", headers={"A": "b"})
		self.assertEqual(post.call_args.args[0], "https://93.184.215.14:8443/in?x=1")
		self.assertEqual(post.call_args.kwargs["headers"], {"A": "b", "Host": "hooks.example.com:8443"})


class TestGuestCartCookie(IntegrationTestCase):
	def request(self, cookie=None, secure=False):
		headers = {"Cookie": f"{guest.GUEST_CART_COOKIE}={cookie}"} if cookie else {}
		base_url = "https://shop.example.com" if secure else "http://shop.example.com"
		environ = EnvironBuilder(path="/cart", base_url=base_url, headers=headers).get_environ()
		return patch.object(frappe.local, "request", Request(environ), create=True)

	def test_a_malformed_cookie_is_no_cart(self):
		with self.request("not a token"):
			self.assertIsNone(guest.get_guest_cart_token())

	def test_a_well_formed_cookie_is_the_cart(self):
		token = frappe.generate_hash(length=32)
		with self.request(token):
			self.assertEqual(guest.get_guest_cart_token(), token)

	def test_the_cookie_is_secure_over_https(self):
		from frappe.auth import CookieManager

		for secure in (True, False):
			with self.subTest(secure=secure), self.request(secure=secure):
				frappe.local.cookie_manager = CookieManager()
				guest.set_guest_cart_cookie()
				self.assertEqual(
					frappe.local.cookie_manager.cookies[guest.GUEST_CART_COOKIE]["secure"], secure
				)


class TestAdminGates(IntegrationTestCase):
	def setUp(self):
		if not frappe.db.exists("User", NO_ROLE_USER):
			frappe.get_doc(
				doctype="User", email=NO_ROLE_USER, first_name="No Role", send_welcome_email=0
			).insert(ignore_permissions=True)
		self.addCleanup(frappe.set_user, "Administrator")

	def test_receiving_stock_needs_the_right_to_create_stock_entries(self):
		frappe.set_user(NO_ROLE_USER)
		with self.assertRaises(frappe.PermissionError):
			inventory.receive_stock({"ZZ-ANY": 1}, request_key=frappe.generate_hash(length=12))

	def test_the_dashboard_profile_is_for_dashboard_users(self):
		frappe.set_user(NO_ROLE_USER)
		for call in (settings.get_profile, lambda: settings.save_profile(first_name="Mallory")):
			with self.assertRaises(frappe.PermissionError):
				call()

	def test_a_profile_image_is_a_site_file_or_an_https_url(self):
		for image in (
			"javascript:alert(1)",
			"data:image/png;base64,AAAA",
			"/private/files/x.png",
			"/files/../x",
		):
			with self.subTest(image=image), self.assertRaisesRegex(frappe.ValidationError, "profile image"):
				settings.save_profile(user_image=image)
		for image in ("/files/avatar.png", "https://cdn.example.com/avatar.png"):
			with self.subTest(image=image):
				self.assertEqual(settings.save_profile(user_image=image)["user_image"], image)
