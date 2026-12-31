# Copyright (c) 2026, company@bwhstudios.com and Contributors
# See license.txt


import frappe

from commera.api.admin.catalog import (
	add_products_to_collection,
	create_product,
	delete_product,
	remove_products_from_collection,
)
from commera.catalog.collection_products import (
	CATEGORY,
	COLLECTION_PRODUCT,
	STORE_COLLECTIONS,
	add_category_collection,
	add_collection_products,
	add_store_collections_parent,
)
from commera.search.record_builder import build_category_search_records
from commera.tests.test_product_onboarding import ProductOnboardingTestCase


class TestCollectionCategories(ProductOnboardingTestCase):
	def setUp(self):
		super().setUp()
		add_store_collections_parent()
		frappe.local.commera_storefront_menu = None

	def tearDown(self):
		frappe.local.commera_storefront_menu = None
		super().tearDown()

	def make_group(self, label, parent=STORE_COLLECTIONS):
		group = frappe.new_doc("Item Group")
		group.item_group_name = f"{label} {self.suffix}"
		group.custom_displayname = label
		group.parent_item_group = parent
		group.insert()
		return group.name

	def make_product(self, item_groups):
		product = create_product(
			title=f"Collection Product {frappe.generate_hash(length=6)}", category=item_groups[0]
		)["name"]
		for item_group in item_groups[1:]:
			add_products_to_collection([product], add_category_collection(item_group))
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

	def test_a_new_store_collection_gets_a_collection_titled_after_it(self):
		group = self.make_group("Linen")

		category = frappe.db.get_value(CATEGORY, {"title": group}, ["enabled", "route_slug"], as_dict=True)

		self.assertEqual(category.enabled, 1)
		self.assertEqual(category.route_slug, frappe.scrub(group))

	def test_a_collection_no_menu_links_is_searchable(self):
		category = add_category_collection(self.make_group("Hidden"))

		self.assertIn(category, [record["name"] for record in build_category_search_records([category])])

	def test_adding_and_removing_a_collection_moves_the_products_row(self):
		tops = self.make_group("Knits")
		sale = self.make_group("Clearance")
		product = self.make_product([tops])
		configurator = self.get_configurator(product)

		add_products_to_collection([product], add_category_collection(sale))
		self.assertIn(configurator, self.get_products(add_category_collection(sale)))

		remove_products_from_collection([product], add_category_collection(sale))
		self.assertNotIn(configurator, self.get_products(add_category_collection(sale)))
		self.assertEqual(self.get_products(add_category_collection(tops)), [configurator])

	def test_a_hand_made_collection_keeps_its_rows_when_collections_change(self):
		tops = self.make_group("Tees")
		sale = self.make_group("Markdown")
		product = self.make_product([tops])
		configurator = self.get_configurator(product)
		hand_made = frappe.get_doc({"doctype": CATEGORY, "title": f"Summer Sale {self.suffix}"}).insert().name
		add_collection_products({hand_made: [configurator]})

		add_products_to_collection([product], add_category_collection(sale))

		self.assertEqual(self.get_products(hand_made), [configurator])

	def test_deleting_a_product_takes_it_out_of_every_collection(self):
		group = self.make_group("Socks")
		product = self.make_product([group])
		configurator = self.get_configurator(product)

		delete_product(product)

		self.assertFalse(frappe.db.exists(COLLECTION_PRODUCT, {"product": configurator}))
