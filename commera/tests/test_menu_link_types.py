# Copyright (c) 2026, company@bwhstudios.com and Contributors
# See license.txt

import frappe

from commera.api.admin import menus
from commera.api.admin.navigation import get_link_options
from commera.commera_ecommerce.doctype.commera_menu.commera_menu import (
	create_entry,
	create_menu,
	delete_subtree,
	get_menu_tree,
)
from commera.commera_ecommerce.doctype.commera_menu.menu_links import clear_menu_tree_cache
from commera.sdk.shop import get_menu_link
from commera.tests.test_menu_item_groups import find_node
from commera.tests.test_product_onboarding import SIZES, ProductOnboardingTestCase

PREFIX = "Test MLT"


class TestMenuLinkTypes(ProductOnboardingTestCase):
	def setUp(self):
		super().setUp()
		self.tag = frappe.generate_hash(length=8)
		self.tab_label = f"{PREFIX} Tab {self.tag}"
		self.menu = create_menu(f"{PREFIX} Menu {self.tag}", "Header").name
		self.addCleanup(delete_subtree, self.menu)
		tab_collection = self.make_collection("Tab")
		self.tab = create_entry(self.menu, self.tab_label, "Collection", tab_collection).name
		self.tab_slug = frappe.db.get_value("Commera Collection", tab_collection, "route_slug")
		self.configurator = self.variant.configurator
		frappe.local.commera_storefront_menu = None

	def tearDown(self):
		frappe.db.delete("Commera Collection", {"title": ["like", f"{PREFIX}%"]})
		frappe.db.delete("Shop Web Page", {"name": ["like", f"{PREFIX}%"]})
		frappe.local.commera_storefront_menu = None
		clear_menu_tree_cache()
		super().tearDown()

	def make_collection(self, label):
		collection = frappe.new_doc("Commera Collection")
		collection.title = f"{PREFIX} {label} {self.tag}"
		collection.insert()
		return collection.name

	def make_page(self, published):
		page = frappe.new_doc("Shop Web Page")
		page.name = f"{PREFIX} Page {self.tag}"
		page.published = published
		page.content = "<p>Returns within 30 days.</p>"
		return page.insert()

	def add_entry(self, link_type, link_target):
		menu = menus.add_node(self.menu, self.tab, f"{PREFIX} Entry", link_type, link_target)["menu"]
		return find_node(menu, self.tab)["children"][0]

	def get_storefront_entry(self, name):
		clear_menu_tree_cache()
		return find_node(get_menu_tree(self.menu, enabled_only=True), name)

	def publish(self, variant, route):
		variant.db_set({"is_published": 1, "route": route})

	def test_a_collection_opens_its_own_page(self):
		collection = self.make_collection("Summer")
		slug = frappe.db.get_value("Commera Collection", collection, "route_slug")

		entry = self.add_entry("Collection", collection)

		self.assertTrue(slug)
		self.assertEqual(entry["href"], f"/products?category={slug}")
		self.assertEqual(get_menu_link(entry, self.tab_slug), ("collection", slug))

	def test_a_disabled_collection_drops_off_the_storefront_menu(self):
		collection = self.make_collection("Old")
		entry = self.add_entry("Collection", collection)

		frappe.db.set_value("Commera Collection", collection, "enabled", 0)

		self.assertIsNone(self.get_storefront_entry(entry["name"]))
		self.assertIsNotNone(find_node(get_menu_tree(self.menu), entry["name"]))

	def test_a_product_with_nothing_published_is_hidden_from_shoppers_only(self):
		entry = self.add_entry("Product", self.configurator)

		self.assertIsNone(entry["href"])
		self.assertFalse(entry["link_resolved"])
		self.assertIsNone(self.get_storefront_entry(entry["name"]))

	def test_a_product_opens_its_first_published_colour(self):
		second = self.make_style_attribute_variant(dict(zip(SIZES, self.size_item_codes, strict=True)))
		self.publish(second, f"second-{self.tag}")
		self.publish(self.variant, f"first-{self.tag}")
		second.db_set("idx", 2)
		self.variant.db_set("idx", 1)

		entry = self.add_entry("Product", self.configurator)

		self.assertEqual(entry["href"], f"/products/first-{self.tag}")
		self.assertEqual(self.get_storefront_entry(entry["name"])["href"], f"/products/first-{self.tag}")
		self.assertEqual(get_menu_link(entry, self.tab_slug), ("product", f"first-{self.tag}"))

	def test_an_unpublished_colour_is_skipped(self):
		second = self.make_style_attribute_variant(dict(zip(SIZES, self.size_item_codes, strict=True)))
		self.publish(second, f"second-{self.tag}")
		self.variant.db_set({"idx": 1, "route": f"first-{self.tag}"})
		second.db_set("idx", 2)

		entry = self.add_entry("Product", self.configurator)

		self.assertEqual(entry["href"], f"/products/second-{self.tag}")

	def test_a_page_opens_only_once_published(self):
		page = self.make_page(published=0)
		entry = self.add_entry("Page", page.name)

		self.assertIsNone(self.get_storefront_entry(entry["name"]))

		page.db_set("published", 1)

		published = self.get_storefront_entry(entry["name"])
		self.assertEqual(published["href"], f"/page/{page.route}")
		self.assertEqual(get_menu_link(published, self.tab_slug), ("page", page.route))

	def test_a_hidden_entry_takes_its_children_with_it(self):
		entry = self.add_entry("Product", self.configurator)
		child = create_entry(entry["name"], f"{PREFIX} Child").name

		self.assertIsNone(self.get_storefront_entry(child))

	def test_each_new_link_type_needs_a_target(self):
		for link_type in ("Collection", "Product", "Page"):
			with self.subTest(link_type=link_type), self.assertRaises(frappe.ValidationError):
				self.add_entry(link_type, "")

	def test_switching_the_link_type_clears_the_old_target(self):
		entry = self.add_entry("Product", self.configurator)

		menus.update_node(entry["name"], link_type="URL", link_target="https://example.com")

		self.assertIsNone(frappe.db.get_value("Commera Menu", entry["name"], "link_product"))

	def test_the_picker_lists_collections_by_name_and_products_by_item_name(self):
		collection = self.make_collection("Linen")
		item_name = frappe.db.get_value("Item", self.item_template, "item_name")

		collections = get_link_options("Commera Collection", f"{PREFIX} Linen {self.tag}")
		products = get_link_options("Style Attribute Configurator", item_name)

		self.assertEqual(collections, [{"label": f"{PREFIX} Linen {self.tag}", "value": collection}])
		self.assertIn({"label": item_name, "value": self.configurator}, products)
