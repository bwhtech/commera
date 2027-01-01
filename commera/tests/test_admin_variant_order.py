# Copyright (c) 2026, company@bwhstudios.com and Contributors

import frappe

from commera.api.admin.catalog import (
	create_product,
	get_product,
	move_product_image,
	remove_product_image,
)
from commera.catalog.option_rules import sort_by_size_order
from commera.catalog.product_page import get_available_sizes
from commera.tests.test_admin_catalog import DeleteProductTestCase


class TestVariantOrder(DeleteProductTestCase):
	"""get_product returns colours and sizes in one stable order, whatever order the items were made in."""

	def setUp(self):
		super().setUp()
		self.item_template = create_product(
			title=f"Order Product {frappe.generate_hash(length=6).upper()}",
			category=self.item_group,
			options=[
				{"attribute": self.colour_attribute, "values": ["Crimson", "Teal"]},
				{"attribute": "Size", "values": ["L", "S", "M"]},
			],
			combinations=[["Crimson", "L"], ["Crimson", "S"], ["Crimson", "M"], ["Teal", "M"], ["Teal", "S"]],
			price=500,
		)["name"]

	def size_ranks(self):
		values = frappe.get_all(
			"Item Attribute Value", filters={"parent": "Size"}, order_by="idx asc", pluck="attribute_value"
		)
		return {value: rank for rank, value in enumerate(values)}

	def test_sizes_follow_the_size_attribute_order(self):
		ranks = self.size_ranks()
		for variant in get_product(self.item_template)["variants"]:
			sizes = [size["size"] for size in variant["sizes"]]
			self.assertEqual(sizes, sorted(sizes, key=ranks.get), variant["option"])

	def test_colours_keep_the_order_they_were_typed_in(self):
		"""generate_variants makes the colour rows in no particular order; the seller typed Crimson first."""
		options = [variant["option"] for variant in get_product(self.item_template)["variants"]]
		self.assertEqual(options, ["Crimson", "Teal"])

	def add_fabric_product(self, *extra_options):
		fabric = self.make_named_attribute("Fabric", ["Linen", "Denim", "Cotton"])
		name = create_product(
			title=f"Fabric Product {frappe.generate_hash(length=6).upper()}",
			category=self.item_group,
			options=[
				{"attribute": self.colour_attribute, "values": ["Crimson"]},
				*extra_options,
				{"attribute": fabric, "values": ["Linen", "Denim", "Cotton"]},
			],
			price=500,
		)["name"]
		return fabric, get_product(name)

	def test_other_options_keep_the_order_they_were_typed_in(self):
		fabric, product = self.add_fabric_product()
		variant = product["variants"][0]
		self.assertIn({"attribute": fabric, "values": ["Linen", "Denim", "Cotton"]}, product["options"])
		self.assertEqual([row["size"] for row in variant["sizes"]], ["Linen", "Denim", "Cotton"])

		page = frappe.get_doc("Style Attribute Variant", variant["name"])
		self.assertEqual(
			[row["size"] for row in get_available_sizes(page, None)], ["Linen", "Denim", "Cotton"]
		)

	def test_sizes_lead_and_other_options_keep_their_order_within_a_size(self):
		_fabric, product = self.add_fabric_product({"attribute": "Size", "values": ["M", "S"]})
		variant = product["variants"][0]
		expected = [f"{size} / {fabric}" for size in ("S", "M") for fabric in ("Linen", "Denim", "Cotton")]
		self.assertEqual([row["size"] for row in variant["sizes"]], expected)

		page = frappe.get_doc("Style Attribute Variant", variant["name"])
		self.assertEqual([row["size"] for row in get_available_sizes(page, None)], expected)

	def test_an_unlisted_size_goes_after_the_listed_ones(self):
		first, second = list(self.size_ranks())[:2]
		rows = [{"size": "Not A Size"}, {"size": second}, {"size": first}]
		self.assertEqual(
			[row["size"] for row in sort_by_size_order(rows, lambda row: row["size"])],
			[first, second, "Not A Size"],
		)

	def test_number_sizes_sort_by_value_before_letter_sizes(self):
		first = next(iter(self.size_ranks()))
		self.assertEqual(sort_by_size_order([first, "10", "9.5", "9"]), ["9", "9.5", "10", first])

	def test_a_photo_moves_to_the_cover_and_a_removed_one_comes_back_in_place(self):
		variant = get_product(self.item_template)["variants"][0]["name"]
		first, second, third = (self.add_photo(variant).file_url for _ in range(3))

		move_product_image(variant, third, 0)
		self.assertEqual(get_product(self.item_template)["variants"][0]["images"], [third, first, second])

		remove_product_image(variant, first)
		frappe.get_doc("Style Attribute Variant", variant).add_images([first])
		move_product_image(variant, first, 1)
		self.assertEqual(get_product(self.item_template)["variants"][0]["images"], [third, first, second])

	def test_a_photo_dragged_to_the_end_lands_last_and_a_repeat_add_is_skipped(self):
		variant = get_product(self.item_template)["variants"][0]["name"]
		first, second, third = (self.add_photo(variant).file_url for _ in range(3))

		move_product_image(variant, first, 2)
		self.assertEqual(get_product(self.item_template)["variants"][0]["images"], [second, third, first])

		frappe.get_doc("Style Attribute Variant", variant).add_images([second, second])
		self.assertEqual(get_product(self.item_template)["variants"][0]["images"], [second, third, first])
