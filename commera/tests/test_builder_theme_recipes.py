# Copyright (c) 2026, company@bwhstudios.com and Contributors
# See license.txt

"""Commera's store blocks: Bob builds theme pages from them, and the merchant inserts them in the editor."""

import json
import os

import frappe

from commera.api.admin.builder_theme import get_block_templates
from commera.builder_themes.agent_context import get_agent_context
from commera.builder_themes.agent_tools import GET_BLOCK
from commera.builder_themes.checks import check_page
from commera.builder_themes.page_data import get_data_for
from commera.builder_themes.pages import HOME, PRODUCT_DETAIL, PRODUCT_LISTING, get_theme_pages
from commera.builder_themes.recipes import ALL_PAGES, RECIPES, TEMPLATE_INDEX, get_recipes, get_template_index
from commera.builder_themes.renderer import BuilderThemePageRenderer
from commera.builder_themes.theme import create_builder_theme
from commera.commera_ecommerce.doctype.commera_menu.commera_menu import create_entry
from commera.tests import pick_test_menu
from commera.tests.builder_turns import make_turn, offered
from commera.tests.test_product_details import ProductDetailPriceTestCase

THEME = "Test Recipe Theme"


def walk(block: dict):
	yield block
	for child in block.get("children") or []:
		yield from walk(child)


def bindings(block: dict) -> dict:
	return {binding["property"]: binding["key"] for binding in block.get("dynamicValues") or []}


def page_of(recipes) -> dict:
	return {"element": "div", "blockId": "root", "children": [recipe.get_block() for recipe in recipes]}


def sections_of(page_type: str) -> list:
	return [recipe for recipe in get_recipes(page_type) if recipe.is_section]


class TestRecipeBlocks(ProductDetailPriceTestCase):
	def test_every_recipe_is_one_block_of_valid_markup(self):
		from builder.ai import markup

		for recipe in RECIPES.values():
			with self.subTest(recipe=recipe.name):
				errors = []
				self.assertEqual(len(markup.load(recipe.markup, errors)), 1)
				self.assertEqual(errors, [])
				self.assertNotRegex(recipe.markup, r"%[a-z0-9]+%")

	def test_a_page_of_its_sections_or_of_all_its_blocks_passes_every_check(self):
		for page_type in ALL_PAGES:
			for recipes in (sections_of(page_type), get_recipes(page_type)):
				with self.subTest(page_type=page_type, count=len(recipes)):
					self.assertEqual(check_page(page_type, page_of(recipes)), [])

	def test_every_link_image_and_button_is_complete(self):
		for recipe in RECIPES.values():
			for block in walk(recipe.get_block()):
				keys, attributes = bindings(block), block.get("attributes") or {}
				with self.subTest(recipe=recipe.name, block=block.get("blockName") or block["element"]):
					if block["element"] == "a":
						self.assertTrue("href" in keys or "href" in attributes)
					if block["element"] == "img":
						self.assertTrue("alt" in keys or "alt" in attributes)
						if keys["src"] != "thumbnail":
							# a product, collection or logo can have no image: its src would be empty
							self.assertEqual(block["visibilityCondition"]["key"], keys["src"])
					if block["element"] == "button":
						self.assertEqual(attributes.get("type"), "button")

	def test_a_system_background_comes_with_its_own_text_colour(self):
		for recipe in RECIPES.values():
			for block in walk(recipe.get_block()):
				styles = block.get("baseStyles") or {}
				if styles.get("backgroundColor") in ("Canvas", "CanvasText"):
					with self.subTest(recipe=recipe.name, block=block.get("blockName") or block["element"]):
						# a themed text colour on a system background can match it, and the text disappears
						other = {"Canvas": "CanvasText", "CanvasText": "Canvas"}[styles["backgroundColor"]]
						self.assertEqual(styles.get("color"), other)

	def test_the_editor_plugin_lists_every_block(self):
		with open(os.path.join(frappe.get_app_path("commera"), TEMPLATE_INDEX)) as index:
			self.assertEqual(
				json.load(index),
				get_template_index(),
				f"Write get_template_index() to commera/{TEMPLATE_INDEX} again",
			)

	def test_a_size_button_tells_the_script_when_it_is_sold_out(self):
		sizes = [
			bindings(block)
			for block in walk(RECIPES["buy_box"].get_block())
			if "data-commera-size" in bindings(block)
		]
		self.assertEqual([size["data-available"] for size in sizes], ["is_available"])

	def test_the_editor_gets_every_block_with_its_page_types(self):
		templates = {template["name"]: template for template in get_block_templates()}
		self.assertEqual(set(templates), set(RECIPES))
		self.assertEqual(templates["buy_box"]["page_types"], [PRODUCT_DETAIL])
		self.assertEqual(templates["header"]["page_types"], list(ALL_PAGES))
		self.assertEqual(templates["header"]["block"]["element"], "header")
		self.assertTrue(templates["header"]["icon"].startswith("lucide-"))

	def test_a_guest_gets_no_blocks(self):
		frappe.set_user("Guest")
		self.addCleanup(frappe.set_user, "Administrator")
		with self.assertRaises(frappe.PermissionError):
			get_block_templates()


class TestRecipePages(ProductDetailPriceTestCase):
	"""Theme pages built from the blocks, rendered as shoppers get them."""

	def setUp(self):
		super().setUp()
		self.addCleanup(frappe.db.rollback)
		self.addCleanup(frappe.clear_cache)
		self.addCleanup(frappe.form_dict.clear)
		self.handle = self.make_priced_variant("RECIPE", default_rate=100, sale_rate=80)
		create_builder_theme(THEME)
		self.pages = get_theme_pages(THEME)

	def render(self, page_type, path):
		page = frappe.get_doc("Builder Page", self.pages[page_type])
		page.blocks = frappe.as_json([page_of(sections_of(page_type))])
		page.published = 1
		page.save()
		settings = frappe.get_doc("Shop Theme Settings")
		settings.active_theme = THEME
		settings.save()
		renderer = BuilderThemePageRenderer(path)
		self.assertTrue(renderer.can_render(), path)
		html = renderer.render().get_data(as_text=True)
		self.assertNotIn('href=""', html)
		self.assertNotIn('src=""', html)
		return html

	def test_the_product_page_sells_the_product(self):
		html = self.render(PRODUCT_DETAIL, f"en/products/{self.handle}")
		data = get_data_for(PRODUCT_DETAIL, {"route": self.handle})
		product = data["product"]
		self.assertIn(product["title"], html)
		self.assertIn(product["price"], html)
		self.assertIn(f'href="{data["shop"]["cart_url"]}"', html)
		self.assertIn("data-commera-cart-count", html)
		self.assertIn("data-commera-cart-message", html)
		if product["is_available"]:
			self.assertIn(f'data-commera-add-to-cart="{product["default_variant_id"]}"', html)
			self.assertIn("data-commera-quantity", html)
		else:
			self.assertNotIn("data-commera-add-to-cart", html)
			self.assertIn("Sold out", html)

	def test_the_listing_shows_cards_or_says_nothing_matches(self):
		html = self.render(PRODUCT_LISTING, "en/products")
		data = get_data_for(PRODUCT_LISTING, {})
		card = data["products"][0]
		self.assertIn(card["title"], html)
		self.assertIn(f'href="{card["url"]}"', html)
		self.assertIn(f'action="{data["shop"]["search_url"]}"', html)
		self.assertNotIn("No products match", html)

		frappe.local.form_dict = frappe._dict(search="zzz-recipe-no-such-product")
		renderer = BuilderThemePageRenderer("en/products")
		self.assertTrue(renderer.can_render())
		html = renderer.render().get_data(as_text=True)
		self.assertIn("No products match", html)

	def test_the_header_shows_a_menu_heading_as_text_and_its_items_as_links(self):
		tab = create_entry(pick_test_menu(self), "Recipe Tab")
		heading = create_entry(tab.name, "Recipe Heading")
		create_entry(heading.name, "Recipe Sub Link", "URL", "/recipe-sub-link")
		create_entry(heading.name, "Recipe Bare Entry")
		html = self.render(HOME, "en/")
		menu = next(item for item in get_data_for(HOME, {})["menu"] if item["title"] == "Recipe Tab")
		self.assertTrue(menu["items"][0]["is_heading"])
		for title in ("Recipe Tab", "Recipe Heading", "Recipe Sub Link", "Recipe Bare Entry"):
			self.assertIn(title, html)
		self.assertIn(f'href="{menu["items"][0]["items"][0]["url"]}"', html)


class TestBobGetsBlocks(ProductDetailPriceTestCase):
	def setUp(self):
		super().setUp()
		self.addCleanup(frappe.db.rollback)
		create_builder_theme(THEME)
		self.pages = get_theme_pages(THEME)

	def get_blocks(self, page_type, **args):
		return make_turn(self.pages[page_type]).run_op({"tool_name": GET_BLOCK, "args": args}, {})

	def test_bob_gets_the_page_sections_and_the_names_of_the_smaller_blocks(self):
		reply = self.get_blocks(PRODUCT_LISTING)
		self.assertTrue(reply.startswith("Restyle freely"), reply)
		for name in ("header", "product_listing", "footer"):
			self.assertIn(f"\n{name}: ", reply)
		self.assertNotIn("\nfilters: ", reply)
		self.assertIn(
			"Smaller blocks of this page, by name: listing_header, collection_links, filters", reply
		)

	def test_bob_gets_the_blocks_he_names_once_each(self):
		reply = self.get_blocks(PRODUCT_DETAIL, names=["buy_box", "buy_box"])
		self.assertEqual(reply.count("\nbuy_box: "), 1)
		self.assertIn("data-commera-add-to-cart=commera.product.default_variant_id", reply)
		self.assertNotIn("Smaller blocks", reply)

	def test_a_block_of_another_page_type_is_refused_with_the_names_the_page_has(self):
		reply = self.get_blocks(HOME, names=["buy_box"])
		self.assertEqual(
			reply,
			"FAILED: the Home page has no block named buy_box. "
			"Its blocks: header, footer, hero, new_arrivals, on_sale, collections.",
		)

	def test_bob_gets_the_blocks_of_another_theme_page(self):
		reply = self.get_blocks(HOME, page=self.pages[PRODUCT_LISTING], names=["pagination"])
		self.assertIn("commera.pagination.pages", reply)

	def test_the_tool_is_for_theme_pages_and_bob_is_told_to_use_it(self):
		self.assertIn(GET_BLOCK, offered(make_turn(self.pages[HOME])))
		other = frappe.get_doc({"doctype": "Builder Page", "page_title": "Not a theme page"}).insert()
		self.assertNotIn(GET_BLOCK, offered(make_turn(other.name)))
		self.assertIn(f"call {GET_BLOCK}", get_agent_context(self.pages[HOME]))
