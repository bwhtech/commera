# Copyright (c) 2026, company@bwhstudios.com and Contributors
# See license.txt

"""The known-good blocks Bob builds a theme page from, and the tool that hands them over."""

import unittest
from types import SimpleNamespace

import frappe

from commera.builder_themes.agent_context import get_agent_context
from commera.builder_themes.agent_tools import GET_BLOCK
from commera.builder_themes.checks import check_page
from commera.builder_themes.page_data import get_data_for
from commera.builder_themes.pages import (
	HOME,
	PRODUCT_DETAIL,
	PRODUCT_LISTING,
	get_theme_pages,
	is_builder_installed,
)
from commera.builder_themes.recipes import ALL_PAGES, RECIPES, get_recipes
from commera.builder_themes.renderer import BuilderThemePageRenderer
from commera.builder_themes.theme import create_builder_theme
from commera.commera_ecommerce.doctype.commera_settings.navbar import navbar_manager
from commera.tests.test_product_details import ProductDetailPriceTestCase

THEME = "Test Recipe Theme"


def to_blocks(markup_text: str) -> list[dict]:
	"""The blocks Builder makes of a recipe's markup, as an edit by Bob would."""
	from builder.ai import markup
	from builder.ai.page_writer import convert_node

	errors = []
	nodes = markup.load(markup_text, errors)
	if errors:
		raise AssertionError(errors)
	return [convert_node(node) for node in nodes]


def walk(block: dict):
	yield block
	for child in block.get("children") or []:
		yield from walk(child)


def bound_keys(block: dict) -> dict:
	return {binding["property"]: binding["key"] for binding in block.get("dynamicValues") or []}


def page_of_recipes(page_type: str) -> dict:
	children = [
		block for recipe in get_recipes(page_type) for block in to_blocks(recipe.get_markup(page_type))
	]
	return {"element": "div", "blockId": "root", "children": children}


@unittest.skipUnless(is_builder_installed(), "Frappe Builder is not installed on this site")
class TestThemeRecipes(ProductDetailPriceTestCase):
	def setUp(self):
		super().setUp()
		self.addCleanup(frappe.db.rollback)
		self.addCleanup(frappe.clear_cache)
		self.addCleanup(frappe.form_dict.clear)
		self.handle = self.make_priced_variant("RECIPE", default_rate=100, sale_rate=80)
		create_builder_theme(THEME)
		self.pages = get_theme_pages(THEME)

	def get_tool(self):
		from builder.ai.agent.registry import build_default_registry

		return build_default_registry().get(GET_BLOCK)

	def get_blocks(self, page_type, **args):
		return self.get_tool().handler(SimpleNamespace(page_id=self.pages[page_type]), args)

	def publish(self, page_type):
		page = frappe.get_doc("Builder Page", self.pages[page_type])
		page.blocks = frappe.as_json([page_of_recipes(page_type)])
		page.published = 1
		page.save()

	def render(self, path):
		settings = frappe.get_doc("Shop Theme Settings")
		settings.active_theme = THEME
		settings.save()
		renderer = BuilderThemePageRenderer(path)
		self.assertTrue(renderer.can_render(), path)
		return renderer.render().get_data(as_text=True)

	def test_every_recipe_is_one_block_of_valid_markup(self):
		for name, recipe in RECIPES.items():
			for page_type in recipe.page_types:
				with self.subTest(recipe=name, page_type=page_type):
					self.assertEqual(len(to_blocks(recipe.get_markup(page_type))), 1)

	def test_a_page_built_from_its_recipes_passes_every_check(self):
		for page_type in ALL_PAGES:
			with self.subTest(page_type=page_type):
				self.assertEqual(check_page(page_type, page_of_recipes(page_type)), [])

	def test_the_product_recipes_render_a_page_that_can_sell(self):
		self.publish(PRODUCT_DETAIL)
		html = self.render(f"en/products/{self.handle}")
		product = get_data_for(PRODUCT_DETAIL, {"route": self.handle})["product"]
		self.assertIn(product["title"], html)
		self.assertIn(product["price"], html)
		self.assertIn(f'data-commera-add-to-cart="{product["default_variant_id"]}"', html)
		self.assertIn(f'data-commera-buy-now="{product["default_variant_id"]}"', html)
		self.assertIn("data-commera-cart-message", html)
		self.assertIn("data-commera-cart-count", html)
		self.assertIn(
			f'href="{get_data_for(PRODUCT_DETAIL, {"route": self.handle})["shop"]["cart_url"]}"', html
		)

	def test_the_listing_recipes_render_cards_that_link_to_their_product(self):
		self.publish(PRODUCT_LISTING)
		html = self.render("en/products")
		data = get_data_for(PRODUCT_LISTING, {})
		card = data["products"][0]
		self.assertIn(card["title"], html)
		self.assertIn(f'href="{card["url"]}"', html)
		self.assertIn(f'action="{data["shop"]["search_url"]}"', html)
		self.assertIn(data["sort_options"][0]["label"], html)

	def test_an_image_shows_only_when_there_is_one_and_always_has_alt_text(self):
		for page_type in ALL_PAGES:
			for block in walk(page_of_recipes(page_type)):
				if block["element"] != "img":
					continue
				keys = bound_keys(block)
				with self.subTest(page_type=page_type, src=keys["src"]):
					self.assertTrue("alt" in keys or "alt" in block.get("attributes", {}))
					if keys["src"] != "thumbnail":
						# a product or collection can have no image: its src would be empty
						self.assertEqual(block["visibilityCondition"]["key"], keys["src"])

	def test_a_size_button_tells_the_script_when_it_is_sold_out(self):
		sizes = [
			bound_keys(block)
			for block in walk(page_of_recipes(PRODUCT_DETAIL))
			if "data-commera-size" in bound_keys(block)
		]
		self.assertEqual(len(sizes), 1)
		self.assertEqual(sizes[0]["data-available"], "is_available")

	def test_the_header_shows_a_menu_heading_as_text_and_its_items_as_links(self):
		tab = navbar_manager.create_node("", "Recipe Tab")
		heading = navbar_manager.create_node(tab.name, "Recipe Heading")
		navbar_manager.create_node(heading.name, "Recipe Sub Link", "URL", "/recipe-sub-link")
		navbar_manager.create_node(heading.name, "Recipe Bare Entry")
		self.publish(PRODUCT_LISTING)
		html = self.render("en/products")
		menu = next(
			item for item in get_data_for(PRODUCT_LISTING, {})["menu"] if item["title"] == "Recipe Tab"
		)
		# only a top entry gets a link of its own when it has none set
		self.assertFalse(menu["is_heading"])
		self.assertTrue(menu["items"][0]["is_heading"])
		for title in ("Recipe Tab", "Recipe Heading", "Recipe Sub Link", "Recipe Bare Entry"):
			self.assertIn(title, html)
		self.assertIn(f'href="{menu["items"][0]["items"][0]["url"]}"', html)
		self.assertNotIn('href=""', html)
		self.assertNotIn('src=""', html)

	def test_bob_gets_every_block_of_the_page_type_by_default(self):
		reply = self.get_blocks(PRODUCT_DETAIL)
		self.assertTrue(reply.startswith("Add each block with edit_page"), reply)
		for name in ("header", "footer", "product_grid", "gallery", "buy_box"):
			self.assertIn(f"\n{name}: ", reply)
		self.assertNotIn("\nfilters: ", reply)
		self.assertIn("repeat(commera.related_products)", reply)

	def test_bob_gets_the_blocks_it_names(self):
		reply = self.get_blocks(PRODUCT_LISTING, names=["pagination", "product_grid", "pagination"])
		self.assertEqual(reply.count("\npagination: "), 1)
		self.assertIn("repeat(commera.products)", reply)
		self.assertNotIn("\nheader: ", reply)

	def test_a_block_of_another_page_type_is_refused_with_the_names_it_has(self):
		reply = self.get_blocks(HOME, names=["buy_box"])
		self.assertEqual(
			reply,
			"FAILED: the Home page has no block named buy_box. "
			"Its blocks: header, footer, product_grid, collections.",
		)

	def test_bob_gets_the_blocks_of_another_theme_page(self):
		reply = self.get_blocks(HOME, page=self.pages[PRODUCT_LISTING], names=["product_grid"])
		self.assertIn("repeat(commera.products)", reply)

	def test_the_tool_is_only_for_theme_pages_and_bob_is_told_to_use_it(self):
		tool = self.get_tool()
		self.assertTrue(tool.available(SimpleNamespace(page_id=self.pages[HOME])))
		other = frappe.get_doc({"doctype": "Builder Page", "page_title": "Not a theme page"}).insert()
		self.assertFalse(tool.available(SimpleNamespace(page_id=other.name)))
		reply = self.get_blocks(HOME, page=other.name)
		self.assertEqual(reply, f"FAILED: {other.name} is not a page of a Commera theme.")
		self.assertIn(f"call {GET_BLOCK}", get_agent_context(self.pages[HOME]))
