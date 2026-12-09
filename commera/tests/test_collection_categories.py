# Copyright (c) 2026, company@bwhstudios.com and Contributors
# See license.txt


import frappe
from frappe.query_builder import DocType

from commera.api.admin.catalog import (
	add_products_to_collection,
	create_product,
	delete_product,
	remove_products_from_collection,
)
from commera.commera_ecommerce.doctype.commera_settings.navbar import navbar_manager
from commera.commera_ecommerce.doctype.ecommerce_category.ecommerce_category import get_menu_tree
from commera.patches import move_collections_into_ecommerce_categories
from commera.product_collections import (
	CATEGORY,
	COLLECTION_PRODUCT,
	STORE_COLLECTIONS,
	add_collection_products,
	add_store_collections_parent,
	get_category_for_item_group,
)
from commera.search.record_builder import build_category_search_records
from commera.tests.test_product_onboarding import ProductOnboardingTestCase


def get_menu_names(nodes=None):
	names = []
	for node in get_menu_tree() if nodes is None else nodes:
		names.append(node["name"])
		names.extend(get_menu_names(node["children"]))
	return names


class TestCollectionCategories(ProductOnboardingTestCase):
	def setUp(self):
		super().setUp()
		add_store_collections_parent()
		frappe.local.commera_storefront_menu = None

	def tearDown(self):
		frappe.local.commera_storefront_menu = None
		super().tearDown()

	def make_group(self, label, parent=STORE_COLLECTIONS, is_group=0):
		group = frappe.new_doc("Item Group")
		group.item_group_name = f"{label} {self.suffix}"
		group.custom_displayname = label
		group.parent_item_group = parent
		group.is_group = is_group
		group.insert()
		return group.name

	def make_product(self, item_groups):
		product = create_product(
			title=f"Collection Product {frappe.generate_hash(length=6)}", category=item_groups[0]
		)["name"]
		for item_group in item_groups[1:]:
			add_products_to_collection([product], get_category_for_item_group(item_group))
		return product

	def get_configurator(self, item_template):
		return frappe.db.get_value("Style Attribute Configurator", {"item_template": item_template})

	def get_products(self, category):
		return frappe.get_all(
			COLLECTION_PRODUCT,
			filters={"parenttype": CATEGORY, "parent": category},
			order_by="idx asc",
			pluck="product",
		)

	def clear_rows(self, categories):
		row = DocType(COLLECTION_PRODUCT)
		frappe.qb.from_(row).delete().where(row.parent.isin(categories)).run()

	def test_a_new_store_collection_gets_a_hidden_collection(self):
		group = self.make_group("Linen")

		category = frappe.db.get_value(
			CATEGORY, {"item_group": group}, ["display_name", "show_in_menu", "route_slug"], as_dict=True
		)

		self.assertEqual(category.display_name, "Linen")
		self.assertEqual(category.show_in_menu, 0)
		self.assertEqual(category.route_slug, frappe.scrub(group))

	def test_a_nested_collection_keeps_its_place_under_its_parent_group(self):
		women = self.make_group("Women", is_group=1)
		dresses = self.make_group("Dresses", parent=women)

		parent = frappe.db.get_value(CATEGORY, {"item_group": dresses}, "parent_ecommerce_category")

		self.assertEqual(parent, frappe.db.get_value(CATEGORY, {"item_group": women}, "name"))
		self.assertEqual(frappe.db.get_value(CATEGORY, parent, "is_group"), 1)

	def test_the_migration_turns_a_single_group_menu_entry_into_its_collection(self):
		group = self.make_group("Shirts", parent="All Item Groups")
		entry = navbar_manager.create_node("", f"Shirts tab {self.suffix}", "Item Group", [group]).name

		move_collections_into_ecommerce_categories.execute()

		self.assertEqual(frappe.db.get_value(CATEGORY, entry, "item_group"), group)
		self.assertEqual(frappe.db.count(CATEGORY, {"item_group": group}), 1)

	def test_a_group_two_entries_link_stays_a_separate_collection(self):
		group = self.make_group("Denim")
		first = navbar_manager.create_node("", f"Denim one {self.suffix}", "Item Group", [group]).name
		second = navbar_manager.create_node("", f"Denim two {self.suffix}", "Item Group", [group]).name

		move_collections_into_ecommerce_categories.execute()

		self.assertFalse(frappe.db.get_value(CATEGORY, first, "item_group"))
		self.assertFalse(frappe.db.get_value(CATEGORY, second, "item_group"))
		self.assertEqual(frappe.db.get_value(CATEGORY, {"item_group": group}, "show_in_menu"), 0)

	def test_the_migration_copies_each_products_collections_in_order_and_runs_twice_safely(self):
		tops = self.make_group("Tops")
		sale = self.make_group("Sale")
		first = self.make_product([tops, sale])
		second = self.make_product([sale])
		categories = [get_category_for_item_group(tops), get_category_for_item_group(sale)]
		self.clear_rows(categories)

		move_collections_into_ecommerce_categories.execute()
		move_collections_into_ecommerce_categories.execute()

		first_product, second_product = self.get_configurator(first), self.get_configurator(second)
		self.assertEqual(self.get_products(categories[0]), [first_product])
		self.assertEqual(self.get_products(categories[1]), [first_product, second_product])

	def test_the_migration_leaves_item_groups_alone(self):
		group = self.make_group("Scarves")
		self.make_product([group])
		before = frappe.get_all(
			"Item Group", fields=["name", "parent_item_group", "lft", "rgt"], order_by="name"
		)

		move_collections_into_ecommerce_categories.execute()

		after = frappe.get_all(
			"Item Group", fields=["name", "parent_item_group", "lft", "rgt"], order_by="name"
		)
		self.assertEqual(before, after)

	def test_a_hidden_collection_stays_out_of_the_menu_but_is_searchable(self):
		category = get_category_for_item_group(self.make_group("Hidden"))

		self.assertNotIn(category, get_menu_names())
		self.assertIn(category, [record["name"] for record in build_category_search_records([category])])

	def test_adding_and_removing_a_collection_moves_the_products_row(self):
		tops = self.make_group("Knits")
		sale = self.make_group("Clearance")
		product = self.make_product([tops])
		configurator = self.get_configurator(product)

		add_products_to_collection([product], get_category_for_item_group(sale))
		self.assertIn(configurator, self.get_products(get_category_for_item_group(sale)))

		remove_products_from_collection([product], get_category_for_item_group(sale))
		self.assertNotIn(configurator, self.get_products(get_category_for_item_group(sale)))
		self.assertEqual(self.get_products(get_category_for_item_group(tops)), [configurator])

	def test_a_hand_made_collection_keeps_its_rows_when_collections_change(self):
		tops = self.make_group("Tees")
		sale = self.make_group("Markdown")
		product = self.make_product([tops])
		configurator = self.get_configurator(product)
		hand_made = navbar_manager.create_node("", f"Summer Sale {self.suffix}").name
		add_collection_products({hand_made: [configurator]})

		add_products_to_collection([product], get_category_for_item_group(sale))

		self.assertEqual(self.get_products(hand_made), [configurator])

	def test_deleting_a_product_takes_it_out_of_every_collection(self):
		group = self.make_group("Socks")
		product = self.make_product([group])
		configurator = self.get_configurator(product)

		delete_product(product)

		self.assertFalse(frappe.db.exists(COLLECTION_PRODUCT, {"product": configurator}))

	def test_deleting_a_menu_entry_keeps_the_collections_under_it(self):
		group = self.make_group("Belts", parent="All Item Groups")
		entry = navbar_manager.create_node("", f"Belts tab {self.suffix}", "Item Group", [group]).name
		navbar_manager.mark_as_group(entry)
		hidden = frappe.new_doc(CATEGORY)
		hidden.category_name = f"Hidden belts {self.suffix}"
		hidden.display_name = "Hidden belts"
		hidden.parent_ecommerce_category = entry
		hidden.show_in_menu = 0
		hidden.insert()

		navbar_manager.delete_node(entry)

		self.assertFalse(frappe.db.exists(CATEGORY, entry))
		self.assertFalse(frappe.db.get_value(CATEGORY, hidden.name, "parent_ecommerce_category"))

	def test_the_menu_depth_limit_skips_hidden_collections(self):
		parent = None
		for level in range(5):
			category = frappe.new_doc(CATEGORY)
			category.category_name = f"Deep {level} {self.suffix}"
			category.display_name = f"Deep {level}"
			category.parent_ecommerce_category = parent
			category.is_group = 1
			category.show_in_menu = 0
			category.insert()
			parent = category.name

		self.assertEqual(frappe.db.count(CATEGORY, {"category_name": ["like", f"Deep % {self.suffix}"]}), 5)

	def test_two_collections_under_one_parent_need_different_names(self):
		parent = navbar_manager.create_node("", f"Parent {self.suffix}").name
		navbar_manager.create_node(parent, "Shoes")

		with self.assertRaises(frappe.ValidationError):
			navbar_manager.create_node(parent, "Shoes")
		other = navbar_manager.create_node("", f"Other {self.suffix}").name
		navbar_manager.create_node(other, "Shoes")
