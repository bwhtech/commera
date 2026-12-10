# Copyright (c) 2026, company@bwhstudios.com and Contributors

import json
from pathlib import Path
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase, UnitTestCase

from commera.api.admin.catalog import get_option_suggestions, get_product_types, search_product_categories
from commera.data.product_taxonomy import (
	AMERICAN_SPELLING,
	ATTRIBUTE_NAMES,
	BRITISH_SLICE_URL,
	BRITISH_SPELLING,
	CATEGORY_OPTIONS,
	EVERY_STORE_OPTIONS,
	EXCLUDED_CATEGORIES,
	SEED_ONLY_ATTRIBUTES,
	STORE_CATEGORY_VERTICALS,
	TAXONOMY_FILE,
	TAXONOMY_RELEASE,
	find_category,
	get_british_taxonomy,
	get_category_options,
	get_category_slice_urls,
	get_store_category_groups,
	get_taxonomy,
	search_categories,
	to_spelling,
)
from commera.onboarding import get_store_spelling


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
			values = [to_spelling(value, AMERICAN_SPELLING) for value in values]
			return any(
				option["name"] == to_spelling(attribute, AMERICAN_SPELLING)
				and option["values"][: len(values)] == values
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

	def test_a_result_is_shown_in_the_spelling_the_query_matched(self):
		tyres = search_categories("Motor Vehicle Tyres", 1)[0]
		tires = search_categories("Motor Vehicle Tires", 1)[0]

		self.assertEqual(tyres["id"], tires["id"])
		self.assertEqual((tyres["name"], tyres["spelling"]), ("Motor Vehicle Tyres", BRITISH_SPELLING))
		self.assertEqual((tires["name"], tires["spelling"]), ("Motor Vehicle Tires", AMERICAN_SPELLING))
		self.assertTrue(tyres["path"].endswith("> Motor Vehicle Tyres"))

	def test_a_query_both_spellings_share_takes_the_asked_spelling(self):
		american = search_categories("Motor Vehicle Wheel", 3)
		british = search_categories("Motor Vehicle Wheel", 3, spelling=BRITISH_SPELLING)

		self.assertEqual([row["id"] for row in american], [row["id"] for row in british])
		self.assertEqual({row["spelling"] for row in british}, {BRITISH_SPELLING})

	def test_options_come_in_the_asked_spelling_with_each_value_once(self):
		dresses = find_category("Dresses")
		american = {row["name"]: row["values"] for row in get_category_options(dresses)}
		british = {row["name"]: row["values"] for row in get_category_options(dresses, BRITISH_SPELLING)}

		self.assertIn("Gray", american["Color"])
		self.assertIn("Grey", british["Colour"])
		self.assertNotIn("Grey", american["Color"])
		self.assertNotIn("Gray", british["Colour"])
		self.assertEqual(list(american)[:2], ["Color", "Size"])

	def test_british_names_only_hold_what_differs(self):
		british = get_british_taxonomy()
		taxonomy = get_taxonomy()
		attribute_names = {handle: name for handle, name, _values in taxonomy.attributes}
		values = {value for _handle, _name, values in taxonomy.attributes for value in values}

		self.assertEqual(british["release"], TAXONOMY_RELEASE)
		for category_id, name in british["categories"].items():
			self.assertNotEqual(taxonomy.categories[category_id].name, name)
		for handle, name in british["attributes"].items():
			self.assertNotEqual(attribute_names[handle], name)
		for american, name in british["values"].items():
			self.assertIn(american, values)
			self.assertNotEqual(american, name)

		public_dir = Path(frappe.get_app_path("commera", "public"))
		slice_names = {}
		for store_category in STORE_CATEGORY_VERTICALS:
			for url in get_category_slice_urls(store_category, BRITISH_SLICE_URL):
				slice_names.update(
					json.loads((public_dir / url.removeprefix("/assets/commera/")).read_text())["categories"]
				)
		every_slice = (public_dir / "taxonomy" / TAXONOMY_RELEASE / "en-gb").glob("*.json")
		every_slice_name = {}
		for slice_file in every_slice:
			every_slice_name.update(json.loads(slice_file.read_text())["categories"])
		self.assertEqual(every_slice_name, british["categories"])
		self.assertLessEqual(slice_names.items(), british["categories"].items())

	def test_a_category_is_found_by_its_british_path(self):
		tyres = search_categories("Motor Vehicle Tyres", 1)[0]

		self.assertEqual(find_category(tyres["path"]).id, tyres["id"])
		self.assertEqual(find_category("Motor Vehicle Tyres").id, tyres["id"])

	def test_the_files_are_parsed_once(self):
		get_taxonomy.cache_clear()
		get_british_taxonomy.cache_clear()
		with patch("commera.data.product_taxonomy.json.load", wraps=json.load) as load:
			find_category("Dresses")
			search_categories("Smartphones", 5)
			search_categories("Tyres", 5)
			get_category_options(find_category("aa-1-13-8"), BRITISH_SPELLING)
			get_category_options(find_category("aa-1-13-8"))
			get_store_category_groups("Fashion")

		self.assertEqual(
			sorted(Path(call.args[0].name).name for call in load.call_args_list),
			["shopify_taxonomy.json", "taxonomy_en_gb.json"],
		)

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
			sorted([category_id, name, parent] for category_id, name, parent, _ in master["categories"]),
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


class TestStoreSpelling(IntegrationTestCase):
	def get_spelling(self, language: str, country: str | None) -> str:
		with (
			patch("commera.onboarding.frappe.get_system_settings", return_value=language),
			patch("commera.onboarding.get_default_company", return_value="Spelling Test Company"),
			patch("commera.onboarding.frappe.get_cached_value", return_value=country),
		):
			return get_store_spelling()

	def test_the_system_language_decides_first(self):
		self.assertEqual(self.get_spelling("en-GB", "United States"), BRITISH_SPELLING)
		self.assertEqual(self.get_spelling("en-US", "India"), AMERICAN_SPELLING)

	def test_otherwise_the_company_country_decides(self):
		for country in ["United States", "Philippines", "Liberia"]:
			with self.subTest(country=country):
				self.assertEqual(self.get_spelling("en", country), AMERICAN_SPELLING)
		for country in ["India", "United Kingdom", "Australia", None]:
			with self.subTest(country=country):
				self.assertEqual(self.get_spelling("en", country), BRITISH_SPELLING)
