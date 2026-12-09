# Copyright (c) 2026, company@bwhstudios.com and Contributors
# See license.txt

import frappe

from commera.api.admin.navigation import get_link_options
from commera.commera_ecommerce.doctype.commera_settings.navbar import navbar_manager
from commera.commera_ecommerce.doctype.ecommerce_category.ecommerce_category import (
	clear_menu_tree_cache,
	get_menu_tree,
)
from commera.patches import link_menu_entries_to_collections
from commera.product_collections import get_category_for_item_group
from commera.sdk.shop import get_menu_link
from commera.tests import delete_menu_entries
from commera.tests.test_menu_item_groups import find_node
from commera.tests.test_product_onboarding import SIZES, ProductOnboardingTestCase

PREFIX = "Test MLT"


class TestMenuLinkTypes(ProductOnboardingTestCase):
	def setUp(self):
		super().setUp()
		self.tag = frappe.generate_hash(length=8)
		self.tab_label = f"{PREFIX} Tab {self.tag}"
		self.tab = navbar_manager.create_node("", self.tab_label).name
		self.tab_slug = frappe.db.get_value("Ecommerce Category", self.tab, "route_slug")
		self.configurator = self.variant.configurator
		frappe.local.commera_storefront_menu = None

	def tearDown(self):
		delete_menu_entries({"category_name": ["like", f"{PREFIX}%"]})
		frappe.db.delete("Shop Web Page", {"name": ["like", f"{PREFIX}%"]})
		frappe.local.commera_storefront_menu = None
		clear_menu_tree_cache()
		super().tearDown()

	def make_collection(self, label, item_group=None, parent=None):
		collection = frappe.new_doc("Ecommerce Category")
		collection.category_name = f"{PREFIX} {label} {self.tag}"
		collection.display_name = label
		collection.show_in_menu = 0
		collection.item_group = item_group
		collection.parent_ecommerce_category = parent
		collection.insert()
		return collection.name

	def make_page(self, published):
		page = frappe.new_doc("Shop Web Page")
		page.name = f"{PREFIX} Page {self.tag}"
		page.published = published
		page.content = "<p>Returns within 30 days.</p>"
		return page.insert()

	def add_entry(self, link_type, link_target):
		menu = navbar_manager.add_node(self.tab, f"{PREFIX} Entry", link_type, link_target)["menu"]
		return find_node(menu, self.tab)["children"][0]

	def get_storefront_entry(self, name):
		clear_menu_tree_cache()
		return find_node(get_menu_tree(enabled_only=True), name)

	def publish(self, variant, route):
		variant.db_set({"is_published": 1, "route": route})

	def test_a_collection_with_a_blank_slug_opens_its_item_groups_inside_the_tab(self):
		group_slug = frappe.db.get_value(
			"Ecommerce Category", get_category_for_item_group(self.item_group), "route_slug"
		)
		collection = self.make_collection("Shirts", self.item_group)
		frappe.db.set_value("Ecommerce Category", collection, "route_slug", "")

		entry = self.add_entry("Collection", collection)

		self.assertEqual(entry["link_label"], "Shirts")
		self.assertEqual(entry["item_groups"], [self.item_group])
		self.assertEqual(entry["href"], f"/products?category={self.tab_slug}&subcategory={group_slug}")

	def test_a_collection_covers_the_item_groups_of_its_sub_collections(self):
		collection = self.make_collection("Tops", self.item_group)
		self.make_collection("Shirts", "All Item Groups", parent=collection)

		entry = self.add_entry("Collection", collection)

		self.assertEqual(entry["item_groups"], [self.item_group, "All Item Groups"])

	def test_a_collection_opens_its_own_page(self):
		collection = self.make_collection("Summer", self.item_group)
		slug = frappe.db.get_value("Ecommerce Category", collection, "route_slug")

		entry = self.add_entry("Collection", collection)

		self.assertTrue(slug)
		self.assertEqual(entry["href"], f"/products?category={slug}")
		self.assertEqual(get_menu_link(entry, self.tab_slug), ("collection", slug))

	def test_a_disabled_collection_drops_off_the_storefront_menu(self):
		collection = self.make_collection("Old", self.item_group)
		entry = self.add_entry("Collection", collection)

		frappe.db.set_value("Ecommerce Category", collection, "enabled", 0)

		self.assertIsNone(self.get_storefront_entry(entry["name"]))
		self.assertIsNotNone(find_node(get_menu_tree(), entry["name"]))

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
		child = navbar_manager.create_node(entry["name"], f"{PREFIX} Child").name

		self.assertIsNone(self.get_storefront_entry(child))

	def test_each_new_link_type_needs_a_target(self):
		for link_type in ("Collection", "Product", "Page"):
			with self.subTest(link_type=link_type), self.assertRaises(frappe.ValidationError):
				self.add_entry(link_type, "")

	def test_switching_the_link_type_clears_the_old_target(self):
		entry = self.add_entry("Product", self.configurator)

		navbar_manager.update_node(entry["name"], link_type="URL", link_target="https://example.com")

		self.assertIsNone(frappe.db.get_value("Ecommerce Category", entry["name"], "link_product"))

	def test_the_picker_lists_collections_by_name_and_products_by_item_name(self):
		collection = self.make_collection("Linen", self.item_group)
		item_name = frappe.db.get_value("Item", self.item_template, "item_name")

		collections = get_link_options("Ecommerce Category", f"{PREFIX} Linen {self.tag}")
		products = get_link_options("Style Attribute Configurator", item_name)

		self.assertEqual(collections, [{"label": "Linen", "value": collection}])
		self.assertIn({"label": item_name, "value": self.configurator}, products)

	def test_the_patch_points_single_group_entries_at_their_collection(self):
		collection = get_category_for_item_group(self.item_group)
		single = self.add_entry("Item Group", [self.item_group])
		several = navbar_manager.create_node(
			self.tab, f"{PREFIX} Several", "Item Group", [self.item_group, "All Item Groups"]
		).name

		link_menu_entries_to_collections.execute()
		link_menu_entries_to_collections.execute()

		menu = get_menu_tree()
		converted = find_node(menu, single["name"])
		self.assertEqual((converted["link_type"], converted["collection"]), ("Collection", collection))
		self.assertEqual(
			converted["href"],
			f"/products?category={frappe.db.get_value('Ecommerce Category', collection, 'route_slug')}",
		)
		self.assertEqual(converted["item_groups"], single["item_groups"])
		self.assertEqual(find_node(menu, several)["link_type"], "Item Group")
