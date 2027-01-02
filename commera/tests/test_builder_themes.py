# Copyright (c) 2026, company@bwhstudios.com and Contributors
# See license.txt

"""Builder themes: a Shop Theme whose home, listing and product pages are Frappe Builder pages."""

import unittest
from unittest.mock import patch
from urllib.parse import parse_qsl

import frappe
import html5lib
from frappe.permissions import add_permission
from frappe.utils import set_request

from commera.api.admin import builder_theme as builder_theme_api
from commera.api.admin.builder_theme import create_theme, get_theme_access, make_theme_live
from commera.api.admin.home import get_store_preview
from commera.api.admin.theme import build_themes
from commera.builder_themes.agent_context import get_agent_context
from commera.builder_themes.editor import get_theme, get_theme_bar, get_themes, publish_theme
from commera.builder_themes.page_data import get_data_for, get_page_data
from commera.builder_themes.pages import (
	BUILDER_PLACEHOLDER_PREVIEW,
	HOME,
	PRODUCT_DETAIL,
	PRODUCT_LISTING,
	get_theme_pages,
	is_builder_installed,
)
from commera.builder_themes.renderer import BuilderThemePageRenderer
from commera.builder_themes.theme import create_builder_theme
from commera.localization.urls import url
from commera.storefront.access import PrivateStorefrontPage
from commera.tests.test_product_details import ProductDetailPriceTestCase

THEME = "Test Builder Theme"
STARTER_THEME = "Commera Standard"


@unittest.skipUnless(is_builder_installed(), "Frappe Builder is not installed on this site")
class TestBuilderThemes(ProductDetailPriceTestCase):
	def setUp(self):
		super().setUp()
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(frappe.db.rollback)
		self.addCleanup(frappe.clear_cache)
		self.addCleanup(frappe.form_dict.clear)
		self.handle = self.make_priced_variant("BUILDER", default_rate=100, sale_rate=80)
		self.make_priced_variant("BUILDERTWO", default_rate=50)
		self.theme = create_builder_theme(THEME)
		self.pages = get_theme_pages(THEME)

	def activate(self, theme_name):
		settings = frappe.get_doc("Shop Theme Settings")
		settings.active_theme = theme_name
		settings.save()

	def publish(self, page_type, blocks=None):
		page = frappe.get_doc("Builder Page", self.pages[page_type])
		page.blocks = frappe.as_json(blocks or [{"element": "div", "blockId": "root", "children": []}])
		page.published = 1
		page.save()

	def test_creates_three_empty_pages_in_a_folder(self):
		self.assertEqual(self.theme.theme_type, "Builder")
		self.assertEqual(self.theme.parent_theme, STARTER_THEME)
		self.assertEqual(set(self.pages), {HOME, PRODUCT_LISTING, PRODUCT_DETAIL})
		for page_name in self.pages.values():
			page = frappe.get_doc("Builder Page", page_name)
			self.assertEqual(page.project_folder, THEME)
			self.assertEqual(page.head_html, "{{ commera_builder_head() }}")
			self.assertFalse(page.published)
		detail = frappe.get_doc("Builder Page", self.pages[PRODUCT_DETAIL])
		self.assertEqual(detail.route, "ct/test_builder_theme/products/:route")
		self.assertEqual(detail.page_title, f"{PRODUCT_DETAIL} · {THEME}")

	def test_refuses_a_taken_name(self):
		with self.assertRaises(frappe.ValidationError):
			create_builder_theme(THEME)

	def test_builder_theme_needs_a_parent(self):
		self.theme.parent_theme = None
		with self.assertRaises(frappe.ValidationError):
			self.theme.save()

	def test_builder_page_data_carries_shop_and_page_data(self):
		page = frappe.get_doc("Builder Page", self.pages[HOME])
		data = page.get_page_data()["commera"]
		self.assertEqual(data["shop"]["cart_url"], url("/cart"))
		self.assertTrue(data["featured_products"])
		card = data["featured_products"][0]
		self.assertIsInstance(card["price"], str)
		self.assertTrue(card["url"].startswith(url("/products") + "/"))

	def test_page_outside_every_theme_gets_no_data(self):
		page = frappe.get_doc({"doctype": "Builder Page", "page_title": "Plain"}).insert()
		self.assertEqual(page.get_page_data(), {})
		self.assertIsNone(get_agent_context(page.name))

	def test_product_page_previews_a_sample_and_reads_the_route(self):
		sample = get_data_for(PRODUCT_DETAIL, {})["product"]
		self.assertTrue(sample["title"])

		product = get_data_for(PRODUCT_DETAIL, {"route": self.handle})["product"]
		self.assertEqual(product["url"], url(f"/products/{self.handle}"))
		self.assertIsInstance(product["price"], str)
		# One size: the add-to-cart button adds it without a size picker.
		self.assertFalse(product["has_sizes"])
		self.assertTrue(product["default_variant_id"])

		with self.assertRaises(frappe.PageDoesNotExistError):
			get_data_for(PRODUCT_DETAIL, {"route": "no-such-product"})

	def test_listing_links_toggle_filters_and_pages(self):
		listing = get_data_for(PRODUCT_LISTING, {})
		self.assertEqual(listing["title"], "All products")
		self.assertFalse(listing["has_active_filters"])

		value = listing["filters"][0]["values"][0]
		self.assertFalse(value["is_active"])
		self.assertIn(url("/products") + "?", value["url"])

		query = dict(parse_qsl(value["url"].split("?", 1)[1]))
		filtered = get_data_for(PRODUCT_LISTING, query)
		self.assertTrue(filtered["has_active_filters"])
		self.assertEqual(filtered["active_filters"][0]["url"], url("/products"))

	def test_listing_applies_and_shows_the_price_filter(self):
		query = {"min": "60", "max": "200"}
		everything = get_data_for(PRODUCT_LISTING, {})
		filtered = get_data_for(PRODUCT_LISTING, query)

		self.assertEqual([card["url"] for card in filtered["products"]], [url(f"/products/{self.handle}")])
		self.assertLess(filtered["total"], everything["total"])
		self.assertEqual(len(filtered["active_filters"]), 1)
		self.assertIn(" to ", filtered["active_filters"][0]["label"])
		self.assertEqual(filtered["active_filters"][0]["url"], url("/products"))
		self.assertEqual(filtered["clear_filters_url"], url("/products"))
		self.assertIn("min=60.0", filtered["sort_options"][-1]["url"])

	def test_listing_shows_the_subcategory_and_a_new_collection_drops_it(self):
		collection = frappe.get_doc(
			{
				"doctype": "Commera Collection",
				"title": "Builder Shirts",
				"route_slug": "builder-shirts",
				"enabled": 1,
			}
		).insert()
		listing = get_data_for(PRODUCT_LISTING, {"subcategory": f"{collection.route_slug},made-up"})

		self.assertEqual(listing["total"], 0)
		self.assertEqual([chip["label"] for chip in listing["active_filters"]], ["Builder Shirts"])
		self.assertEqual(listing["active_filters"][0]["url"], url("/products") + "?subcategory=made-up")
		self.assertEqual(listing["clear_filters_url"], url("/products"))
		self.assertNotIn("subcategory", listing["collections"][0]["url"])

		listing = get_data_for(PRODUCT_LISTING, {"subcategory": collection.route_slug})
		self.assertEqual(listing["title"], "Builder Shirts")

	def test_page_data_escapes_what_the_shopper_typed(self):
		attack = "<img src=x onerror=alert(1)>"
		listing = get_data_for(PRODUCT_LISTING, {"search": attack, "colors": attack})
		for value in (listing["title"], listing["query"], listing["active_filters"][0]["label"]):
			self.assertNotIn("<img", value)
			self.assertIn("&lt;img", value)

	def test_the_page_head_shows_a_product_name_as_it_was_typed(self):
		frappe.db.set_value(
			"Style Attribute Variant", {"route": self.handle}, "display_name", 'Ben & Jerry\'s <M> "Tee"'
		)
		frappe.clear_cache()
		self.publish(PRODUCT_DETAIL)
		self.activate(THEME)

		renderer = BuilderThemePageRenderer(f"en/products/{self.handle}")
		self.assertTrue(renderer.can_render())
		html = renderer.render().get_data(as_text=True)

		[og_title] = [
			meta.get("content")
			for meta in html5lib.parse(html, namespaceHTMLElements=False).iter("meta")
			if meta.get("property") == "og:title"
		]
		self.assertIn('Ben & Jerry\'s <M> "Tee"', og_title)

	def test_the_listing_head_escapes_the_search_query_in_metatags(self):
		self.publish(PRODUCT_LISTING)
		self.activate(THEME)
		query = 'Ben & Jerry\'s "Tee" <M>'
		self.addCleanup(setattr, frappe.local, "form_dict", frappe.local.form_dict)
		frappe.local.form_dict = frappe._dict(search=query)

		renderer = BuilderThemePageRenderer("en/products")
		self.assertTrue(renderer.can_render())
		html = renderer.render().get_data(as_text=True)

		[og_title] = [
			meta.get("content")
			for meta in html5lib.parse(html, namespaceHTMLElements=False).iter("meta")
			if meta.get("property") == "og:title"
		]
		self.assertIn(query, og_title)
		self.assertIn("&lt;M&gt;", html)
		self.assertNotIn("<M>", html)

	def test_renderer_serves_only_published_pages_of_the_live_builder_theme(self):
		self.activate(THEME)
		self.assertFalse(BuilderThemePageRenderer("en/products").can_render())

		self.publish(PRODUCT_LISTING)
		self.assertTrue(BuilderThemePageRenderer("en/products").can_render())
		self.assertFalse(BuilderThemePageRenderer("en/cart").can_render())

		with patch("commera.builder_themes.renderer.is_builder_installed", return_value=False):
			self.assertFalse(BuilderThemePageRenderer("en/products").can_render())

		self.activate(STARTER_THEME)
		self.assertFalse(BuilderThemePageRenderer("en/products").can_render())

	def test_renderer_binds_product_data(self):
		repeater = {
			"element": "div",
			"blockId": "grid",
			"isRepeaterBlock": True,
			"dataKey": {"key": "commera.products", "type": "key", "comesFrom": "dataScript"},
			"children": [
				{
					"element": "p",
					"blockId": "card",
					"innerHTML": "Product",
					"dataKey": {
						"key": "title",
						"type": "key",
						"property": "innerHTML",
						"comesFrom": "dataScript",
					},
				}
			],
		}
		self.publish(PRODUCT_LISTING, [{"element": "div", "blockId": "root", "children": [repeater]}])
		self.activate(THEME)

		renderer = BuilderThemePageRenderer("en/products")
		self.assertTrue(renderer.can_render())
		html = renderer.render().get_data(as_text=True)
		first_title = get_data_for(PRODUCT_LISTING, {})["products"][0]["title"]
		self.assertIn(first_title, html)
		self.assertIn("commera-builder.js", html)
		self.assertNotIn("noindex", html)
		# the storefront's head, not the Builder page record's
		self.assertRegex(html, r'<link rel="canonical" href="[^"]*/products"')
		self.assertNotIn("Product Listing · Test Builder Theme", html)

	def test_agent_context_names_the_role_and_the_data(self):
		home = get_agent_context(self.pages[HOME])
		self.assertIn("Home page", home)
		self.assertIn("featured_products", home)
		self.assertIn("commera.product.title", home)
		self.assertIn('"test-builder-theme-"', home)

		detail = get_agent_context(self.pages[PRODUCT_DETAIL])
		self.assertIn(f"Match the theme's Home page ({self.pages[HOME]})", detail)
		self.assertIn("data-commera-add-to-cart", detail)
		self.assertIn("commera:cart-added", detail)

	def test_agent_context_builds_every_theme_page_with_their_keys(self):
		home = get_agent_context(self.pages[HOME])
		self.assertIn("build all three pages in this turn unless they say to build fewer", home)
		self.assertIn(f"Keys of the {PRODUCT_LISTING} page (page id {self.pages[PRODUCT_LISTING]})", home)
		self.assertIn(f"Keys of the {PRODUCT_DETAIL} page (page id {self.pages[PRODUCT_DETAIL]})", home)
		self.assertIn("sort_options", home)
		self.assertIn("related_products", home)
		self.assertNotIn(f"Keys of the {HOME} page", home)

		detail = get_agent_context(self.pages[PRODUCT_DETAIL])
		self.assertIn(f"Keys of the {HOME} page (page id {self.pages[HOME]})", detail)
		self.assertNotIn(f"Keys of the {PRODUCT_DETAIL} page", detail)

	def test_theme_bar_lists_the_pages_and_preview_choices(self):
		bar = get_theme_bar(self.pages[PRODUCT_DETAIL])
		self.assertEqual(bar["theme"], THEME)
		self.assertFalse(bar["is_live"])
		self.assertEqual([page["label"] for page in bar["pages"]], ["Home", "Listing", "Product"])
		self.assertTrue(all(page["is_empty"] for page in bar["pages"]))
		self.assertEqual(bar["preview"]["variable"], "route")
		self.assertIn(self.handle, [option["value"] for option in bar["preview"]["options"]])

		self.assertEqual(get_theme_bar(self.pages[PRODUCT_LISTING])["preview"]["variable"], "category")
		self.assertIsNone(get_theme_bar(self.pages[HOME])["preview"])

	def test_publish_theme_skips_pages_not_built_yet(self):
		page = frappe.get_doc("Builder Page", self.pages[HOME])
		page.draft_blocks = frappe.as_json(
			[{"element": "div", "blockId": "root", "children": [{"element": "p", "blockId": "hello"}]}]
		)
		page.save()

		self.assertEqual(
			[page["is_empty"] for page in get_theme_bar(self.pages[HOME])["pages"]], [False, True, True]
		)

		result = publish_theme(THEME)
		self.assertEqual(result, {"published": ["Home"], "skipped": ["Listing", "Product"]})
		self.assertTrue(frappe.db.get_value("Builder Page", self.pages[HOME], "published"))
		self.assertFalse(frappe.db.get_value("Builder Page", self.pages[PRODUCT_DETAIL], "published"))

	def test_a_page_deleted_in_builder_drops_out_of_the_theme(self):
		frappe.delete_doc("Builder Page", self.pages[PRODUCT_LISTING], force=True)
		bar = get_theme_bar(self.pages[HOME])
		self.assertEqual([page["page_type"] for page in bar["pages"]], [HOME, PRODUCT_DETAIL])
		self.assertEqual(publish_theme(THEME), {"published": [], "skipped": ["Home", "Product"]})

	def test_theme_preview_is_the_home_page_screenshot(self):
		def get_thumbnail():
			return next(theme for theme in build_themes(STARTER_THEME) if theme.name == THEME).thumbnail

		frappe.db.set_value("Builder Page", self.pages[HOME], "preview", BUILDER_PLACEHOLDER_PREVIEW)
		self.assertIsNone(get_thumbnail())
		frappe.db.set_value("Builder Page", self.pages[HOME], "preview", "/files/home-preview.webp?v=1")
		self.assertEqual(get_thumbnail(), "/files/home-preview.webp?v=1")
		self.assertEqual(get_store_preview(THEME)["image"], "/files/home-preview.webp?v=1")

	def test_make_theme_live_activates_it(self):
		make_theme_live(THEME)
		self.assertTrue(get_theme_bar(self.pages[HOME])["is_live"])

	def test_store_themes_list_only_builder_themes(self):
		result = get_themes()
		self.assertEqual(result["live_theme"], STARTER_THEME)
		names = [theme["theme"] for theme in result["themes"]]
		self.assertIn(THEME, names)
		self.assertNotIn(STARTER_THEME, names)

		make_theme_live(THEME)
		theme = next(theme for theme in get_themes()["themes"] if theme["theme"] == THEME)
		self.assertTrue(theme["is_live"])
		self.assertEqual([page["label"] for page in theme["pages"]], ["Home", "Listing", "Product"])

	def test_store_theme_pages_carry_builder_screenshots(self):
		frappe.db.set_value("Builder Page", self.pages[HOME], "preview", "/files/home.webp")
		frappe.db.set_value(
			"Builder Page", self.pages[PRODUCT_LISTING], "preview", BUILDER_PLACEHOLDER_PREVIEW
		)
		theme = get_theme(THEME)
		self.assertEqual(theme["preview"], "/files/home.webp")
		self.assertEqual([page["preview"] for page in theme["pages"]], ["/files/home.webp", None, None])

	def test_store_theme_must_be_a_builder_theme(self):
		self.assertRaises(frappe.DoesNotExistError, get_theme, STARTER_THEME)

	def test_new_theme_from_builder_opens_with_its_pages(self):
		theme = create_theme("  Another Builder Theme  ")
		self.assertEqual(theme["theme"], "Another Builder Theme")
		self.assertFalse(theme["is_live"])
		self.assertTrue(all(page["is_empty"] for page in theme["pages"]))

	def test_store_themes_list_only_themes_the_user_can_read(self):
		create_builder_theme("Other Builder Theme")
		user = self.make_user("Website Manager")
		# a Builder theme links its parent theme, and user permissions check that link too
		for theme in (THEME, STARTER_THEME):
			frappe.get_doc(
				{"doctype": "User Permission", "user": user.name, "allow": "Shop Theme", "for_value": theme}
			).insert(ignore_permissions=True)

		frappe.set_user(user.name)
		themes = builder_theme_api.get_themes()["themes"]
		self.assertEqual([theme["theme"] for theme in themes], [THEME])
		self.assertRaises(frappe.PermissionError, builder_theme_api.get_theme, "Other Builder Theme")

	def test_store_themes_show_only_the_pages_the_user_can_read(self):
		frappe.get_doc({"doctype": "Role", "role_name": "Store Theme Viewer"}).insert(ignore_permissions=True)
		add_permission("Shop Theme", "Store Theme Viewer")
		frappe.db.set_value("Builder Page", self.pages[HOME], "preview", "/files/home.webp")

		frappe.set_user(self.make_user("Store Theme Viewer").name)
		theme = builder_theme_api.get_theme(THEME)
		self.assertEqual(theme["pages"], [])
		self.assertIsNone(theme["preview"])

	def make_user(self, role):
		return frappe.get_doc(
			{
				"doctype": "User",
				"email": f"store-themes-{frappe.scrub(role)}@example.com",
				"first_name": "Store Themes",
				"roles": [{"role": role}],
			}
		).insert(ignore_permissions=True)

	def test_store_themes_hide_from_users_without_theme_access(self):
		self.assertEqual(get_theme_access(), {"can_read": True, "can_create": True})
		frappe.set_user("Guest")
		self.assertEqual(get_theme_access(), {"can_read": False, "can_create": False})


class TestBuilderThemeGuards(unittest.TestCase):
	def test_new_builder_theme_needs_builder(self):
		self.addCleanup(frappe.db.rollback)
		theme = frappe.get_doc(
			{
				"doctype": "Shop Theme",
				"theme_name": "Test Theme Without Builder",
				"theme_type": "Builder",
				"parent_theme": STARTER_THEME,
			}
		)
		with patch(
			"commera.shop_themes.doctype.shop_theme.shop_theme.is_builder_installed", return_value=False
		):
			self.assertRaises(frappe.ValidationError, theme.insert)

	def test_private_store_hides_the_theme_page_routes(self):
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(frappe.clear_document_cache, "Commera Settings", "Commera Settings")
		self.addCleanup(frappe.db.rollback)
		frappe.db.set_single_value("Commera Settings", "storefront_published", 0)
		frappe.set_user("Guest")
		set_request(method="GET", path="/ct/autumn/products")
		self.assertTrue(PrivateStorefrontPage("ct/autumn/products").can_render())
		set_request(method="GET", path="/blog")
		self.assertFalse(PrivateStorefrontPage("blog").can_render())
		# the data itself too, whichever renderer or route serves the page
		with patch(
			"commera.builder_themes.page_data.get_page_role", return_value=frappe._dict(page_type=HOME)
		):
			self.assertRaises(frappe.PermissionError, get_page_data, frappe._dict(name="any-page"))
