# Copyright (c) 2026, company@bwhstudios.com and Contributors

from unittest.mock import patch

import frappe

from commera.api.admin.catalog import create_product
from commera.catalog.option_filters import get_option_params, get_selected_options
from commera.sdk import catalog
from commera.tests.test_admin_catalog import DeleteProductTestCase


class TestOptionFilters(DeleteProductTestCase):
	def setUp(self):
		super().setUp()
		token = frappe.generate_hash(length=6).upper()
		self.token = f"Filterable{token}"
		self.material, self.finish, self.scent = f"Material {token}", f"Finish {token}", f"Scent {token}"
		self.shirt = self.add_product(
			"Shirt",
			[("Color", ["Red"]), ("Size", ["M", "L"]), (self.material, ["Cotton", "Linen"])],
			combinations=[["Red", "M", "Cotton"], ["Red", "L", "Linen"]],
		)
		self.lipstick = self.add_product("Lipstick", [("Color", ["Red"]), (self.finish, ["Matte", "Glossy"])])
		self.candle = self.add_product("Candle", [(self.scent, ["Vanilla"]), ("Size", ["L"])])

		fallback = patch("commera.search.query.use_qb_fallback", return_value=True)
		self.use_qb_fallback = fallback.start()
		self.addCleanup(fallback.stop)

	def add_product(self, label, options, combinations=None):
		title = f"{self.token} {label}"
		create_product(
			title=title,
			category=self.item_group,
			options=[
				{"attribute": attribute, "values": values, "is_new": 1} for attribute, values in options
			],
			combinations=combinations,
			price=100,
		)
		configurator = frappe.db.get_value("Style Attribute Configurator", {"item_template": title})
		frappe.db.set_value("Style Attribute Variant", {"configurator": configurator}, "is_published", 1)
		return frappe.db.get_value("Style Attribute Variant", {"configurator": configurator}, "name")

	def list_products(self, **options):
		return catalog.list_products(query=self.token, options=options, page_size=48)

	def get_names(self, listing):
		return {product["id"] for product in listing["products"]}

	def get_facets(self, listing):
		return {
			option["name"]: {value["value"]: value["count"] for value in option["values"]}
			for option in listing["facets"]["options"]
		}

	def test_each_attribute_of_the_listed_products_is_its_own_filter(self):
		self.assertEqual(
			self.get_facets(self.list_products()),
			{
				"Size": {"M": 1, "L": 2},
				"Color": {"Red": 2},
				self.material: {"Cotton": 1, "Linen": 1},
				self.finish: {"Glossy": 1, "Matte": 1},
				self.scent: {"Vanilla": 1},
			},
		)

	def test_sizes_follow_the_size_attribute_order(self):
		attribute = frappe.get_doc("Item Attribute", "Size")
		rows = attribute.item_attribute_values
		large = next(row for row in rows if row.attribute_value == "L")
		rows.remove(large)
		rows.insert(0, large)
		for index, row in enumerate(rows, start=1):
			row.idx = index
		attribute.save()

		self.assertEqual(list(self.get_facets(self.list_products())["Size"]), ["L", "M"])

	def test_a_value_finds_products_that_sell_it_with_another_option(self):
		self.assertEqual(self.get_names(self.list_products(Size=["L"])), {self.shirt, self.candle})
		self.assertEqual(self.get_names(self.list_products(**{self.scent: ["Vanilla"]})), {self.candle})

	def test_two_options_must_meet_on_one_item(self):
		both = self.list_products(**{"Size": ["M"], self.material: ["Cotton"]})
		self.assertEqual(self.get_names(both), {self.shirt})

		apart = self.list_products(**{"Size": ["M"], self.material: ["Linen"]})
		self.assertEqual((apart["products"], apart["total"]), ([], 0))

	def test_a_selected_attribute_still_counts_its_other_values(self):
		facets = self.get_facets(self.list_products(Size=["M"]))
		self.assertEqual(facets["Size"], {"M": 1, "L": 2})

	def test_values_that_would_find_nothing_stay_with_a_zero_count(self):
		facets = self.get_facets(self.list_products(Size=["M"]))
		self.assertEqual(facets[self.material], {"Cotton": 1, "Linen": 0})
		self.assertEqual(facets[self.finish], {"Glossy": 0, "Matte": 0})
		self.assertEqual(facets[self.scent], {"Vanilla": 0})

	def test_a_filter_no_product_matches_keeps_every_value(self):
		facets = self.get_facets(self.list_products(**{"Size": ["M"], self.finish: ["Matte"]}))
		self.assertEqual(set(facets), {"Size", "Color", self.material, self.finish, self.scent})

	def test_the_search_engine_matches_are_narrowed_in_rank_order(self):
		self.use_qb_fallback.return_value = False
		with (
			patch("commera.search.query.listing_facet_counts", return_value={"colors": {}}),
			patch("commera.search.query.get_search_engine") as query_engine,
		):
			query_engine.return_value.search_products.return_value = [
				self.shirt,
				self.lipstick,
				self.candle,
			]
			listing = catalog.list_products(query="shrit", options={"Size": ["L"]}, page_size=1)

		self.assertEqual([product["id"] for product in listing["products"]], [self.shirt])
		self.assertEqual(listing["total"], 2)
		self.assertEqual(self.get_facets(listing)["Size"], {"M": 1, "L": 2})

	def test_query_parameters_round_trip(self):
		form = {"option.Size": "M,L", "option.": "x", "option.Fit": "", "sizes": "S"}
		self.assertEqual(get_selected_options(form), {"Size": ["M", "L"]})
		self.assertEqual(get_option_params({"Size": ["M", "L"]}), {"option.Size": "M,L"})
