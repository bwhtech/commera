# Copyright (c) 2026, company@bwhstudios.com and Contributors

import json
import re
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase, UnitTestCase

from commera.api.admin.catalog import (
	get_option_suggestions,
	get_product_types,
	get_taxonomy_option_names,
	search_product_categories,
)
from commera.catalog.product_taxonomy import (
	ATTRIBUTE_NAMES,
	CATEGORY_OPTIONS,
	EVERY_STORE_OPTIONS,
	EXCLUDED_CATEGORIES,
	SEED_ONLY_ATTRIBUTES,
	STORE_CATEGORY_VERTICALS,
	TAXONOMY_FILE,
	TAXONOMY_RELEASE,
	find_category,
	get_category_options,
	get_category_slice_urls,
	get_option_names,
	get_store_category_groups,
	get_taxonomy,
	search_categories,
)


def get_store_category_options():
	options_by_store_category = {}
	for category in get_taxonomy().categories.values():
		if category.store_category:
			options_by_store_category.setdefault(category.store_category, []).extend(
				get_category_options(category)
			)
	return options_by_store_category


class TestProductTaxonomyData(UnitTestCase):
	def test_every_store_category_maps_to_verticals(self):
		self.assertEqual(set(STORE_CATEGORY_VERTICALS), set(CATEGORY_OPTIONS))
		for store_category, verticals in STORE_CATEGORY_VERTICALS.items():
			for vertical in verticals:
				with self.subTest(store_category=store_category, vertical=vertical):
					category = find_category(vertical)
					self.assertEqual(category.level, 0)
					self.assertEqual(category.store_category, store_category)
			self.assertTrue(get_store_category_groups(store_category))

	def test_every_mapped_category_resolves(self):
		mapped_categories = [
			category for category in get_taxonomy().categories.values() if category.store_category
		]

		self.assertGreater(len(mapped_categories), 4000)
		for category in mapped_categories:
			self.assertEqual(find_category(category.id), category)
			self.assertEqual(find_category(category.path), category)
		for category_id in [*EXCLUDED_CATEGORIES, *SEED_ONLY_ATTRIBUTES]:
			self.assertIsNotNone(find_category(category_id), category_id)

	def test_every_category_has_an_hsn_code(self):
		without_code = [
			category.path
			for category in get_taxonomy().categories.values()
			if not re.fullmatch(r"\d{6}|\d{8}", category.hsn_code)
		]
		self.assertEqual(without_code, [])

	def test_every_hsn_code_is_in_the_india_compliance_list(self):
		spec = find_spec("india_compliance")
		if not spec:
			self.skipTest("India Compliance is not installed")
		hsn_file = Path(spec.origin).parent / "gst_india" / "data" / "hsn_codes.json"
		known = {row["hsn_code"] for row in json.loads(hsn_file.read_text())}
		unknown = {category.hsn_code for category in get_taxonomy().categories.values()} - known
		self.assertEqual(unknown, set())

	def test_tobacco_is_not_food(self):
		tobacco = find_category("Food, Beverages & Tobacco > Tobacco Products")
		food_groups = [group["id"] for group in get_store_category_groups("Food")]

		self.assertIsNone(tobacco.store_category)
		self.assertIn(tobacco.id, EXCLUDED_CATEGORIES)
		self.assertNotIn(tobacco.id, food_groups)
		self.assertIn(find_category("Food Items").id, food_groups)

	def test_renamed_attributes_exist_in_the_taxonomy(self):
		handles = {attribute[0] for attribute in get_taxonomy().attributes}

		self.assertLessEqual(set(ATTRIBUTE_NAMES), handles)

	def test_every_seeded_option_is_suggested_with_its_values(self):
		options_by_store_category = get_store_category_options()
		every_option = [option for options in options_by_store_category.values() for option in options]

		def is_suggested(attribute, values, options):
			return any(
				option["name"] == attribute and option["values"][: len(values)] == values
				for option in options
			)

		for attribute, values in EVERY_STORE_OPTIONS.items():
			with self.subTest(attribute=attribute):
				self.assertTrue(is_suggested(attribute, values, every_option))
		for store_category, seeded_options in CATEGORY_OPTIONS.items():
			for attribute, values in seeded_options.items():
				with self.subTest(store_category=store_category, attribute=attribute):
					self.assertTrue(
						is_suggested(attribute, values, options_by_store_category[store_category])
					)

	def test_search_matches_names_and_paths(self):
		t_shirts = search_categories("T-Shirts", 5)
		smartphones = [category["name"] for category in search_categories("Smartphones", 5)]

		self.assertEqual(t_shirts[0]["path"], "Apparel & Accessories > Clothing > Clothing Tops > T-Shirts")
		self.assertTrue(all(category["name"] == "T-Shirts" for category in t_shirts[:4]))
		self.assertEqual(smartphones[0], "Smart Phones")
		self.assertIn("Mobile & Smart Phones", smartphones)
		self.assertTrue(search_categories("clothing tops", 5))
		self.assertEqual(search_categories("  ", 5), [])
		self.assertEqual(len(search_categories("a", 7)), 7)

	def test_names_are_british_english(self):
		self.assertEqual(find_category("aa-6").name, "Jewellery")
		self.assertEqual(find_category("Motor Vehicle Tyres").id, "vp-1-4-20-3")
		dresses = {row["name"]: row["values"] for row in get_category_options(find_category("Dresses"))}
		self.assertIn("Grey", dresses["Color"])
		self.assertNotIn("Gray", dresses["Color"])

	def test_an_american_word_still_finds_its_british_category(self):
		for american, british in [
			("hair color", "hair colour"),
			("tires", "tyres"),
			("jewelry", "jewellery"),
			("saree", "saris"),
		]:
			with self.subTest(american=american):
				self.assertTrue(search_categories(british, 5))
				self.assertEqual(search_categories(american, 5), search_categories(british, 5))

	def test_british_names_keep_categories_and_values_apart(self):
		taxonomy = get_taxonomy()
		sibling_names = [
			(category.parent, category.name.casefold()) for category in taxonomy.categories.values()
		]
		self.assertEqual(len(sibling_names), len(set(sibling_names)))
		for handle, _name, values in taxonomy.attributes:
			with self.subTest(handle=handle):
				self.assertEqual(len(values), len({value.casefold() for value in values}))

	def test_the_file_is_parsed_once(self):
		get_taxonomy.cache_clear()
		with patch("commera.catalog.product_taxonomy.json.load", wraps=json.load) as load:
			find_category("Dresses")
			search_categories("Smartphones", 5)
			get_category_options(find_category("aa-1-13-8"))
			get_store_category_groups("Fashion")

		self.assertEqual(load.call_count, 1)

	def test_slices_split_the_taxonomy_by_vertical(self):
		public_dir = Path(frappe.get_app_path("commera", "public"))
		master = json.loads(TAXONOMY_FILE.read_text())
		slice_files = sorted((public_dir / "taxonomy" / TAXONOMY_RELEASE).glob("*.json"))
		slice_rows = []
		for slice_file in slice_files:
			data = json.loads(slice_file.read_text())
			self.assertEqual(data["release"], TAXONOMY_RELEASE)
			self.assertTrue(all(row[0].partition("-")[0] == slice_file.stem for row in data["categories"]))
			slice_rows.extend(data["categories"])

		self.assertEqual(master["release"], TAXONOMY_RELEASE)
		self.assertEqual(
			sorted(slice_rows),
			sorted([category_id, name, parent] for category_id, name, parent, *_ in master["categories"]),
		)
		for store_category in STORE_CATEGORY_VERTICALS:
			for url in get_category_slice_urls(store_category):
				with self.subTest(url=url):
					self.assertTrue((public_dir / url.removeprefix("/assets/commera/")).is_file())
		self.assertEqual(get_category_slice_urls("Not a category"), [])

	def test_search_skips_excluded_verticals(self):
		every_vertical = [category["id"] for category in search_categories("T-Shirts", 20)]
		other_verticals = [
			category["id"] for category in search_categories("T-Shirts", 20, frozenset({"aa"}))
		]

		self.assertTrue(any(category_id.startswith("aa-") for category_id in every_vertical))
		self.assertFalse(any(category_id.startswith("aa-") for category_id in other_verticals))

	def test_option_names_list_each_taxonomy_attribute_once(self):
		names = get_option_names()
		keys = [name.casefold() for name in names]

		self.assertEqual(len(keys), len(set(keys)))
		self.assertEqual(keys, sorted(keys))
		self.assertGreater(len(names), 8000)
		for name in ["Color", "Size", "Material", "Flavour", "Pack size", "3D glasses material"]:
			self.assertIn(name, names)
		self.assertNotIn("Fabric", names)


class TestOptionSuggestions(IntegrationTestCase):
	def tearDown(self):
		frappe.set_user("Administrator")

	def test_a_category_lists_its_groups_and_types(self):
		groups = {group["name"]: group for group in get_product_types("Fashion")}
		clothing_types = [product_type["name"] for product_type in groups["Clothing"]["product_types"]]

		self.assertIn("Dresses", clothing_types)
		self.assertIn("Shoes", groups)
		self.assertEqual(get_product_types("Not a category"), [])

	def test_suggestions_by_id_and_by_name_match(self):
		by_name = get_option_suggestions("Dresses")
		by_id = get_option_suggestions(find_category("Dresses").id)
		suggestions = {row["name"]: row["values"] for row in by_name}

		self.assertEqual(by_name, by_id)
		self.assertEqual(by_name, get_option_suggestions("gid://shopify/TaxonomyCategory/aa-1-4"))
		self.assertEqual(list(suggestions)[:4], ["Color", "Size", "Material", "Sleeve"])
		self.assertIn("M", suggestions["Size"])
		self.assertIn("Cotton", suggestions["Material"])
		self.assertEqual(get_option_suggestions("Not a type"), [])

	def test_search_endpoint_caps_the_limit(self):
		self.assertEqual(search_product_categories("T-Shirts")[0]["name"], "T-Shirts")
		self.assertEqual(len(search_product_categories("a", limit=0)), 1)
		self.assertEqual(len(search_product_categories("a", limit=5000)), 100)

	def test_search_endpoint_leaves_out_the_store_slices(self):
		results = search_product_categories("Candles", excluded_verticals='["hg", "fr"]')

		self.assertTrue(results)
		self.assertFalse(any(row["id"].partition("-")[0] in {"hg", "fr"} for row in results))

	def test_changing_a_suggestion_leaves_the_taxonomy_alone(self):
		get_option_suggestions("Dresses")[0]["values"].append("Zz Not A Color")

		self.assertNotIn("Zz Not A Color", get_option_suggestions("Dresses")[0]["values"])

	def test_a_guest_cannot_read_suggestions(self):
		frappe.set_user("Guest")

		with self.assertRaises(frappe.PermissionError):
			get_option_suggestions("Dresses")
		with self.assertRaises(frappe.PermissionError):
			get_product_types("Fashion")
		with self.assertRaises(frappe.PermissionError):
			search_product_categories("Dresses")
		with self.assertRaises(frappe.PermissionError):
			get_taxonomy_option_names()
