# Copyright (c) 2026, company@bwhstudios.com and Contributors
# Tests for what the Add product dialog reads and sends: the size-only product, the collection and
# option pickers, and the duplicate-title refusal it shows on the Title field.

import frappe
from frappe.core.doctype.user_permission.test_user_permission import create_user

from commera.api.admin.catalog import (
	create_attribute,
	create_product,
	get_attribute_values,
	get_attributes,
	get_categories,
	get_default_category,
	get_product,
	save_product_options,
)
from commera.catalog.collection_products import add_store_collections_parent, get_seeded_item_groups
from commera.catalog.option_rules import (
	DEFAULT_OPTION_ATTRIBUTE,
	DEFAULT_OPTION_VALUE,
	DEFAULT_SIZE_VALUE,
	SIZE_ATTRIBUTE,
	ensure_attribute_exists,
)
from commera.catalog.options import get_template_attributes
from commera.catalog.product_page import get_option_label, get_option_names
from commera.platform.roles import COMMERA_ADMIN
from commera.tests.test_product_onboarding import ProductOnboardingTestCase


class AddProductTestCase(ProductOnboardingTestCase):
	def setUp(self):
		super().setUp()
		# Several tests add a Color product. In CI's test order nothing may have created Color yet.
		ensure_attribute_exists("Color", "Red", "RED")

	def add_product(self, **kwargs):
		kwargs.setdefault("title", f"Add Product {frappe.generate_hash(length=6).upper()}")
		kwargs.setdefault("category", self.item_group)
		return create_product(**kwargs)["name"]

	def black_in_sizes(self, *sizes):
		return [
			{"attribute": "Color", "values": ["Black"]},
			{"attribute": SIZE_ATTRIBUTE, "values": list(sizes)},
		]

	def get_sizes_by_option(self, item_template):
		return {
			variant["option"]: sorted(size["size"] for size in variant["sizes"])
			for variant in get_product(item_template)["variants"]
		}


class TestAddProduct(AddProductTestCase):
	def get_swatch_colors(self):
		return {entry["value"]: entry["color"] for entry in get_attribute_values("Color")}

	def test_a_picked_color_is_saved_with_the_product(self):
		create_user("add-product-merchant@example.com", COMMERA_ADMIN)
		frappe.set_user("add-product-merchant@example.com")
		self.addCleanup(frappe.set_user, "Administrator")
		color = f"murasaki {frappe.generate_hash(length=6)}"

		self.add_product(options=[{"attribute": "Color", "values": [color], "colors": {color: "#884898"}}])

		self.assertEqual(self.get_swatch_colors()[color], "#884898")

	def test_a_picked_color_never_replaces_a_saved_one(self):
		color = f"murasaki {frappe.generate_hash(length=6)}"
		self.add_product(options=[{"attribute": "Color", "values": [color], "colors": {color: "#884898"}}])

		self.add_product(
			options=[{"attribute": "Color", "values": [color.upper()], "colors": {color.upper(): "#000000"}}]
		)

		self.assertEqual(self.get_swatch_colors()[color], "#884898")

	def test_edit_options_colors_a_value_the_product_already_has(self):
		color = f"murasaki {frappe.generate_hash(length=6)}"
		item_template = self.add_product(options=[{"attribute": "Color", "values": [color]}])
		self.assertFalse(self.get_swatch_colors()[color])

		result = save_product_options(
			item_template,
			options=[{"attribute": "Color", "values": [color], "colors": {color: "#884898"}}],
		)

		self.assertEqual(result, {"created": 0, "disabled": 0, "restored": 0})
		self.assertEqual(self.get_swatch_colors()[color], "#884898")

	def test_a_merchant_adds_a_product_with_a_price(self):
		create_user("add-product-merchant@example.com", COMMERA_ADMIN)
		frappe.set_user("add-product-merchant@example.com")
		self.addCleanup(frappe.set_user, "Administrator")

		item_template = self.add_product(options=self.black_in_sizes("S", "M"), price=499)

		self.assertEqual(self.get_sizes_by_option(item_template), {"Black": ["M", "S"]})

	def test_a_new_category_and_option_are_made_with_the_product(self):
		suffix = frappe.generate_hash(length=6).upper()
		collection, option = f"Benches {suffix}", f"Seat {suffix}"

		item_template = self.add_product(
			category=collection,
			new_category=collection,
			options=[{"attribute": option, "values": ["Oak", "Teak"], "is_new": True}],
		)

		self.assertEqual(frappe.db.get_value("Item", item_template, "item_group"), collection)
		self.assertEqual(
			sorted(
				frappe.get_all("Item Attribute Value", filters={"parent": option}, pluck="attribute_value")
			),
			["Oak", "Teak"],
		)

	def test_an_option_not_marked_new_must_already_exist(self):
		option = f"Seat {frappe.generate_hash(length=6).upper()}"

		with self.assertRaises(frappe.ValidationError):
			self.add_product(options=[{"attribute": option, "values": ["Oak"]}])
		self.assertFalse(frappe.db.exists("Item Attribute", option))

	def test_sizes_with_no_colour_become_one_variant_each(self):
		for combinations in (None, [["S"], ["M"], ["L"]]):
			item_template = self.add_product(
				options=[{"attribute": SIZE_ATTRIBUTE, "values": ["S", "M", "L"]}], combinations=combinations
			)

			self.assertEqual(self.get_sizes_by_option(item_template), {DEFAULT_OPTION_VALUE: ["L", "M", "S"]})
			self.assertEqual(frappe.db.count("Item", {"variant_of": item_template}), 3)
			self.assertEqual(
				frappe.db.get_value(
					"Style Attribute Configurator", {"item_template": item_template}, "item_attribute"
				),
				DEFAULT_OPTION_ATTRIBUTE,
			)

	def test_a_sized_row_without_a_colour_beside_named_colours_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			self.add_product(
				options=[
					{"attribute": "Color", "values": ["Red"]},
					{"attribute": SIZE_ATTRIBUTE, "values": ["S", "M"]},
				],
				combinations=[["Red", "S"], ["", "M"]],
			)

	def test_a_title_past_the_item_name_column_is_refused_in_plain_words(self):
		# No option: the longest generated name is "<title> - Standard", which leaves 129.
		with self.assertRaisesRegex(frappe.ValidationError, "Use 129 characters or fewer for the title."):
			self.add_product(title="T" * 130)

	def test_a_title_at_the_creation_limit_makes_every_record(self):
		# Color/Black: the longest generated name is "<title> - Black", so the title may use 132.
		title = f"Limit {frappe.generate_hash(length=6).upper()} " + "T" * 119
		self.assertEqual(len(title), 132)
		item_template = self.add_product(title=title, options=self.black_in_sizes("S", "M"))
		with self.assertRaisesRegex(frappe.ValidationError, "Use 132 characters or fewer for the title."):
			self.add_product(title=title + "X", options=self.black_in_sizes("S"))

		variants = frappe.get_all("Item", filters={"variant_of": item_template}, fields=["name", "item_name"])
		self.assertEqual(len(variants), 2)
		for variant in variants:
			self.assertLessEqual(len(variant.name), 140)
			self.assertLessEqual(len(variant.item_name), 140)
		self.assertTrue(frappe.db.exists("Style Attribute Variant", f"{item_template} - Black"))

	def test_variant_names_at_the_limit_keep_their_color_and_size(self):
		title = f"Names {frappe.generate_hash(length=6).upper()} " + "T" * 119
		item_template = self.add_product(title=title, options=self.black_in_sizes("M"))
		self.assertEqual(len(title), 132)
		names = frappe.get_all("Item", filters={"variant_of": item_template}, pluck="item_name")
		self.assertEqual(len(names), 1)
		self.assertLessEqual(len(names[0]), 140)
		self.assertTrue(names[0].endswith("… - Black - M"))

	def test_edit_options_refuses_a_value_the_product_name_has_no_room_for(self):
		from commera.api.admin.catalog import save_product_options

		title = f"Room {frappe.generate_hash(length=6).upper()} " + "T" * 120
		item_template = self.add_product(title=title, options=self.black_in_sizes("M"))
		with self.assertRaisesRegex(frappe.ValidationError, "is too long for this product. Use 5 characters"):
			save_product_options(item_template, add=[{"option": "Burgundy", "size": "M"}])

	def test_a_taken_title_is_a_duplicate_entry(self):
		title = f"Add Product {frappe.generate_hash(length=6).upper()}"
		self.add_product(title=title)

		with self.assertRaises(frappe.DuplicateEntryError):
			self.add_product(title=title)

	def test_the_picker_hides_the_categories_erpnext_seeds(self):
		seeded = get_seeded_item_groups()
		self.assertIn("Raw Material", seeded)
		self.assertIn("Products", seeded)

		collection = self.make_item_group_named(f"Add Product Picker {self.suffix}")
		offered = get_categories()
		self.assertIn(collection, offered)
		self.assertFalse(set(seeded) & set(offered))

	def test_the_last_used_category_is_preselected(self):
		collection = self.make_item_group_named(f"Add Product Last {self.suffix}")
		other_collection = self.make_item_group_named(f"Add Product Other {self.suffix}")
		self.add_product(category=collection)
		self.assertEqual(get_default_category(), collection)

		self.add_product(category=other_collection)
		self.assertEqual(get_default_category(), other_collection)

	def make_item_group_named(self, name):
		item_group = frappe.new_doc("Item Group")
		item_group.item_group_name = name
		item_group.parent_item_group = add_store_collections_parent()
		item_group.custom_displayname = name
		item_group.insert()
		return item_group.name

	def test_size_and_the_placeholder_are_not_option_axes(self):
		# Made here, not assumed: in CI's test order nothing may have created Size yet.
		ensure_attribute_exists(SIZE_ATTRIBUTE, DEFAULT_SIZE_VALUE, "OS")
		options = {row["name"]: row["is_option"] for row in get_attributes()}

		self.assertTrue(options["Color"])
		self.assertTrue(options[self.attribute])
		self.assertFalse(options["Size"])
		if DEFAULT_OPTION_ATTRIBUTE in options:
			self.assertFalse(options[DEFAULT_OPTION_ATTRIBUTE])

	def test_the_pickers_never_offer_the_placeholder_values(self):
		# A product with no options makes the Title/Standard and Size/One Size values it sells on.
		self.add_product()
		self.add_product(options=[{"attribute": SIZE_ATTRIBUTE, "values": ["S"]}])
		self.assertTrue(
			frappe.db.exists(
				"Item Attribute Value", {"parent": SIZE_ATTRIBUTE, "attribute_value": DEFAULT_SIZE_VALUE}
			)
		)

		offered_sizes = [row["value"] for row in get_attribute_values(SIZE_ATTRIBUTE)]
		self.assertIn("S", offered_sizes)
		self.assertNotIn(DEFAULT_SIZE_VALUE, offered_sizes)
		self.assertNotIn(
			DEFAULT_OPTION_VALUE, [row["value"] for row in get_attribute_values(DEFAULT_OPTION_ATTRIBUTE)]
		)

		values = {row["name"]: [value["value"] for value in row["values"]] for row in get_attributes()}
		self.assertNotIn(DEFAULT_SIZE_VALUE, values[SIZE_ATTRIBUTE])
		self.assertNotIn(DEFAULT_OPTION_VALUE, values.get(DEFAULT_OPTION_ATTRIBUTE, []))


class TestAddProductOptions(AddProductTestCase):
	def make_attribute(self, label, values=""):
		return create_attribute(f"{label} {self.suffix}", values)["name"]

	def setUp(self):
		super().setUp()
		self.shade = self.make_attribute("Shade", "Black, Blue")
		self.storage = self.make_attribute("Storage")
		self.finish = self.make_attribute("Finish", "Matte, Gloss")

	def get_variant_names(self, item_template):
		return frappe.get_all("Item", filters={"variant_of": item_template}, pluck="item_name")

	def test_no_options_is_the_single_hidden_item(self):
		item_template = self.add_product(options=[])

		self.assertEqual(get_template_attributes(item_template), [DEFAULT_OPTION_ATTRIBUTE, SIZE_ATTRIBUTE])
		self.assertEqual(
			self.get_sizes_by_option(item_template), {DEFAULT_OPTION_VALUE: [DEFAULT_SIZE_VALUE]}
		)

	def test_one_option_sells_each_value_on_the_hidden_size(self):
		item_template = self.add_product(options=[{"attribute": self.shade, "values": ["Black", "Blue"]}])

		self.assertEqual(get_template_attributes(item_template), [self.shade, SIZE_ATTRIBUTE])
		self.assertEqual(
			self.get_sizes_by_option(item_template),
			{"Black": [DEFAULT_SIZE_VALUE], "Blue": [DEFAULT_SIZE_VALUE]},
		)
		self.assertTrue(get_product(item_template)["can_edit_options"])

	def test_numbers_keep_every_digit_in_the_item_code(self):
		waist = self.make_attribute("Waist", "30, 32, 34, 36, UK 10, 3XL, Extra Small")
		abbreviations = dict(
			frappe.get_all(
				"Item Attribute Value",
				filters={"parent": waist},
				fields=["attribute_value", "abbr"],
				as_list=True,
			)
		)

		self.assertEqual(
			abbreviations,
			{
				"30": "30",
				"32": "32",
				"34": "34",
				"36": "36",
				"UK 10": "U10",
				"3XL": "3XL",
				"Extra Small": "ES",
			},
		)

	def test_two_options_need_no_size_attribute(self):
		title = f"Phone {self.suffix}"
		item_template = self.add_product(
			title=title,
			options=[
				{"attribute": self.shade, "values": ["Black", "Blue"]},
				{"attribute": self.storage, "values": ["128 GB", "256 GB"]},
			],
			price=1000,
			sale_price=900,
		)

		self.assertEqual(get_template_attributes(item_template), [self.shade, self.storage])
		self.assertEqual(
			self.get_sizes_by_option(item_template),
			{"Black": ["128 GB", "256 GB"], "Blue": ["128 GB", "256 GB"]},
		)
		self.assertIn(f"{title} - Blue - 256 GB", self.get_variant_names(item_template))
		self.assertEqual(
			frappe.db.get_value(
				"Style Attribute Configurator", {"item_template": item_template}, "item_attribute"
			),
			self.shade,
		)
		product = get_product(item_template)
		self.assertEqual(
			{
				(size["default_rate"], size["sale_rate"])
				for variant in product["variants"]
				for size in variant["sizes"]
			},
			{(1000, 900)},
		)
		self.assertTrue(product["can_edit_options"])
		with self.assertRaises(frappe.ValidationError):
			save_product_options(item_template, add=[{"option": "Black", "size": "512 GB"}])

	def test_three_options_label_each_variant_with_the_last_two(self):
		title = f"Case {self.suffix}"
		item_template = self.add_product(
			title=title,
			options=[
				{"attribute": self.shade, "values": ["Black"]},
				{"attribute": self.storage, "values": ["128 GB", "256 GB"]},
				{"attribute": self.finish, "values": ["Matte", "Gloss"]},
			],
		)

		self.assertEqual(
			self.get_sizes_by_option(item_template),
			{"Black": ["128 GB / Gloss", "128 GB / Matte", "256 GB / Gloss", "256 GB / Matte"]},
		)
		self.assertIn(f"{title} - Black - 128 GB / Matte", self.get_variant_names(item_template))

	def test_size_is_an_option_like_any_other(self):
		item_template = self.add_product(
			options=[
				{"attribute": self.shade, "values": ["Black"]},
				{"attribute": SIZE_ATTRIBUTE, "values": ["S", "M"]},
				{"attribute": self.finish, "values": ["Matte"]},
			]
		)

		self.assertEqual(self.get_sizes_by_option(item_template), {"Black": ["M / Matte", "S / Matte"]})

	def test_options_past_the_limits_are_refused_before_anything_is_saved(self):
		title = f"Refused {self.suffix}"
		cases = (
			[
				{"attribute": name, "values": ["A"]}
				for name in (self.shade, self.storage, self.finish, "Color")
			],
			[{"attribute": self.shade, "values": ["Black"]}, {"attribute": self.shade, "values": ["Blue"]}],
			[{"attribute": self.shade, "values": ["Black"]}, {"attribute": self.storage, "values": []}],
			[{"attribute": DEFAULT_OPTION_ATTRIBUTE, "values": [DEFAULT_OPTION_VALUE]}],
			[
				{"attribute": self.storage, "values": [f"{size} GB" for size in range(101)]},
				{"attribute": self.finish, "values": [f"Coat {coat}" for coat in range(100)]},
			],
		)
		for options in cases:
			with self.assertRaises(frappe.ValidationError):
				self.add_product(title=title, options=options)

		self.assertFalse(frappe.db.exists("Item", title))
		self.assertFalse(frappe.db.exists("Item Attribute Value", {"parent": self.storage}))

	def get_picker_label(self, item_template):
		configurator = frappe.db.get_value("Style Attribute Configurator", {"item_template": item_template})
		return get_option_label(get_option_names(frappe.get_doc("Item", item_template), configurator))

	def test_the_page_names_its_variants_by_the_options_after_the_page_option(self):
		two_options = self.add_product(
			options=[
				{"attribute": self.shade, "values": ["Black"]},
				{"attribute": self.storage, "values": ["128 GB"]},
			]
		)
		three_options = self.add_product(
			options=[
				{"attribute": self.shade, "values": ["Black"]},
				{"attribute": self.storage, "values": ["128 GB"]},
				{"attribute": self.finish, "values": ["Matte"]},
			]
		)

		self.assertEqual(self.get_picker_label(two_options), self.storage)
		self.assertEqual(self.get_picker_label(three_options), f"{self.storage} / {self.finish}")

	def test_a_page_with_no_second_option_names_its_variants_size(self):
		one_option = self.add_product(options=[{"attribute": self.shade, "values": ["Black", "Blue"]}])
		no_options = self.add_product(options=[])

		self.assertEqual(self.get_picker_label(one_option), SIZE_ATTRIBUTE)
		self.assertEqual(self.get_picker_label(no_options), SIZE_ATTRIBUTE)
