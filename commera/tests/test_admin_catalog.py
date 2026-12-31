# Copyright (c) 2026, company@bwhstudios.com and Contributors
# Tests for the whole-product operations in api/admin/catalog.py: what delete_product refuses and
# what a refusal costs, and whether filing a product under a collection moves the storefront too.

import os
from unittest.mock import patch

import frappe
from erpnext.stock.doctype.stock_entry.stock_entry_utils import make_stock_entry
from frappe.utils.nestedset import get_root_of

from commera.api.admin.catalog import (
	add_products_to_collection,
	create_collection,
	create_product,
	delete_collection,
	delete_product,
	get_attribute_values,
	get_categories,
	get_collection_detail,
	get_collections,
	get_pricing_rows,
	get_product,
	get_products,
	get_top_products,
	list_collections,
	remove_products_from_collection,
	rename_collection,
	save_product_options,
	update_product,
)
from commera.catalog.collection_products import (
	CATEGORY,
	STORE_COLLECTIONS,
	add_category_collection,
	add_first_collection,
	add_store_collections_parent,
	get_product_collections,
)
from commera.catalog.collections import get_collection_product_counts
from commera.catalog.listing import get_product_chain
from commera.catalog.option_rules import (
	DEFAULT_OPTION_ATTRIBUTE,
	DEFAULT_OPTION_VALUE,
	DEFAULT_SIZE_VALUE,
	SIZE_ATTRIBUTE,
)
from commera.catalog.options import add_missing_attribute_values
from commera.catalog.swatches import CACHE_KEY as SWATCH_CACHE_KEY
from commera.catalog.swatches import COLOUR_ATTRIBUTE, DEFAULT_SWATCHES
from commera.patches import add_products_to_their_collection, move_collections_under_store_collections
from commera.platform.roles import COMMERA_ADMIN
from commera.tests.test_order_access import make_staff_user
from commera.tests.test_product_onboarding import ProductOnboardingTestCase


class DeleteProductTestCase(ProductOnboardingTestCase):
	def setUp(self):
		super().setUp()
		self.colour_attribute = self.make_named_attribute("Colour", ["Crimson", "Teal"])
		self.written_files = []

	def tearDown(self):
		# The DB rolls back with the test; the bytes under public/files do not.
		for path in self.written_files:
			if os.path.exists(path):
				os.remove(path)
		super().tearDown()

	def make_named_attribute(self, label, values):
		attribute = frappe.new_doc("Item Attribute")
		attribute.attribute_name = f"Deletion {label} {self.suffix}"
		for value in values:
			attribute.append("item_attribute_values", {"attribute_value": value, "abbr": value[:3].upper()})
		attribute.insert()
		return attribute.name

	def add_product(self, title=None):
		return create_product(
			title=title or f"Deletion Product {frappe.generate_hash(length=6).upper()}",
			category=self.item_group,
			options=[
				{"attribute": self.colour_attribute, "values": ["Crimson"]},
				{"attribute": "Size", "values": ["S", "M"]},
			],
		)["name"]

	def add_photo(self, variant_name):
		"""A real file on disk, attached the way the dashboard attaches one, so a delete that ran
		too early would take the bytes with it."""
		file_doc = frappe.new_doc("File")
		file_doc.file_name = f"deletion-{frappe.generate_hash(length=8)}.txt"
		# Identical content would be deduplicated onto one file_url and one set of bytes.
		file_doc.content = frappe.generate_hash(length=32)
		file_doc.is_private = 0
		file_doc.attached_to_doctype = "Style Attribute Variant"
		file_doc.attached_to_name = variant_name
		file_doc.insert()
		self.written_files.append(file_doc.get_full_path())

		frappe.get_doc("Style Attribute Variant", variant_name).add_images([file_doc.file_url])
		return file_doc

	def order_item(self, item_code):
		"""A Sales Order Item row against the size, which is what makes a product historical. Written
		as a child row on its own so the test needs no customer, company or fiscal year."""
		frappe.get_doc(
			{
				"doctype": "Sales Order Item",
				"parenttype": "Sales Order",
				"parentfield": "items",
				"parent": f"ZZ-DELETION-ORDER-{frappe.generate_hash(length=8)}",
				"item_code": item_code,
				"item_name": item_code,
				"qty": 1,
				"rate": 10,
				"uom": "Nos",
				"conversion_factor": 1,
				"delivery_date": frappe.utils.nowdate(),
			}
		).db_insert()


class TestDeleteProduct(DeleteProductTestCase):
	def test_a_never_touched_product_leaves_nothing_behind(self):
		item_template = self.add_product()
		chain = get_product_chain(item_template)
		self.assertTrue(chain["variants"])
		self.assertTrue(chain["item_codes"])

		delete_product(item_template)

		self.assertFalse(frappe.db.exists("Item", item_template))
		for item_code in chain["item_codes"]:
			self.assertFalse(frappe.db.exists("Item", item_code))
		for variant_name in chain["variants"]:
			self.assertFalse(frappe.db.exists("Style Attribute Variant", variant_name))
		for configurator in chain["configurators"]:
			self.assertFalse(frappe.db.exists("Style Attribute Configurator", configurator))
		self.assertFalse(
			frappe.db.exists(
				"Color Size Item",
				{"parent": ["in", chain["variants"]], "parenttype": "Style Attribute Variant"},
			)
		)

	def test_an_ordered_product_is_refused_with_its_photos_untouched(self):
		"""The refusal has to fire before anything is destroyed. delete_doc runs on_trash and the
		attachment sweep BEFORE it checks links, and a rolled-back delete does not put the bytes back."""
		item_template = self.add_product()
		chain = get_product_chain(item_template)
		photo = self.add_photo(chain["variants"][0])
		self.order_item(chain["item_codes"][0])

		with self.assertRaises(frappe.ValidationError) as refusal:
			delete_product(item_template)

		self.assertIn("ordered", str(refusal.exception))
		self.assertIn("Archive", str(refusal.exception))
		self.assertTrue(frappe.db.exists("Item", item_template))
		self.assertTrue(frappe.db.exists("File", photo.name))
		self.assertTrue(os.path.exists(photo.get_full_path()))

	def test_a_viewed_product_is_refused_in_words_rather_than_as_a_link_error(self):
		"""Storefront Analytics Event.item_code is a plain Link to Item that hooks.py does not ignore on
		delete, so a merely-viewed product is link-blocked - and raw LinkExistsError explains nothing."""
		item_template = self.add_product()
		chain = get_product_chain(item_template)
		photo = self.add_photo(chain["variants"][0])
		frappe.get_doc(
			{
				"doctype": "Storefront Analytics Event",
				"event": "view_item",
				"session_id": frappe.generate_hash(length=10),
				"item_code": chain["item_codes"][0],
			}
		).insert(ignore_permissions=True)

		with self.assertRaises(frappe.ValidationError) as refusal:
			delete_product(item_template)

		# Asserted first: this is the case that used to reach the delete loop, so it is the one that
		# proves the photos outlive a refusal - the ordered case was always caught before anything ran.
		self.assertTrue(os.path.exists(photo.get_full_path()))
		self.assertTrue(frappe.db.exists("File", photo.name))
		self.assertNotIsInstance(refusal.exception, frappe.LinkExistsError)
		self.assertIn("viewed", str(refusal.exception))
		self.assertIn("Archive", str(refusal.exception))
		self.assertTrue(frappe.db.exists("Item", item_template))


class TestProductStatusFilter(DeleteProductTestCase):
	def setUp(self):
		super().setUp()
		self.published_product = self.add_product()
		self.unpublished_product = self.add_product()
		self.archived_product = self.add_product()
		for item_template, is_published in (
			(self.published_product, 1),
			(self.unpublished_product, 0),
			(self.archived_product, 0),
		):
			for variant_name in get_product_chain(item_template)["variants"]:
				frappe.db.set_value("Style Attribute Variant", variant_name, "is_published", is_published)
		frappe.db.set_value("Item", self.archived_product, "disabled", 1)

	def list_products(self, **filters):
		listed = get_products(collection=add_category_collection(self.item_group), **filters)
		return {product["name"] for product in listed["products"]}, listed["total"]

	def test_a_product_with_no_published_option_is_unpublished(self):
		self.assertEqual(
			self.list_products(disabled=0, published=0), ({self.unpublished_product, self.item_template}, 2)
		)

	def test_a_product_with_a_published_option_is_published(self):
		self.assertEqual(self.list_products(disabled=0, published=1), ({self.published_product}, 1))

	def test_no_published_filter_lists_every_product(self):
		self.assertEqual(
			self.list_products(),
			(
				{self.published_product, self.unpublished_product, self.archived_product, self.item_template},
				4,
			),
		)
		self.assertEqual(self.list_products(disabled=1), ({self.archived_product}, 1))


class TestProductList(DeleteProductTestCase):
	"""The Products list sorts and filters on what a product's sizes add up to, across every page."""

	def setUp(self):
		super().setUp()
		self.cheap = self.add_listed_product("Cheap", price=100, stock=(10, 0))
		self.dear = self.add_listed_product("Dear", price=300, sale_price=250, stock=(20, 20))
		self.unstocked = self.add_listed_product("Unstocked", price=200)

	def add_listed_product(self, name, price, sale_price=None, stock=()):
		item_template = create_product(
			title=f"List {self.suffix} {name}",
			category=self.item_group,
			options=[
				{"attribute": self.colour_attribute, "values": ["Crimson"]},
				{"attribute": "Size", "values": ["S", "M"]},
			],
			price=price,
			sale_price=sale_price,
		)["name"]
		item_codes = sorted(get_product_chain(item_template)["item_codes"])
		for item_code, quantity in zip(item_codes, stock, strict=False):
			if quantity:
				make_stock_entry(item_code=item_code, qty=quantity, to_warehouse=self.warehouse, rate=10)
		return item_template

	def list_products(self, **kwargs):
		return get_products(search=f"List {self.suffix}", **kwargs)

	def list_names(self, **kwargs):
		return [product["name"] for product in self.list_products(**kwargs)["products"]]

	def test_the_pricing_list_breaks_modified_ties_by_name(self):
		# Options saved in one bulk update share `modified`; without a unique key the pages overlap.
		with patch.object(frappe, "get_all", wraps=frappe.get_all) as get_all:
			get_pricing_rows(search=f"List {self.suffix}", page_length=1)
		orders = [
			call.kwargs["order_by"]
			for call in get_all.call_args_list
			if call.args == ("Style Attribute Variant",)
		]
		self.assertEqual(orders, ["modified desc, name desc"])

	def test_a_sort_on_price_or_stock_runs_across_every_page(self):
		for sort_by, ascending in (
			("price", [self.cheap, self.unstocked, self.dear]),
			("stock", [self.unstocked, self.cheap, self.dear]),
		):
			pages = [
				self.list_names(sort_by=sort_by, sort_order="asc", start=start, page_length=1)
				for start in range(3)
			]
			self.assertEqual([names[0] for names in pages], ascending)
			self.assertEqual(self.list_names(sort_by=sort_by, sort_order="desc"), ascending[::-1])

	def test_a_sort_on_the_title_runs_in_the_database(self):
		self.assertEqual(
			self.list_names(sort_by="title", sort_order="asc"), [self.cheap, self.dear, self.unstocked]
		)
		self.assertEqual(self.list_products(sort_by="title", page_length=1)["total"], 3)

	def test_each_row_says_which_variants_ran_out_and_the_struck_through_price(self):
		rows = {product["name"]: product for product in self.list_products()["products"]}

		self.assertEqual(
			{key: rows[self.cheap][key] for key in ("stock", "variants_out", "stock_status", "compare_at")},
			{"stock": 10, "variants_out": 1, "stock_status": "low", "compare_at": None},
		)
		self.assertEqual(
			{key: rows[self.dear][key] for key in ("price_from", "compare_at", "stock_status")},
			{"price_from": 250, "compare_at": 300, "stock_status": "in_stock"},
		)
		self.assertEqual(rows[self.unstocked]["stock_status"], "out")

	def test_the_stock_filter_counts_only_matching_products(self):
		out = self.list_products(conditions=[["stock_status", "=", "out"]])
		self.assertEqual(([row["name"] for row in out["products"]], out["total"]), ([self.unstocked], 1))

		needs_stock = self.list_products(conditions=[["stock_status", "in", ["low", "out"]]], page_length=1)
		self.assertEqual(needs_stock["total"], 2)

	def test_the_collection_filter_reads_every_collection_a_product_is_in(self):
		other = create_collection(f"List Collection {self.suffix}")["name"]
		add_products_to_collection([self.dear], other)

		self.assertEqual(self.list_names(conditions=[["collection", "=", other]]), [self.dear])
		self.assertEqual(
			set(self.list_names(conditions=frappe.as_json([["collection", "not in", [other]]]))),
			{self.cheap, self.unstocked},
		)

	def test_the_not_published_count_follows_the_search_and_filters(self):
		self.assertEqual(self.list_products()["tab_counts"], {"unpublished": 3})
		out = self.list_products(conditions=[["stock_status", "=", "out"]])
		self.assertEqual(out["tab_counts"], {"unpublished": 1})
		update_product(self.dear, disabled=1)
		self.assertEqual(self.list_products(disabled=1)["tab_counts"], {"unpublished": 2})

	def test_an_unknown_filter_or_sort_is_refused(self):
		for kwargs in (
			{"conditions": [["disabled", "=", 1]]},
			{"conditions": [["stock_status", "=", "plenty"]]},
			{"conditions": [["stock_status", "like", "%out%"]]},
			{"sort_by": "creation"},
			{"sort_by": "creation", "conditions": [["stock_status", "=", "out"]]},
		):
			with self.assertRaises(frappe.ValidationError):
				self.list_products(**kwargs)


class TestColourSwatchFallback(ProductOnboardingTestCase):
	def test_a_colour_without_a_swatch_gets_its_dot_from_its_name(self):
		if not frappe.db.exists("Item Attribute", COLOUR_ATTRIBUTE):
			frappe.get_doc({"doctype": "Item Attribute", "attribute_name": COLOUR_ATTRIBUTE}).insert()
		attribute = frappe.get_doc("Item Attribute", COLOUR_ATTRIBUTE)
		if "Lilac" not in [row.attribute_value for row in attribute.item_attribute_values]:
			attribute.append("item_attribute_values", {"attribute_value": "Lilac", "abbr": "LILAC"})
			attribute.save()
		frappe.db.delete("Swatch", {"attribute": COLOUR_ATTRIBUTE, "attribute_value": "Lilac"})
		frappe.cache.hdel(SWATCH_CACHE_KEY, COLOUR_ATTRIBUTE)

		lilac = next(row for row in get_attribute_values(COLOUR_ATTRIBUTE) if row["value"] == "Lilac")
		self.assertEqual(lilac["color"], DEFAULT_SWATCHES["lilac"])


class TestProductCollection(DeleteProductTestCase):
	def setUp(self):
		super().setUp()
		self.item_template = self.add_product()
		self.own_collection = add_category_collection(self.item_group)
		self.other_group = self.make_item_group()
		self.other_collection = add_category_collection(self.other_group)
		self.plain_collection = create_collection(f"Plain {self.suffix}")["name"]

	def make_item_group(self):
		item_group = frappe.new_doc("Item Group")
		item_group.item_group_name = f"Deletion Group {frappe.generate_hash(length=6).upper()}"
		item_group.parent_item_group = add_store_collections_parent()
		item_group.is_group = 0
		item_group.custom_displayname = item_group.item_group_name
		item_group.insert()
		return item_group.name

	def get_variant_collections(self):
		return frappe.get_all(
			"Style Attribute Variant",
			filters={"name": ["in", get_product_chain(self.item_template)["variants"]]},
			pluck="item_group",
		)

	def get_collections(self):
		return get_product(self.item_template)["collections"]

	def get_legacy_rows(self):
		return get_product_collections([self.item_template]).get(self.item_template, [])

	def test_a_new_product_starts_in_its_categorys_collection(self):
		self.assertEqual(self.get_collections(), [self.own_collection])
		self.assertEqual(get_product(self.item_template)["category"], self.item_group)

	def test_adding_a_collection_keeps_the_others_and_the_category(self):
		add_products_to_collection([self.item_template], self.other_collection)

		self.assertCountEqual(self.get_collections(), [self.own_collection, self.other_collection])
		self.assertEqual(frappe.db.get_value("Item", self.item_template, "item_group"), self.item_group)
		self.assertEqual(set(self.get_variant_collections()), {self.item_group})
		self.assertEqual(self.get_legacy_rows(), [self.item_group, self.other_group])
		listed = get_products(collection=self.other_collection)["products"]
		self.assertEqual([product["name"] for product in listed], [self.item_template])
		self.assertEqual(get_collection_product_counts([self.other_collection]), {self.other_collection: 1})

	def test_a_product_can_leave_every_collection_and_keep_its_category(self):
		remove_products_from_collection([self.item_template], self.own_collection)

		self.assertEqual(self.get_collections(), [])
		self.assertEqual(self.get_legacy_rows(), [])
		self.assertEqual(frappe.db.get_value("Item", self.item_template, "item_group"), self.item_group)

	def test_a_collection_without_an_item_group_writes_no_old_rows(self):
		add_products_to_collection([self.item_template], self.plain_collection)

		self.assertIn(self.plain_collection, self.get_collections())
		self.assertEqual(self.get_legacy_rows(), [self.item_group])

	def test_the_product_screen_replaces_the_collections(self):
		update_product(self.item_template, collections=[self.other_collection, self.plain_collection])
		self.assertCountEqual(self.get_collections(), [self.other_collection, self.plain_collection])
		self.assertEqual(self.get_legacy_rows(), [self.other_group])

		update_product(self.item_template, collections=[])
		self.assertEqual(self.get_collections(), [])
		self.assertEqual(frappe.db.get_value("Item", self.item_template, "item_group"), self.item_group)

	def test_changing_the_category_adds_its_collection_and_keeps_the_rest(self):
		update_product(self.item_template, category=self.other_group)

		self.assertEqual(frappe.db.get_value("Item", self.item_template, "item_group"), self.other_group)
		self.assertEqual(set(self.get_variant_collections()), {self.other_group})
		self.assertCountEqual(
			self.get_collections(),
			[self.own_collection, frappe.db.get_value(CATEGORY, {"title": self.other_group}, "name")],
		)

	def test_a_new_product_can_start_in_several_collections(self):
		item_template = create_product(
			title=f"Several {frappe.generate_hash(length=6).upper()}",
			category=self.item_group,
			collections=[self.other_collection, self.plain_collection],
		)["name"]

		self.assertCountEqual(
			get_product(item_template)["collections"],
			[self.own_collection, self.other_collection, self.plain_collection],
		)
		self.assertEqual(frappe.db.get_value("Item", item_template, "item_group"), self.item_group)

	def test_a_new_category_makes_its_item_group_and_its_collection(self):
		category = f"Fresh Category {self.suffix}"
		item_template = create_product(
			title=f"Fresh {frappe.generate_hash(length=6).upper()}", category=category, new_category=category
		)["name"]

		collection = frappe.db.get_value(CATEGORY, {"title": category}, ["name", "route_slug"], as_dict=True)
		self.assertEqual(frappe.db.get_value("Item Group", category, "parent_item_group"), STORE_COLLECTIONS)
		self.assertEqual(collection.route_slug, frappe.scrub(category))
		self.assertEqual(get_product(item_template)["collections"], [collection.name])

	def test_creating_a_collection_makes_no_item_group(self):
		before = frappe.db.count("Item Group")

		create_collection(f"No Group {self.suffix}")

		self.assertEqual(frappe.db.count("Item Group"), before)

	def test_every_writer_refuses_what_is_not_a_collection(self):
		for move in (
			lambda: add_products_to_collection([self.item_template], "No Such Collection"),
			lambda: update_product(
				self.item_template, collections=[self.other_collection, "No Such Collection"]
			),
			lambda: update_product(self.item_template, category="All Item Groups"),
		):
			with self.assertRaises(frappe.ValidationError):
				move()
		self.assertEqual(self.get_collections(), [self.own_collection])

	def test_the_picker_offers_collections_by_title(self):
		options = get_collections(search_text=f"Plain {self.suffix}")

		self.assertEqual(options, [{"value": self.plain_collection, "label": f"Plain {self.suffix}"}])

	def test_a_desk_edit_of_the_item_group_leaves_the_collections(self):
		item = frappe.get_doc("Item", self.item_template)
		item.item_group = self.other_group
		item.save()

		self.assertEqual(self.get_collections(), [self.own_collection])
		self.assertEqual(frappe.db.get_value("Item", self.item_template, "item_group"), self.other_group)

	def test_a_discount_on_a_secondary_collection_applies_to_the_product(self):
		discount = frappe.new_doc("Commera Discount")
		discount.append(
			"targets", {"role": "Applies To", "target_type": "Item Group", "target": self.other_group}
		)
		size = frappe._dict(
			item_code=get_product_chain(self.item_template)["item_codes"][0], item_group=self.item_group
		)
		self.assertFalse(discount.has_target_match(size, "Applies To"))

		add_products_to_collection([self.item_template], self.other_collection)
		self.assertTrue(discount.has_target_match(size, "Applies To"))

	@patch("commera.patches.add_products_to_their_collection.enqueue_full_rebuild")
	def test_the_patch_files_existing_products_under_their_item_group(self, enqueue_full_rebuild):
		frappe.db.delete("Product Collection", {"parenttype": "Item", "parent": self.item_template})

		add_products_to_their_collection.execute()
		add_products_to_their_collection.execute()

		self.assertEqual(self.get_legacy_rows(), [self.item_group])
		enqueue_full_rebuild.assert_called_once()


class TestSaveProductOptions(DeleteProductTestCase):
	def setUp(self):
		super().setUp()
		self.item_template = create_product(
			title=f"Options Product {frappe.generate_hash(length=6).upper()}",
			category=self.item_group,
			options=[
				{"attribute": self.colour_attribute, "values": ["Crimson"]},
				{"attribute": "Size", "values": ["S", "M"]},
			],
			price=500,
			sale_price=400,
		)["name"]

	def get_sizes(self):
		product = get_product(self.item_template)
		return {
			variant["option"]: {size["size"]: size for size in variant["sizes"]}
			for variant in product["variants"]
		}

	def test_a_title_frappe_reserves_is_kept_as_typed(self):
		for title in ("Item", "New Item", f"New Item {self.suffix}"):
			with self.subTest(title=title):
				name = create_product(
					title=title,
					category=self.item_group,
					options=[{"attribute": self.colour_attribute, "values": ["Crimson", "Teal"]}],
				)["name"]

				self.assertEqual(get_product(name)["title"], title)
				variant_titles = frappe.get_all("Item", filters={"variant_of": name}, pluck="item_name")
				self.assertCountEqual(variant_titles, [f"{title} - Crimson", f"{title} - Teal"])
				pages = frappe.get_all(
					"Style Attribute Variant", filters={"item_style": name}, pluck="display_name"
				)
				self.assertCountEqual(pages, variant_titles)
				with self.assertRaisesRegex(frappe.DuplicateEntryError, f"called {title} already"):
					create_product(title=title, category=self.item_group)

	def test_a_reserved_title_leaves_room_for_its_prefix(self):
		with self.assertRaisesRegex(frappe.ValidationError, "Use 124 characters or fewer"):
			create_product(title="New Item ".ljust(125, "x"), category=self.item_group)
		title = "New Item ".ljust(124, "x")
		name = create_product(title=title, category=self.item_group)["name"]
		self.assertEqual(get_product(name)["title"], title)

	def test_a_new_size_joins_its_option_in_size_order_at_the_option_price(self):
		size_order = ["S", "M", "L", "XL"]
		add_missing_attribute_values(SIZE_ATTRIBUTE, size_order)
		attribute = frappe.get_doc("Item Attribute", SIZE_ATTRIBUTE)
		ranks = {value: idx for idx, value in enumerate(size_order)}
		attribute.item_attribute_values.sort(
			key=lambda row: ranks.get(row.attribute_value.upper(), len(ranks))
		)
		for idx, row in enumerate(attribute.item_attribute_values, start=1):
			row.idx = idx
		attribute.save()

		save_product_options(self.item_template, add=[{"option": "Crimson", "size": "XL"}])
		save_product_options(self.item_template, add=[{"option": "Crimson", "size": "L"}])

		crimson = self.get_sizes()["Crimson"]
		self.assertEqual(list(crimson), size_order)
		self.assertEqual((crimson["L"]["default_rate"], crimson["L"]["sale_rate"]), (500, 400))

	def test_the_product_lists_sparse_sizes_in_the_size_attribute_order(self):
		save_product_options(
			self.item_template, add=[{"option": "Teal", "size": "L"}, {"option": "Teal", "size": "S"}]
		)

		product = get_product(self.item_template)
		self.assertEqual(product["size_order"], ["S", "M", "L"])
		self.assertEqual([size["size"] for size in product["variants"][1]["sizes"]], ["S", "L"])

	def test_a_new_size_skips_a_compare_at_saved_below_the_price(self):
		frappe.db.set_value(
			"Item Price",
			{"price_list": self.default_price_list, "item_code": ["in", self.get_item_codes()]},
			"price_list_rate",
			300,
		)

		save_product_options(self.item_template, add=[{"option": "Crimson", "size": "L"}])

		large = self.get_sizes()["Crimson"]["L"]
		self.assertEqual((large["default_rate"], large["sale_rate"]), (None, 400))

	def get_item_codes(self):
		return [size["item_code"] for sizes in self.get_sizes().values() for size in sizes.values()]

	def test_sizes_are_named_after_the_product_not_the_item_code(self):
		save_product_options(self.item_template, add=[{"option": "Teal", "size": "M"}])
		book = create_product(
			title=f"Book {frappe.generate_hash(length=6).upper()}", category=self.item_group
		)

		names = frappe.get_all("Item", filters={"variant_of": self.item_template}, pluck="item_name")
		self.assertEqual(
			sorted(names),
			[f"{self.item_template} - {option}" for option in ("Crimson - M", "Crimson - S", "Teal - M")],
		)
		self.assertEqual(
			frappe.get_all("Item", filters={"variant_of": book["name"]}, pluck="item_name"), [book["name"]]
		)

	def test_a_new_option_gets_its_own_storefront_row(self):
		result = save_product_options(self.item_template, add=[{"option": "Teal", "size": "M"}])

		self.assertEqual(result["created"], 1)
		teal = self.get_sizes()["Teal"]
		self.assertEqual(list(teal), ["M"])
		self.assertEqual(teal["M"]["sale_rate"], 400)

	def test_a_removed_size_is_disabled_and_comes_back_as_the_same_item(self):
		medium = self.get_sizes()["Crimson"]["M"]["item_code"]

		result = save_product_options(self.item_template, remove=[{"option": "Crimson", "size": "M"}])

		self.assertEqual(result["disabled"], 1)
		self.assertEqual(list(self.get_sizes()["Crimson"]), ["S"])
		self.assertEqual(frappe.db.get_value("Item", medium, "disabled"), 1)

		result = save_product_options(self.item_template, add=[{"option": "Crimson", "size": "M"}])

		self.assertEqual((result["created"], result["restored"]), (0, 1))
		self.assertEqual(self.get_sizes()["Crimson"]["M"]["item_code"], medium)
		self.assertEqual(frappe.db.get_value("Item", medium, "disabled"), 0)

	def test_a_grid_opened_before_another_save_cannot_undo_it(self):
		save_product_options(self.item_template, add=[{"option": "Teal", "size": "S"}])

		save_product_options(self.item_template, add=[{"option": "Crimson", "size": "L"}])

		self.assertEqual(list(self.get_sizes()["Teal"]), ["S"])

	def test_an_option_with_every_size_removed_is_emptied_and_unpublished(self):
		save_product_options(self.item_template, add=[{"option": "Teal", "size": "S"}])
		teal_row = next(
			variant["name"]
			for variant in get_product(self.item_template)["variants"]
			if variant["option"] == "Teal"
		)
		self.add_photo(teal_row)
		frappe.db.set_value("Style Attribute Variant", teal_row, "is_published", 1)

		save_product_options(self.item_template, remove=[{"option": "Teal", "size": "S"}])

		self.assertEqual(self.get_sizes()["Teal"], {})
		self.assertEqual(frappe.db.get_value("Style Attribute Variant", teal_row, "is_published"), 0)

	def test_removing_every_variant_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			save_product_options(
				self.item_template,
				remove=[{"option": "Crimson", "size": "S"}, {"option": "Crimson", "size": "M"}],
			)
		self.assertEqual(set(self.get_sizes()["Crimson"]), {"S", "M"})


class TestFirstOption(DeleteProductTestCase):
	def setUp(self):
		super().setUp()
		self.book = create_product(
			title=f"First Option Book {frappe.generate_hash(length=6).upper()}",
			category=self.item_group,
			price=500,
			sale_price=400,
		)["name"]
		self.single_item = frappe.get_all("Item", filters={"variant_of": self.book}, pluck="name")[0]

	def placeholder(self):
		return [{"option": DEFAULT_OPTION_VALUE, "size": DEFAULT_SIZE_VALUE}]

	def get_sizes(self):
		return {
			variant["option"]: {size["size"]: size for size in variant["sizes"]}
			for variant in get_product(self.book)["variants"]
		}

	def listed_item_codes(self):
		return {size["item_code"] for sizes in self.get_sizes().values() for size in sizes.values()}

	def enabled_item_codes(self):
		return set(frappe.get_all("Item", filters={"variant_of": self.book, "disabled": 0}, pluck="name"))

	def add_colours(self):
		return save_product_options(
			self.book,
			add=[{"option": "Crimson", "size": "S"}, {"option": "Teal", "size": "S"}],
			remove=self.placeholder(),
			option_attribute=self.colour_attribute,
		)

	def test_a_product_without_history_takes_its_first_colour_at_its_price(self):
		result = self.add_colours()

		product = get_product(self.book)
		self.assertEqual(product["option_attribute"], self.colour_attribute)
		self.assertEqual((result["created"], result["disabled"]), (2, 1))
		sizes = self.get_sizes()
		self.assertEqual(set(sizes), {"Crimson", "Teal"})
		for option in ("Crimson", "Teal"):
			self.assertEqual(
				(sizes[option]["S"]["default_rate"], sizes[option]["S"]["sale_rate"]), (500, 400)
			)
		self.assertEqual(frappe.db.get_value("Item", self.single_item, "disabled"), 1)
		self.assertEqual(self.enabled_item_codes(), self.listed_item_codes())

	def test_stock_and_orders_stay_on_the_single_item_that_goes_off_sale(self):
		make_stock_entry(item_code=self.single_item, qty=5, to_warehouse=self.warehouse, rate=100)
		self.order_item(self.single_item)

		self.add_colours()

		self.assertEqual(frappe.db.get_value("Item", self.single_item, "disabled"), 1)
		self.assertEqual(
			frappe.db.get_value(
				"Bin", {"item_code": self.single_item, "warehouse": self.warehouse}, "actual_qty"
			),
			5,
		)
		self.assertTrue(frappe.db.exists("Sales Order Item", {"item_code": self.single_item}))
		self.assertEqual({size["stock"] for size in self.get_sizes()["Crimson"].values()}, {0})
		self.assertEqual(self.get_sizes()["Teal"]["S"]["sale_rate"], 400)
		self.assertEqual(self.enabled_item_codes(), self.listed_item_codes())

	def test_sizes_alone_keep_the_hidden_option(self):
		save_product_options(
			self.book,
			add=[
				{"option": DEFAULT_OPTION_VALUE, "size": "S"},
				{"option": DEFAULT_OPTION_VALUE, "size": "M"},
			],
			remove=self.placeholder(),
		)

		self.assertEqual(get_product(self.book)["option_attribute"], DEFAULT_OPTION_ATTRIBUTE)
		standard = self.get_sizes()[DEFAULT_OPTION_VALUE]
		self.assertEqual(list(standard), ["S", "M"])
		self.assertEqual((standard["M"]["default_rate"], standard["M"]["sale_rate"]), (500, 400))
		self.assertEqual(frappe.db.get_value("Item", self.single_item, "disabled"), 1)
		self.assertEqual(self.enabled_item_codes(), self.listed_item_codes())

	def test_a_product_that_already_varies_cannot_switch_its_option(self):
		self.add_colours()
		other_attribute = self.make_named_attribute("Pattern", ["Plain"])

		with self.assertRaises(frappe.ValidationError):
			save_product_options(
				self.book, add=[{"option": "Plain", "size": "S"}], option_attribute=other_attribute
			)
		self.assertEqual(get_product(self.book)["option_attribute"], self.colour_attribute)

	def test_size_is_not_an_option_axis(self):
		with self.assertRaises(frappe.ValidationError):
			save_product_options(self.book, add=[{"option": "S", "size": "S"}], option_attribute="Size")
		self.assertEqual(get_product(self.book)["option_attribute"], DEFAULT_OPTION_ATTRIBUTE)


class TestStoreCategories(DeleteProductTestCase):
	def add_item_group(self, name, parent=None, is_group=0):
		if frappe.db.exists("Item Group", name):
			return name
		item_group = frappe.new_doc("Item Group")
		item_group.item_group_name = name
		item_group.parent_item_group = parent or get_root_of("Item Group")
		item_group.is_group = is_group
		item_group.insert()
		return item_group.name

	def get_parent(self, item_group):
		return frappe.db.get_value("Item Group", item_group, "parent_item_group")

	def empty_store_collections(self):
		for name in frappe.get_all(
			"Item Group", filters={"parent_item_group": add_store_collections_parent()}, pluck="name"
		):
			item_group = frappe.get_doc("Item Group", name)
			item_group.parent_item_group = get_root_of("Item Group")
			item_group.save()

	def get_store_collections(self):
		return frappe.get_all("Item Group", filters={"parent_item_group": STORE_COLLECTIONS}, pluck="name")

	def test_a_new_store_starts_with_a_category_named_for_what_it_sells(self):
		self.empty_store_collections()

		add_first_collection("Fashion")

		self.assertEqual(self.get_store_collections(), ["Clothing"])
		self.assertIn("Clothing", get_categories())
		self.assertEqual(self.get_parent("Clothing"), STORE_COLLECTIONS)

	def test_the_category_picker_leaves_out_empty_groups_outside_store_collections(self):
		raw_material = self.add_item_group("Raw Material")
		store_group = self.add_item_group(f"Store Group {self.suffix}", parent=add_store_collections_parent())

		for item_group in (raw_material, STORE_COLLECTIONS):
			self.assertNotIn(item_group, get_categories(search_text=item_group))
		self.assertEqual(get_categories(search_text=store_group), [store_group])

	def test_a_group_a_product_is_filed_under_outside_store_collections_is_offered(self):
		"""The demo install files products under Ecommerce Website, and a desk edit can pick any leaf group."""
		outside = self.add_item_group(f"Outside Branch {self.suffix}", is_group=1)
		filed = self.add_item_group(f"Filed Outside {self.suffix}", parent=outside)
		create_product(title=f"Filed Product {self.suffix}", category=filed)

		self.assertEqual(get_categories(search_text=filed), [filed])
		self.assertEqual(get_categories(search_text=self.item_group), [self.item_group])

	def test_the_patch_moves_product_groups_and_leaves_erpnext_groups(self):
		self.add_product()
		branch = self.add_item_group(f"Patch Branch {self.suffix}", is_group=1)
		leaf = self.add_item_group(f"Patch Leaf {self.suffix}", parent=branch)
		products = self.add_item_group("Products")
		products_parent = self.get_parent(products)
		for category in (leaf, products):
			create_product(title=f"Patch Product {frappe.generate_hash(length=6).upper()}", category=category)

		move_collections_under_store_collections.execute()
		moved = frappe.get_all(
			"Item Group", fields=["name", "parent_item_group", "lft", "rgt"], order_by="name"
		)
		move_collections_under_store_collections.execute()

		self.assertEqual(self.get_parent(self.item_group), STORE_COLLECTIONS)
		self.assertEqual(self.get_parent(branch), STORE_COLLECTIONS)
		self.assertEqual(self.get_parent(leaf), branch)
		self.assertEqual(self.get_parent(products), products_parent)
		self.assertEqual(
			frappe.get_all("Item Group", fields=["name", "parent_item_group", "lft", "rgt"], order_by="name"),
			moved,
		)
		self.assertIn(leaf, get_categories(search_text=leaf))
		self.assertNotIn(products, get_categories(search_text=products))


class TestEditCollection(DeleteProductTestCase):
	def setUp(self):
		super().setUp()
		self.collection = create_collection(f"Edit Collection {self.suffix}")["name"]

	def add_product_to_collection(self):
		item_template = self.add_product()
		add_products_to_collection([item_template], self.collection)
		return item_template

	def test_a_new_collection_is_listed(self):
		listed = list_collections(search=f"Edit Collection {self.suffix}")["collections"]
		self.assertEqual([row["name"] for row in listed], [self.collection])

	def test_creating_a_collection_reports_it(self):
		with patch("commera.api.admin.catalog.telemetry.capture") as capture:
			create_collection(f"Reported {self.suffix}")

		capture.assert_called_once_with("collection_created")

	def test_a_rename_keeps_the_products(self):
		item_template = self.add_product_to_collection()
		title = f"Renamed Collection {self.suffix}"

		self.assertEqual(rename_collection(self.collection, title), {"name": self.collection, "title": title})

		self.assertEqual(get_collection_detail(self.collection)["title"], title)
		self.assertEqual(
			[
				product["name"]
				for product in get_collection_detail(self.collection)["products"]
				if product["in_collection"]
			],
			[item_template],
		)

	def test_a_taken_name_is_refused(self):
		taken = create_collection(f"Taken Collection {self.suffix}")["title"]

		with self.assertRaises(frappe.DuplicateEntryError):
			rename_collection(self.collection, taken)
		with self.assertRaises(frappe.DuplicateEntryError):
			create_collection(taken)

	def test_collections_are_listed_flat_from_a_to_z(self):
		zebra = create_collection(f"Zebra {self.suffix}")["name"]
		apple = create_collection(f"Apple {self.suffix}")["name"]

		options = get_collections(search_text=self.suffix)

		self.assertEqual(
			[option["value"] for option in options if option["value"] in (zebra, apple)], [apple, zebra]
		)
		self.assertEqual(
			next(option for option in options if option["value"] == apple)["label"], f"Apple {self.suffix}"
		)

	def test_products_in_the_collection_come_first_then_a_to_z(self):
		zebra = self.add_product(f"Zebra {self.suffix}")
		apple = self.add_product(f"Apple {self.suffix}")
		mango = self.add_product(f"Mango {self.suffix}")
		add_products_to_collection([zebra], self.collection)

		detail = get_collection_detail(self.collection, search=self.suffix)

		self.assertEqual(
			[(product["name"], product["in_collection"]) for product in detail["products"]],
			[(zebra, True), (apple, False), (mango, False)],
		)
		self.assertEqual((detail["count"], detail["total"]), (1, 3))

	def test_show_more_reads_the_next_products(self):
		names = [self.add_product(f"{letter} Paged {self.suffix}") for letter in "ABC"]

		first = get_collection_detail(self.collection, search=self.suffix, page_length=2)
		rest = get_collection_detail(self.collection, search=self.suffix, start=2, page_length=2)

		self.assertEqual([product["name"] for product in first["products"]], names[:2])
		self.assertEqual([product["name"] for product in rest["products"]], names[2:])
		self.assertEqual(first["total"], 3)

	def test_a_collection_with_products_is_deleted_and_the_products_stay(self):
		item_template = self.add_product_to_collection()

		delete_collection(self.collection)

		self.assertFalse(frappe.db.exists(CATEGORY, self.collection))
		self.assertTrue(frappe.db.exists("Item", item_template))

	def test_deleting_a_mirrored_collection_drops_the_old_rows(self):
		item_template = self.add_product()
		mirror = add_category_collection(self.item_group)

		delete_collection(mirror)

		self.assertEqual(get_product_collections([item_template]).get(item_template, []), [])
		self.assertEqual(frappe.db.get_value("Item", item_template, "item_group"), self.item_group)


class TestProductSalesAccess(ProductOnboardingTestCase):
	"""Sales figures come from Sales Orders, so Item read alone must not reveal them."""

	def setUp(self):
		super().setUp()
		self.addCleanup(frappe.set_user, "Administrator")

	def test_an_item_reader_without_sales_order_read_gets_no_sales(self):
		frappe.set_user(make_staff_user("Item Manager"))

		with self.assertRaises(frappe.PermissionError):
			get_top_products()
		self.assertIsNone(get_product(self.item_template)["recent_sales"])

	def test_product_and_home_sales_only_count_permitted_orders(self):
		from commera.tests.test_admin_customers import make_customer, make_webshop_order

		item_code = get_product_chain(self.item_template)["item_codes"][0]
		visible = make_webshop_order(make_customer(), item_code, qty=2, submit=True)
		make_webshop_order(make_customer(), item_code, qty=3, submit=True)
		manual = make_webshop_order(visible.customer, item_code, qty=4, submit=True)
		manual.db_set("order_type", "Sales")
		user = make_staff_user(COMMERA_ADMIN)
		frappe.get_doc(
			{
				"doctype": "User Permission",
				"user": user,
				"allow": "Customer",
				"for_value": visible.customer,
				"applicable_for": "Sales Order",
			}
		).insert(ignore_permissions=True)
		frappe.set_user(user)

		best = next(row for row in get_top_products()["products"] if row["name"] == self.item_template)
		self.assertEqual(best["units"], 2)
		self.assertEqual(
			get_product(self.item_template)["recent_sales"],
			{"window_days": 30, "units_sold": 6, "order_count": 2, "revenue": 600},
		)
