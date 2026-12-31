# Copyright (c) 2026, company@bwhstudios.com and Contributors

from unittest.mock import patch

import frappe
from frappe.utils.nestedset import get_root_of

from commera.api.admin.catalog import (
	create_category,
	get_category_choices,
	get_product,
	update_product,
)
from commera.catalog.category_tree import add_taxonomy_item_groups
from commera.catalog.collection_products import CATEGORY
from commera.catalog.product_taxonomy import CATEGORY_PREFIX, get_taxonomy
from commera.tests.test_admin_add_product import AddProductTestCase

SHIRTS = "aa-1-13-7"
POLOS = "aa-1-13-6"
T_SHIRTS = "aa-1-13-8"


def taxonomy_value(category_id):
	return f"{CATEGORY_PREFIX}{category_id}"


class TestCategoryTree(AddProductTestCase):
	def setUp(self):
		frappe.db.savepoint("category_tree_test")
		self.addCleanup(frappe.db.rollback, save_point="category_tree_test")
		super().setUp()

	def get_lineage(self, item_group):
		lineage = []
		root = get_root_of("Item Group")
		while item_group and item_group != root:
			group = frappe.db.get_value(
				"Item Group",
				item_group,
				["name", "custom_displayname", "is_group", "parent_item_group"],
				as_dict=True,
			)
			lineage.insert(0, group)
			item_group = group.parent_item_group
		return lineage

	def get_category_collections(self, item_group):
		return frappe.get_all(
			CATEGORY, filters={"title": item_group, "route_slug": ("is", "set")}, fields=["name", "title"]
		)

	def test_a_taxonomy_pick_files_its_whole_path_as_item_groups(self):
		item_template = self.add_product(category=taxonomy_value(SHIRTS))

		lineage = self.get_lineage(frappe.db.get_value("Item", item_template, "item_group"))
		self.assertEqual(
			[group.custom_displayname for group in lineage],
			["Apparel & Accessories", "Clothing", "Clothing Tops", "Shirts"],
		)
		self.assertEqual([group.is_group for group in lineage], [1, 1, 1, 0])

	def test_a_second_pick_reuses_the_levels_that_exist(self):
		shirts = add_taxonomy_item_groups(SHIRTS)
		t_shirts = add_taxonomy_item_groups(T_SHIRTS)

		self.assertEqual(
			frappe.db.get_value("Item Group", shirts, "parent_item_group"),
			frappe.db.get_value("Item Group", t_shirts, "parent_item_group"),
		)
		self.assertEqual(add_taxonomy_item_groups(SHIRTS), shirts)

	def test_a_name_taken_elsewhere_gets_its_parent_in_brackets(self):
		if not frappe.db.exists("Item Group", "Shirts"):
			self.make_group("Shirts")

		shirts = add_taxonomy_item_groups(SHIRTS)

		self.assertEqual(shirts, "Shirts (Clothing Tops)")
		self.assertEqual(frappe.db.get_value("Item Group", shirts, "custom_displayname"), "Shirts")

	def test_the_first_product_in_a_category_makes_its_flat_collection(self):
		first = self.add_product(category=taxonomy_value(SHIRTS))
		second = self.add_product(category=taxonomy_value(SHIRTS))

		item_group = frappe.db.get_value("Item", first, "item_group")
		[collection] = self.get_category_collections(item_group)
		self.assertEqual(frappe.db.get_value("Item Group", item_group, "custom_displayname"), "Shirts")
		self.assertIn(collection.name, get_product(first)["collections"])
		self.assertIn(collection.name, get_product(second)["collections"])

	def test_a_new_category_adds_its_collection_and_keeps_the_old_ones(self):
		item_template = self.add_product()
		before = get_product(item_template)["collections"]

		update_product(item_template, category=taxonomy_value(T_SHIRTS))

		item_group = frappe.db.get_value("Item", item_template, "item_group")
		[collection] = self.get_category_collections(item_group)
		self.assertEqual(frappe.db.get_value("Item Group", item_group, "custom_displayname"), "T-Shirts")
		self.assertCountEqual(get_product(item_template)["collections"], [*before, collection.name])

	def test_a_product_in_a_taxonomy_category_reports_it_as_its_product_type(self):
		filed = self.add_product(category=taxonomy_value(SHIRTS))
		own = self.add_product(category=create_category(f"Kites {self.suffix}", top_level=1)["name"])

		self.assertEqual(get_product(filed)["product_type"], SHIRTS)
		self.assertEqual(get_product(own)["product_type"], "")

	def test_a_created_category_sits_at_the_top_of_the_tree(self):
		title = f"Kites {self.suffix}"
		category = create_category(title, top_level=1)["name"]

		item_template = self.add_product(category=category)

		self.assertEqual(
			frappe.db.get_value("Item Group", category, "parent_item_group"), get_root_of("Item Group")
		)
		[collection] = self.get_category_collections(category)
		self.assertEqual(collection.title, category)
		self.assertIn(collection.name, get_product(item_template)["collections"])

	def test_a_new_category_needs_an_hsn_code_where_hsn_is_shown(self):
		with patch("commera.catalog.collections.is_hsn_shown", return_value=True):
			with self.assertRaises(frappe.ValidationError):
				create_category(f"Kites {self.suffix}", top_level=1)
			collection = create_category(f"Kite Sale {self.suffix}")["name"]

		self.assertTrue(frappe.db.exists("Item Group", collection))

	def test_a_taxonomy_category_takes_its_hsn_code(self):
		if not frappe.get_meta("Item Group").has_field("gst_hsn_code"):
			self.skipTest("India Compliance is not installed")
		hsn_code = get_taxonomy().categories[T_SHIRTS].hsn_code

		item_group = add_taxonomy_item_groups(T_SHIRTS)

		self.assertEqual(frappe.db.get_value("Item Group", item_group, "gst_hsn_code"), hsn_code)

	def test_search_offers_the_taxonomy_with_each_parent(self):
		choices = get_category_choices("shirts")["choices"]

		self.assertIn(
			{
				"value": taxonomy_value(SHIRTS),
				"name": "Shirts",
				"parent": "Clothing Tops",
				"has_children": True,
			},
			choices,
		)

	def test_a_filed_taxonomy_category_is_offered_as_its_item_group(self):
		shirts = add_taxonomy_item_groups(SHIRTS)

		choices = get_category_choices("shirts")["choices"]

		self.assertIn(
			{"value": shirts, "name": "Shirts", "parent": "Clothing Tops", "has_children": True}, choices
		)
		self.assertNotIn(taxonomy_value(SHIRTS), [choice["value"] for choice in choices])

	def test_browsing_goes_one_level_at_a_time(self):
		top = get_category_choices()
		apparel = next(choice for choice in top["choices"] if choice["name"] == "Apparel & Accessories")
		self.assertTrue(apparel["has_children"])

		level = get_category_choices(parent=apparel["value"])

		self.assertEqual(level["category"]["name"], "Apparel & Accessories")
		self.assertEqual(level["category"]["parent_value"], "")
		self.assertIn("Clothing", [choice["name"] for choice in level["choices"]])

	def make_group(self, label):
		group = frappe.new_doc("Item Group")
		group.item_group_name = label
		group.custom_displayname = label
		group.parent_item_group = get_root_of("Item Group")
		group.insert()
		return group.name
