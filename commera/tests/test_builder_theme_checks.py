# Copyright (c) 2026, company@bwhstudios.com and Contributors
# See license.txt

"""The checks on a Builder theme page, and the tool that runs them for Bob."""

import unittest
from types import SimpleNamespace
from unittest.mock import patch

import frappe

from commera.builder_themes.agent_context import get_agent_context, get_legacy_agent_context
from commera.builder_themes.agent_tools import CHECK_PAGE, GET_BLOCK
from commera.builder_themes.cards import get_card
from commera.builder_themes.checks import check_page
from commera.builder_themes.listing import Listing
from commera.builder_themes.page_data import (
	get_collection_link,
	get_data_for,
	get_menu_link,
	get_product_shape,
)
from commera.builder_themes.pages import (
	HOME,
	PRODUCT_DETAIL,
	PRODUCT_LISTING,
	get_theme_pages,
	is_builder_installed,
)
from commera.builder_themes.schema import CARD, MENU_LINK, PAGE_KEYS, ROOT_KEY, get_page_schema
from commera.builder_themes.theme import create_builder_theme
from commera.tests.builder_turns import hold_edits, make_turn, offered
from commera.tests.test_product_details import ProductDetailPriceTestCase

THEME = "Test Checked Theme"


def block(element="div", *children, bind=None, attrs=None, repeat=None, visible=None, component=None):
	"""A Builder block as the editor saves it. `bind` maps a property to a key; text binds as innerHTML."""
	made = {"element": element, "blockId": frappe.generate_hash(length=8), "children": list(children)}
	if bind:
		made["dynamicValues"] = [
			{"key": key, "property": prop, "type": "key" if prop == "innerHTML" else "attribute"}
			for prop, key in bind.items()
		]
	if attrs:
		made["attributes"] = attrs
	if repeat:
		made["isRepeaterBlock"] = True
		made["dataKey"] = {"key": repeat, "property": "innerHTML", "type": "key"}
	if visible:
		made["visibilityCondition"] = {"key": visible, "comesFrom": "dataScript"}
	if component:
		made["extendedFromComponent"] = component
	return made


def instance(component: str, root: dict) -> dict:
	"""A component on a page, as the editor saves it: its children only point at the component's blocks."""

	def point_at(children):
		return [
			{
				"blockId": frappe.generate_hash(length=8),
				"referenceBlockId": child["blockId"],
				"isChildOfComponent": component,
				"children": point_at(child["children"]),
			}
			for child in children
		]

	return block(root["element"], *point_at(root["children"]), component=component)


def header():
	count = block("span", attrs={"data-commera-cart-count": ""})
	return block("a", count, bind={"href": "commera.shop.cart_url"})


def card():
	return block("a", block("p", bind={"innerHTML": "title"}), bind={"href": "url"})


def product_page(*extra):
	size = block("button", bind={"data-commera-size": "variant_id", "innerHTML": "name"})
	return block(
		"div",
		header(),
		block("h1", bind={"innerHTML": "commera.product.title"}),
		block("p", bind={"innerHTML": "commera.product.price"}),
		block("img", bind={"src": "commera.product.image"}),
		block("div", size, repeat="commera.product.sizes"),
		block("button", bind={"data-commera-add-to-cart": "commera.product.default_variant_id"}),
		block("p", attrs={"data-commera-cart-message": ""}),
		block("div", card(), repeat="commera.related_products"),
		*extra,
	)


def listing_page(*extra):
	value = block("a", bind={"href": "url", "innerHTML": "label"})
	return block(
		"div",
		header(),
		block("div", card(), repeat="commera.products"),
		block("div", block("div", value, repeat="values"), repeat="commera.filters"),
		block("div", block("a", bind={"href": "url"}), repeat="commera.sort_options"),
		block("a", bind={"href": "commera.pagination.next_url"}, visible="commera.pagination.has_next"),
		*extra,
	)


def messages(problems, warnings=False):
	return [problem.message for problem in problems if problem.is_warning == warnings]


class TestThemePageChecks(ProductDetailPriceTestCase):
	def assert_one_problem(self, problems, *words):
		found = messages(problems)
		self.assertEqual(len(found), 1, found)
		for word in words:
			self.assertIn(word, found[0])

	def test_the_declared_keys_are_the_keys_the_page_data_has(self):
		self.make_priced_variant("CHECKED", default_rate=100, sale_rate=80)
		for page_type in (HOME, PRODUCT_LISTING, PRODUCT_DETAIL):
			with self.subTest(page_type=page_type):
				data = {ROOT_KEY: get_data_for(page_type, {})}
				self.assert_same_keys(data, get_page_schema(page_type), page_type)

	def test_every_declared_shape_is_what_its_producer_returns(self):
		"""Full inputs, so no list is empty and no group is missing: a renamed key cannot hide."""
		rating = {"average": 4.5, "count": 2}
		card = {
			"title": "Shirt",
			"handle": "shirt",
			"image": "/a.jpg",
			"hover_image": "/b.jpg",
			"vendor": "V",
		}
		card |= {"color": "Red", "price": 80, "compare_at_price": 100, "currency": "USD", "available": True}
		color = {"name": "Red", "handle": "shirt-red", "selected": True, "available": True}
		variants = [{"id": f"SKU-{size}", "title": size, "price": 80, "available": True} for size in "SM"]
		product = card | {
			"description_html": "<p>Soft</p>",
			"images": ["/a.jpg"],
			"options": [{"name": "Colour", "values": [color | {"swatch": {"color": "#f00"}}]}],
			"variants": variants,
			"collection": {"title": "Shirts", "handle": "shirts"},
			"rating": rating,
		}
		listing = Listing({"colors": "Red", "has_discount": "1"})
		made = {
			"card": (get_card(card | {"rating": rating}), CARD),
			"product": (get_product_shape(product), PAGE_KEYS[PRODUCT_DETAIL]["product"]),
			"menu": (get_menu_link({"title": "Men", "url": "/men", "items": []}), MENU_LINK),
			"collection": (
				get_collection_link({"title": "Shirts", "handle": "shirts", "image": "/a.jpg"}),
				PAGE_KEYS[HOME]["collections"][0],
			),
			"filters": (
				listing.get_filters({"colors": [{"value": "Red", "count": 1}]}),
				PAGE_KEYS[PRODUCT_LISTING]["filters"],
			),
			"active_filters": (listing.get_active_filters(), PAGE_KEYS[PRODUCT_LISTING]["active_filters"]),
			"pagination": (listing.get_pagination(2), PAGE_KEYS[PRODUCT_LISTING]["pagination"]),
			"collections": (listing.get_collection_links(), PAGE_KEYS[PRODUCT_LISTING]["collections"]),
		}
		for name, (value, shape) in made.items():
			with self.subTest(name=name):
				self.assert_same_keys(value, shape, name, is_full=True)

	def assert_same_keys(self, value, shape, path, is_full=False):
		if isinstance(shape, list):
			self.assertIsInstance(value, list, path)
			self.assertTrue(value or not is_full, f"{path} is empty")
			for item in value:
				self.assert_same_keys(item, shape[0], f"{path}[]", is_full)
		elif isinstance(shape, dict) and (value is not None or is_full):
			self.assertEqual(set(value), set(shape), path)
			for key, item in value.items():
				# a menu link holds menu links without end: one level is enough
				if shape[key] != [shape]:
					self.assert_same_keys(item, shape[key], f"{path}.{key}", is_full)
		else:
			self.assertNotIsInstance(value, (list, dict), path)

	def test_a_complete_page_passes(self):
		self.assertEqual(check_page(PRODUCT_DETAIL, product_page()), [])
		self.assertEqual(check_page(PRODUCT_LISTING, listing_page()), [])
		home = block("div", header(), block("div", card(), repeat="commera.featured_products"))
		self.assertEqual(check_page(HOME, home), [])

	def test_an_empty_page_is_one_problem(self):
		self.assert_one_problem(check_page(HOME, block("div")), "empty")
		self.assert_one_problem(check_page(HOME, None), "empty")

	def test_a_wrong_key_names_its_block_and_the_close_key(self):
		wrong = block("p", bind={"innerHTML": "commera.product.titel"})
		problems = check_page(PRODUCT_DETAIL, product_page(wrong))
		self.assert_one_problem(problems, "'commera.product.titel'", "Did you mean 'commera.product.title'?")
		self.assertEqual(problems[0].block, wrong["blockId"])

	def test_a_key_of_another_page_type_is_wrong_here(self):
		wrong = block("p", bind={"innerHTML": "commera.product.title"})
		problems = check_page(HOME, block("div", header(), wrong))
		self.assert_one_problem(problems, "not a key of the Home page")

	def test_a_key_without_the_prefix_is_told_to_add_it(self):
		wrong = block("p", bind={"innerHTML": "shop.name"})
		problems = check_page(PRODUCT_DETAIL, product_page(wrong))
		self.assert_one_problem(problems, "bind 'commera.shop.name'")

	def test_a_key_commera_does_not_own_is_left_alone(self):
		own = block("p", bind={"innerHTML": "merchant_note"})
		props = block("p")
		props["dynamicValues"] = [
			{"key": "titel", "property": "innerHTML", "type": "key", "comesFrom": "props"}
		]
		self.assertEqual(check_page(PRODUCT_DETAIL, product_page(own, props)), [])

	def test_a_repeater_reads_only_its_items_keys(self):
		outside = block("p", bind={"innerHTML": "commera.shop.name"})
		typo = block("p", bind={"innerHTML": "pirce"})
		cards = block("div", block("div", card(), outside, typo), repeat="commera.related_products")
		found = messages(check_page(PRODUCT_DETAIL, product_page(cards)))
		self.assertEqual(len(found), 2, found)
		self.assertIn("reads only its item's keys", found[0])
		self.assertIn("Did you mean 'price'?", found[1])

	def test_a_list_or_a_group_cannot_be_bound_as_text(self):
		a_list = block("p", bind={"innerHTML": "commera.product.sizes"})
		a_group = block("p", bind={"innerHTML": "commera.product.collection"})
		found = messages(check_page(PRODUCT_DETAIL, product_page(a_list, a_group)))
		self.assertEqual(len(found), 2, found)
		self.assertIn("is a list", found[0])
		self.assertIn("Bind one of: title, url", found[1])

	def test_a_repeater_needs_a_list(self):
		wrong = block("div", block("p"), repeat="commera.product.title")
		self.assert_one_problem(check_page(PRODUCT_DETAIL, product_page(wrong)), "is not a list")

	def test_a_product_page_needs_its_buying_parts(self):
		page = block("div", header(), block("h1", bind={"innerHTML": "commera.product.title"}))
		found = messages(check_page(PRODUCT_DETAIL, page))
		self.assertEqual(len(found), 3, found)
		self.assertIn("price is not bound", found[0])
		self.assertIn("data-commera-add-to-cart", found[1])
		self.assertIn("data-commera-size", found[2])

	def test_a_typed_add_to_cart_attribute_does_not_count(self):
		page = product_page()
		button = next(child for child in page["children"] if child["element"] == "button")
		button["dynamicValues"] = []
		button["attributes"] = {"data-commera-add-to-cart": "SKU-1"}
		self.assert_one_problem(check_page(PRODUCT_DETAIL, page), "No working add-to-cart button")

	def test_a_listing_needs_products_and_pagination(self):
		found = messages(check_page(PRODUCT_LISTING, block("div", header(), block("h1"))))
		self.assertEqual(len(found), 2, found)
		self.assertIn("Repeat commera.products", found[0])
		self.assertIn("pagination", found[1])

	def test_cards_must_link_to_their_product(self):
		unlinked = block("div", block("p", bind={"innerHTML": "title"}), repeat="commera.featured_products")
		problems = check_page(HOME, block("div", header(), unlinked))
		self.assert_one_problem(problems, "'commera.featured_products' do not link")

	def test_missing_optional_parts_and_typed_links_are_warnings(self):
		page = block(
			"div",
			block("a", bind={"href": "commera.shop.cart_url"}),
			block("a", attrs={"href": "/products"}),
			block("a", attrs={"href": "https://example.com"}),
		)
		problems = check_page(HOME, page)
		self.assertEqual(messages(problems), [])
		found = messages(problems, warnings=True)
		self.assertEqual(len(found), 3, found)
		self.assertTrue(any("'/products' is typed in" in message for message in found))

	def test_older_binding_forms_are_read_as_builder_reads_them(self):
		page = product_page()
		cart = page["children"][0]
		cart["dynamicValues"] = []
		cart["dataKey"] = {"key": "commera.shop.cart_url", "property": "href", "type": "attribute"}
		self.assertEqual(check_page(PRODUCT_DETAIL, page), [])

		bare = block("p")
		bare["dynamicValues"] = ["commera.shop.nmae"]
		hidden = block("p")
		hidden["visibilityCondition"] = "commera.product.is_availble"
		found = messages(check_page(PRODUCT_DETAIL, product_page(bare, hidden)))
		self.assertEqual(len(found), 2, found)
		self.assertIn("Did you mean 'commera.shop.name'?", found[0])
		self.assertIn("Did you mean 'commera.product.is_available'?", found[1])

	def test_only_a_repeaters_first_child_counts(self):
		title = block("p", bind={"innerHTML": "title"})
		cards = block("div", title, card(), repeat="commera.featured_products")
		problems = check_page(HOME, block("div", header(), cards))
		self.assert_one_problem(problems, "'commera.featured_products' do not link")

	def test_a_repeater_on_props_keeps_the_page_keys(self):
		wrong = block("p", bind={"innerHTML": "commera.product.titel"})
		tabs = block("div", wrong, repeat="tabs")
		tabs["dataKey"]["comesFrom"] = "props"
		self.assert_one_problem(check_page(PRODUCT_DETAIL, product_page(tabs)), "'commera.product.titel'")

	def test_a_part_needs_a_link_not_only_its_key(self):
		tooltip = block("div", bind={"title": "commera.shop.cart_url"})
		home = block("div", tooltip, block("div", card(), repeat="commera.featured_products"))
		self.assert_one_problem(check_page(HOME, home), "No link to the cart")

		page = listing_page()
		page["children"][-1] = block("p", bind={"innerHTML": "commera.pagination.page"})
		self.assert_one_problem(check_page(PRODUCT_LISTING, page), "No pagination links")
		number = block("a", bind={"href": "url", "innerHTML": "number"})
		page["children"][-1] = block("div", number, repeat="commera.pagination.pages")
		self.assertEqual(check_page(PRODUCT_LISTING, page), [])

	def test_a_link_is_an_anchor_with_a_bound_href(self):
		products = block("div", card(), repeat="commera.featured_products")
		not_an_anchor = block("div", bind={"href": "commera.shop.cart_url"})
		self.assert_one_problem(
			check_page(HOME, block("div", not_an_anchor, products)), "No link to the cart"
		)
		styled = block("a")
		styled["dynamicValues"] = [{"key": "commera.shop.cart_url", "property": "href", "type": "style"}]
		self.assert_one_problem(check_page(HOME, block("div", styled, products)), "No link to the cart")

	def test_the_later_binding_of_a_property_is_the_one_that_counts(self):
		products = block("div", card(), repeat="commera.featured_products")
		link = block("a")
		link["dynamicValues"] = [
			{"key": f"commera.shop.{name}", "property": "href", "type": "attribute"}
			for name in ("cart_url", "home_url")
		]
		self.assert_one_problem(check_page(HOME, block("div", link, products)), "No link to the cart")
		link["dynamicValues"].reverse()
		self.assertEqual(messages(check_page(HOME, block("div", link, products))), [])

	def test_a_binding_stays_the_fallback_of_a_key_that_may_be_empty(self):
		products = block("div", card(), repeat="commera.featured_products")
		link = block("a")
		link["dynamicValues"] = [
			{"key": key, "property": "href", "type": "attribute"}
			for key in ("commera.shop.cart_url", "merchant_cart_url")
		]
		self.assertEqual(messages(check_page(HOME, block("div", link, products))), [])

	def test_a_repeaters_own_text_binding_is_not_rendered_so_not_checked(self):
		products = block("div", card(), repeat="commera.featured_products")
		products["dynamicValues"] = [{"key": "commera.shop.nmae", "property": "innerHTML", "type": "key"}]
		self.assertEqual(check_page(HOME, block("div", header(), products)), [])

	def test_custom_attributes_count(self):
		page = product_page()
		for child in page["children"]:
			if "data-commera-cart-message" in child.get("attributes", {}):
				child["customAttributes"] = child.pop("attributes")
		self.assertEqual(check_page(PRODUCT_DETAIL, page), [])


@unittest.skipUnless(is_builder_installed(), "Frappe Builder is not installed on this site")
class TestBobChecksThemePages(ProductDetailPriceTestCase):
	def setUp(self):
		super().setUp()
		self.addCleanup(frappe.db.rollback)
		create_builder_theme(THEME)
		self.pages = get_theme_pages(THEME)

	def get_tool(self):
		from builder.ai.agent.registry import build_default_registry

		return build_default_registry().get(CHECK_PAGE)

	def check(self, page_type, root, **args):
		return self.get_tool().handler(make_turn(self.pages[page_type], root).tool_context, args)

	def save_draft(self, page_type, root):
		frappe.db.set_value("Builder Page", self.pages[page_type], "draft_blocks", frappe.as_json([root]))

	def test_bob_gets_the_tool_only_on_a_theme_page(self):
		self.assertIn(CHECK_PAGE, offered(make_turn(self.pages[HOME])))
		other = frappe.get_doc({"doctype": "Builder Page", "page_title": "Not a theme page"}).insert()
		self.assertNotIn(CHECK_PAGE, offered(make_turn(other.name)))
		self.assertNotIn(CHECK_PAGE, offered(make_turn()))

	def test_a_chat_with_no_page_gets_the_tool_once_it_takes_a_theme_page(self):
		turn = make_turn()
		turn.workspace.take(turn.tool_context, self.pages[HOME])
		self.assertIn(CHECK_PAGE, offered(turn))
		turn.workspace.close(turn)

	def test_bob_calls_the_tool_through_the_turn(self):
		self.save_draft(PRODUCT_DETAIL, product_page())
		turn = make_turn(self.pages[PRODUCT_DETAIL], product_page())
		reply = turn.run_op({"tool_name": CHECK_PAGE, "args": {}})
		self.assertEqual(reply, "OK: the Product Detail page passes Commera's checks.")

	def test_a_chat_with_no_page_is_told_nothing_about_themes(self):
		self.assertIsNone(get_agent_context(None))

	def test_bob_is_told_to_check_before_it_finishes(self):
		self.assertIn(f"call {CHECK_PAGE}", get_agent_context(self.pages[HOME]))

	def test_bob_is_told_not_to_publish_empty_pages_or_assume_the_theme_is_live(self):
		guide = get_agent_context(self.pages[HOME])
		self.assertIn("Never publish an empty theme page", guide)
		self.assertIn("does not activate a draft theme", guide)

	def test_commera_workspace_provides_tools_and_supports_the_plugin_home(self):
		from builder.ai.agent.page.workspace import PageWorkspace
		from builder.ai.agent.registry import build_default_registry
		from builder.ai.agent.workspace import get_installed_workspaces, get_workspace_class

		from commera.builder_themes.agent_workspace import CommeraWorkspace

		self.assertEqual(frappe.get_hooks("builder_agent_tools", app_name="commera"), [])
		self.assertIn(CommeraWorkspace, get_installed_workspaces())
		self.assertTrue(issubclass(CommeraWorkspace, PageWorkspace))

		registry = build_default_registry()
		self.assertIsNotNone(registry.get(CHECK_PAGE))
		self.assertIsNotNone(registry.get(GET_BLOCK))

		if existing := frappe.db.get_value("Builder Plugin", {"plugin": "bwhtech/commera"}, "name"):
			frappe.db.set_value("Builder Plugin", existing, {"enabled": 1, "source_app": "commera"})
		else:
			frappe.get_doc(
				{
					"doctype": "Builder Plugin",
					"plugin": "bwhtech/commera",
					"source": "App",
					"source_app": "commera",
					"enabled": 1,
					"version": "1.0.0",
				}
			).insert()
		self.assertIs(get_workspace_class("bwhtech/commera"), CommeraWorkspace)

	def test_guide_context_runs_once_and_legacy_hook_falls_back_on_older_builder(self):
		from builder.ai.agent.context import GuideContext

		expected = get_agent_context(self.pages[HOME])
		guide = GuideContext(self.pages[HOME]).text(make_turn(self.pages[HOME]))
		self.assertEqual(guide.count(expected), 1)
		self.assertEqual(GuideContext(None).text(make_turn()), "")
		self.assertIsNone(get_legacy_agent_context(self.pages[HOME]))

		with patch("commera.builder_themes.agent_context.importlib.util.find_spec", return_value=None):
			self.assertEqual(get_legacy_agent_context(self.pages[HOME]), expected)

	def test_the_tool_checks_this_turns_edits_not_the_saved_page(self):
		self.save_draft(PRODUCT_DETAIL, product_page())
		wrong = block("p", bind={"innerHTML": "commera.product.titel"})
		reply = self.check(PRODUCT_DETAIL, product_page(wrong))
		self.assertTrue(reply.startswith("FAILED: 1 to fix on the Product Detail page"), reply)
		self.assertIn(f"- block {wrong['blockId']}: 'commera.product.titel'", reply)

	def test_the_tool_checks_another_theme_page_as_saved(self):
		self.save_draft(PRODUCT_LISTING, listing_page())
		reply = self.check(HOME, block("div"), page=self.pages[PRODUCT_LISTING])
		self.assertEqual(reply, "OK: the Product Listing page passes Commera's checks.")

	def test_the_tool_checks_the_edits_held_for_another_theme_page(self):
		listing = self.pages[PRODUCT_LISTING]
		turn = make_turn(self.pages[HOME], block("div"))
		hold_edits(turn, listing, listing_page())
		reply = self.get_tool().handler(turn.tool_context, {"page": listing})
		self.assertEqual(reply, "OK: the Product Listing page passes Commera's checks.")

	def test_warnings_alone_do_not_fail(self):
		page = product_page(block("a", attrs={"href": "/cart"}))
		reply = self.check(PRODUCT_DETAIL, page)
		self.assertTrue(reply.startswith("OK: the Product Detail page has no problems."), reply)
		self.assertIn("'/cart' is typed in", reply)

	def test_a_page_outside_every_theme_is_refused(self):
		other = frappe.get_doc({"doctype": "Builder Page", "page_title": "Not a theme page"}).insert()
		reply = self.check(HOME, block("div"), page=other.name)
		self.assertEqual(reply, f"FAILED: {other.name} is not a page of a Commera theme.")
		self.assertTrue(self.check(HOME, block("div"), page="no such page").startswith("FAILED:"))

	def test_a_component_is_checked_with_the_page(self):
		wrong = block("p", bind={"innerHTML": "commera.shop.nmae"})
		root = block("div", header(), wrong)
		component = self.make_component("Checked Header", root)
		page = product_page()
		page["children"][0] = instance(component, root)
		reply = self.check(PRODUCT_DETAIL, page)
		self.assertTrue(reply.startswith("FAILED: 1 to fix"), reply)
		self.assertIn(f"- block {wrong['blockId']} of component {component}: 'commera.shop.nmae'", reply)

	def test_an_instance_with_no_children_publishes_empty(self):
		root = block("div", header())
		page = product_page()
		page["children"][0] = block("div", component=self.make_component("Checked Empty Header", root))
		self.assertIn("No link to the cart", self.check(PRODUCT_DETAIL, page))

	def make_component(self, name, root):
		component = {"doctype": "Builder Component", "component_name": name, "block": frappe.as_json(root)}
		return frappe.get_doc(component).insert().name

	def test_an_instance_is_checked_with_what_the_page_changes_on_it(self):
		root = block("div", header(), block("p", bind={"innerHTML": "commera.shop.nmae"}))
		component = self.make_component("Checked Shop Name", root)

		def rebound(key):
			"""The component on a page, which binds its name block to another key."""
			placed = instance(component, root)
			placed["children"][1]["dynamicValues"] = [{"key": key, "property": "innerHTML", "type": "key"}]
			return placed

		page = product_page()
		page["children"][0] = rebound("commera.shop.name")
		self.assertEqual(
			self.check(PRODUCT_DETAIL, page), "OK: the Product Detail page passes Commera's checks."
		)
		page["children"][0] = rebound("commera.shop.nam")
		self.assertIn("'commera.shop.nam' is not a key", self.check(PRODUCT_DETAIL, page))

	def test_a_component_is_checked_in_each_place_it_is_used(self):
		root = card()
		component = self.make_component("Checked Card", root)
		home = block(
			"div",
			header(),
			block("div", instance(component, root), repeat="commera.featured_products"),
			block("div", instance(component, root), repeat="commera.sale_products"),
		)
		self.assertEqual(self.check(HOME, home), "OK: the Home page passes Commera's checks.")
		home["children"].append(block("div", instance(component, root), repeat="commera.footer"))
		self.assertIn("'url' is not a key of an item of 'commera.footer'", self.check(HOME, home))

	def test_a_page_the_user_cannot_read_does_not_show_its_role(self):
		other = frappe.get_doc({"doctype": "Builder Page", "page_title": "Not a theme page"}).insert()
		user = frappe.get_doc(
			{"doctype": "User", "email": "no-builder@example.com", "first_name": "No Builder"}
		).insert(ignore_permissions=True)
		frappe.set_user(user.name)
		self.addCleanup(frappe.set_user, "Administrator")
		for page in (self.pages[PRODUCT_LISTING], other.name):
			reply = self.check(HOME, block("div"), page=page)
			self.assertEqual(reply, f"FAILED: you cannot read page {page}.")

	def test_an_instance_pinned_to_a_version_is_checked_as_that_version(self):
		wrong = block("div", header(), block("p", bind={"innerHTML": "commera.shop.nmae"}))
		component = self.make_component("Checked Pinned Header", wrong)
		right = block("div", header(), block("p", bind={"innerHTML": "commera.shop.name"}))
		version = frappe.get_doc(
			{
				"doctype": "Builder Snapshot",
				"reference_doctype": "Builder Component",
				"reference_name": component,
				"snapshot_type": "Component Version",
				"data": frappe.as_json({"block": frappe.as_json(right)}),
			}
		).insert()
		page = product_page()
		page["children"][0] = instance(component, wrong)
		self.assertIn("'commera.shop.nmae'", self.check(PRODUCT_DETAIL, page))
		page["children"][0] = {**instance(component, right), "componentVersion": version.name}
		self.assertEqual(
			self.check(PRODUCT_DETAIL, page), "OK: the Product Detail page passes Commera's checks."
		)
		page["children"][0] = {**instance(component, wrong), "componentVersion": "a version that is gone"}
		self.assertIn("'commera.shop.nmae'", self.check(PRODUCT_DETAIL, page))
