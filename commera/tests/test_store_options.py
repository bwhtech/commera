# Copyright (c) 2026, company@bwhstudios.com and Contributors

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from commera.api.admin.catalog import (
	get_attribute_values,
	get_attributes,
)
from commera.api.admin.settings import save_store_settings
from commera.catalog.attributes import get_picker_values
from commera.catalog.option_rules import (
	DEFAULT_OPTION_ATTRIBUTE,
	DEFAULT_OPTION_VALUE,
	ensure_attribute_exists,
)
from commera.catalog.store_options import (
	add_install_store_options,
	add_store_options,
	append_attribute_values,
)
from commera.catalog.swatches import CACHE_KEY
from commera.data.product_taxonomy import CATEGORY_OPTIONS, EVERY_STORE_OPTIONS

FASHION_ATTRIBUTES = ["Color", "Size", "Material", "Fit", "Sleeve"]
TEST_SIZE = "Zz Store Options Size"
TEST_SAVEPOINT = "store_options_test"


def get_values_by_attribute(attribute_names):
	rows = frappe.get_all(
		"Item Attribute Value",
		filters={"parent": ["in", attribute_names], "parenttype": "Item Attribute"},
		fields=["parent", "attribute_value", "abbr"],
		order_by="idx asc",
	)
	values_by_attribute = {}
	for row in rows:
		values_by_attribute.setdefault(row.parent, {})[row.attribute_value] = row.abbr
	return values_by_attribute


def make_attribute(name, values_with_abbreviations):
	attribute = frappe.new_doc("Item Attribute")
	attribute.attribute_name = name
	for value, abbreviation in values_with_abbreviations:
		attribute.append("item_attribute_values", {"attribute_value": value, "abbr": abbreviation})
	attribute.insert()
	return attribute


class TestStoreOptions(IntegrationTestCase):
	def setUp(self):
		frappe.db.savepoint(TEST_SAVEPOINT)

	def tearDown(self):
		frappe.db.rollback(save_point=TEST_SAVEPOINT)
		frappe.cache.delete_value(CACHE_KEY)

	def test_fashion_store_gets_its_options_and_every_store_set(self):
		add_store_options("Fashion")

		values_by_attribute = get_values_by_attribute(FASHION_ATTRIBUTES)
		expected = EVERY_STORE_OPTIONS | CATEGORY_OPTIONS["Fashion"]
		for attribute, values in expected.items():
			self.assertLessEqual(set(values), set(values_by_attribute[attribute]), attribute)
		self.assertFalse(frappe.db.exists("Item Attribute", "Shade"))

	def test_running_twice_creates_no_duplicates(self):
		add_store_options("Fashion")
		first = get_values_by_attribute(FASHION_ATTRIBUTES)
		attribute_count = frappe.db.count("Item Attribute")

		add_store_options("Fashion")

		self.assertEqual(get_values_by_attribute(FASHION_ATTRIBUTES), first)
		self.assertEqual(frappe.db.count("Item Attribute"), attribute_count)

	def test_existing_attribute_only_gains_missing_values(self):
		if frappe.db.exists("Item Attribute", "Fit"):
			frappe.delete_doc("Item Attribute", "Fit", force=True)
		make_attribute("Fit", [("slim", "SL"), ("Tailored", "TAILORED")])

		add_store_options("Fashion")

		fit_values = get_values_by_attribute(["Fit"])["Fit"]
		self.assertEqual(list(fit_values), ["slim", "Tailored", "Regular", "Relaxed", "Oversized"])
		self.assertEqual(fit_values["slim"], "SL")

	def test_changing_the_store_category_adds_its_options_and_keeps_the_old_ones(self):
		frappe.db.set_single_value("Commera Settings", "store_category", "Fashion")
		add_store_options("Fashion")
		fashion_values = get_values_by_attribute(FASHION_ATTRIBUTES)

		save_store_settings(store_category="Beauty")

		self.assertEqual(frappe.db.get_single_value("Commera Settings", "store_category"), "Beauty")
		beauty_values = get_values_by_attribute(list(CATEGORY_OPTIONS["Beauty"]))
		for attribute, values in CATEGORY_OPTIONS["Beauty"].items():
			self.assertLessEqual(set(values), set(beauty_values[attribute]), attribute)
		values_after_change = get_values_by_attribute(FASHION_ATTRIBUTES)
		for attribute, values in fashion_values.items():
			self.assertLessEqual(set(values), set(values_after_change[attribute]), attribute)

	def test_an_unknown_store_category_is_refused(self):
		frappe.db.set_single_value("Commera Settings", "store_category", "Fashion")

		with self.assertRaises(frappe.ValidationError):
			save_store_settings(store_category="Tyres")

		self.assertEqual(frappe.db.get_single_value("Commera Settings", "store_category"), "Fashion")

	def test_empty_category_gets_only_the_every_store_set(self):
		with patch("commera.catalog.store_options.CATEGORY_OPTIONS", {"Fashion": {"Zz Only Fashion": ["A"]}}):
			add_store_options("")
			add_store_options("Other")
		self.assertFalse(frappe.db.exists("Item Attribute", "Zz Only Fashion"))
		self.assertLessEqual(set(EVERY_STORE_OPTIONS["Size"]), set(get_values_by_attribute(["Size"])["Size"]))

	def test_short_sizes_take_the_abbreviations_of_unused_long_sizes(self):
		make_attribute(TEST_SIZE, [("Small", "S"), ("Large", "L")])

		with (
			patch("commera.catalog.store_options.EVERY_STORE_OPTIONS", {TEST_SIZE: ["S", "M", "L"]}),
			patch("commera.catalog.store_options.CATEGORY_OPTIONS", {}),
		):
			add_store_options("")

		self.assertEqual(
			get_values_by_attribute([TEST_SIZE])[TEST_SIZE],
			{"Small": "SMALL", "Large": "LARGE", "S": "S", "M": "M", "L": "L"},
		)

	def test_a_used_long_size_keeps_its_abbreviation(self):
		attribute = frappe.new_doc("Item Attribute")
		attribute.attribute_name = TEST_SIZE
		attribute.append("item_attribute_values", {"attribute_value": "Small", "abbr": "S"})

		append_attribute_values(attribute, ["S"], {"Small"})

		self.assertEqual(
			{row.attribute_value: row.abbr for row in attribute.item_attribute_values},
			{"Small": "S", "S": "S2"},
		)

	def test_picker_hides_unused_long_sizes_beside_their_short_size(self):
		make_attribute(TEST_SIZE, [("Small", "SMALL"), ("Large", "LARGE"), ("S", "S"), ("Huge", "H")])

		with patch("commera.catalog.attributes.SUPERSEDED_VALUES", {TEST_SIZE: {"Small": "S", "Large": "L"}}):
			values = [row["value"] for row in get_attribute_values(TEST_SIZE)]
			listed = next(row for row in get_attributes() if row["name"] == TEST_SIZE)

		self.assertEqual(values, ["S", "Huge", "Large"])
		self.assertEqual([row["value"] for row in listed["values"]], ["Large", "S", "Huge"])

	def test_picker_keeps_a_long_size_a_product_uses(self):
		with patch("commera.catalog.attributes.SUPERSEDED_VALUES", {TEST_SIZE: {"Small": "S"}}):
			values = get_picker_values(TEST_SIZE, ["Small", "S"], {(TEST_SIZE, "Small"): 1})

		self.assertEqual(values, ["Small", "S"])

	def test_title_attribute_is_not_offered_as_an_option(self):
		ensure_attribute_exists(DEFAULT_OPTION_ATTRIBUTE, DEFAULT_OPTION_VALUE, "STD")

		self.assertNotIn(DEFAULT_OPTION_ATTRIBUTE, [row["name"] for row in get_attributes()])

	def test_add_store_options_skips_usage_and_doc_loads_when_values_already_exist(self):
		add_store_options("")

		with (
			patch(
				"commera.catalog.store_options.get_value_usage_counts",
				side_effect=AssertionError("unexpected"),
			),
			patch("frappe.get_doc", side_effect=AssertionError("unexpected")),
		):
			add_store_options("")

	def test_install_seed_then_erpnext_size_fixture_then_onboarding_keeps_size_saveable(self):
		from erpnext.setup.setup_wizard.operations.install_fixtures import get_preset_records
		from frappe.desk.page.setup_wizard.setup_wizard import make_records

		for attribute in ("Color", "Size"):
			if frappe.db.exists("Item Attribute", attribute):
				frappe.delete_doc("Item Attribute", attribute, ignore_permissions=True, force=True)
		frappe.db.delete("Swatch", {"attribute": "Color"})

		add_install_store_options()
		self.assertTrue(frappe.db.exists("Item Attribute", "Color"))
		self.assertEqual(frappe.db.count("Swatch", {"attribute": "Color"}), len(EVERY_STORE_OPTIONS["Color"]))
		self.assertFalse(frappe.db.exists("Item Attribute", "Size"))

		size_fixture = next(
			record
			for record in get_preset_records("India")
			if record.get("doctype") == "Item Attribute" and record.get("attribute_name") == "Size"
		)
		make_records([size_fixture])

		add_store_options("Fashion")

		size_doc = frappe.get_doc("Item Attribute", "Size")
		size_doc.append("item_attribute_values", {"attribute_value": "4XL", "abbr": "4XL"})
		size_doc.save(ignore_permissions=True)

		values = get_values_by_attribute(["Size"])["Size"]
		self.assertLessEqual({*EVERY_STORE_OPTIONS["Size"], "4XL"}, set(values))
		self.assertEqual(len(values), len({abbr.casefold() for abbr in values.values()}))

	def test_after_install_preseeds_color_and_guards_collection_root(self):
		from commera.setup import migrate

		for step in (
			"sync_for",
			"release_payment_gateways_module",
			"create_customizations",
			"ensure_performance_indexes",
			"create_payment_modes",
			"add_commera_roles",
			"add_naming_series",
			"seed_customer_emails",
			"ensure_abandoned_checkout_flow",
			"set_default_invoice_print_format",
			"populate_search_settings",
			"ensure_storefront_search_index",
			"seed_default_storefront_language",
			"setup_robots_txt",
			"ensure_oauth_client",
			"seed_default_routes",
			"set_live_theme",
			"seed_menu_when_empty",
			"add_default_menus",
			"seed_footer_when_empty",
			"add_plugin_user",
			"set_default_app",
			"enable_commera_flow_skill",
			"get_offline_profile",
		):
			self.enterContext(patch.object(migrate, step))

		for attribute in ("Color", "Size"):
			if frappe.db.exists("Item Attribute", attribute):
				frappe.delete_doc("Item Attribute", attribute, ignore_permissions=True, force=True)
		frappe.db.delete("Swatch", {"attribute": "Color"})

		with (
			patch.object(migrate, "get_root_of", return_value=None),
			patch.object(migrate, "add_store_collections_parent") as add_parent,
		):
			migrate.after_install()

		self.assertTrue(frappe.db.exists("Item Attribute", "Color"))
		self.assertEqual(frappe.db.count("Swatch", {"attribute": "Color"}), len(EVERY_STORE_OPTIONS["Color"]))
		self.assertFalse(frappe.db.exists("Item Attribute", "Size"))
		add_parent.assert_not_called()

		with (
			patch.object(migrate, "get_root_of", return_value="All Item Groups"),
			patch.object(migrate, "add_store_collections_parent") as add_parent,
		):
			migrate.after_install()

		add_parent.assert_called_once_with()
