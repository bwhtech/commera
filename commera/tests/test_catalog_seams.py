# Copyright (c) 2026, company@bwhstudios.com and Contributors

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from commera.api.admin.variant_pricing import set_variant_prices
from commera.catalog.base_prices import memoize_public_rates
from commera.catalog.option_rules import (
	DEFAULT_OPTION_ATTRIBUTE,
	DEFAULT_OPTION_VALUE,
	DEFAULT_SIZE_VALUE,
	SIZE_ATTRIBUTE,
	ensure_attribute_exists,
	get_default_stock_uom,
	get_new_product_title_limit,
	get_product_name,
	get_size_label,
	get_value_usage_counts,
	get_variant_title,
	make_unique_abbreviation,
	names_option,
	size_sort_key,
)
from commera.tests.test_product_onboarding import ProductOnboardingTestCase


class TestProductOptionsSeam(IntegrationTestCase):
	def test_option_constants_and_pure_helpers(self):
		self.assertEqual(SIZE_ATTRIBUTE, "Size")
		self.assertEqual(DEFAULT_OPTION_ATTRIBUTE, "Title")
		self.assertEqual(DEFAULT_OPTION_VALUE, "Standard")
		self.assertEqual(DEFAULT_SIZE_VALUE, "One Size")

		self.assertEqual(get_size_label(["M", "Cotton"]), "M / Cotton")
		self.assertEqual(get_size_label([]), DEFAULT_SIZE_VALUE)

		self.assertEqual(get_variant_title("Tee", ["Red", "M"]), "Tee - Red - M")
		self.assertEqual(
			get_variant_title("Mug", [DEFAULT_OPTION_VALUE, DEFAULT_SIZE_VALUE]),
			"Mug",
		)

		self.assertTrue(names_option("Red Tee", "red"))
		self.assertFalse(names_option("Bored Tee", "red"))
		self.assertEqual(get_product_name("Red Tee", "Red"), "Red Tee")
		self.assertEqual(get_product_name("Plain Tee", "Blue"), "Plain Tee - Blue")

		self.assertEqual(
			sorted(["XL", "10", "S", "2", "Custom"], key=size_sort_key),
			["2", "10", "S", "XL", "Custom"],
		)
		self.assertEqual(make_unique_abbreviation("Dark Blue", {"db"}), "DB2")
		self.assertEqual(
			get_new_product_title_limit("Color", ["Midnight Blue"]), 140 - len(" - Midnight Blue")
		)

	def test_ensure_attribute_exists_usage_counts_and_default_uom(self):
		suffix = frappe.generate_hash(length=6).upper()
		attribute_name = f"Seam Attr {suffix}"
		created = ensure_attribute_exists(attribute_name, "Alpha", "ALP")
		self.assertEqual(created, attribute_name)
		self.assertTrue(frappe.db.exists("Item Attribute", attribute_name))

		# Calling again is idempotent and does not raise DuplicateEntryError.
		self.assertEqual(ensure_attribute_exists(attribute_name, "Alpha", "ALP"), attribute_name)
		self.assertEqual(get_value_usage_counts([attribute_name]), {})
		self.assertTrue(bool(get_default_stock_uom()))


class TestCatalogPricingSeam(ProductOnboardingTestCase):
	def test_upsert_item_prices_creates_updates_validates_and_clears_cache(self):
		from commera.catalog.pricing import (
			get_buyable_rates,
			get_default_rates,
			get_item_templates_by_item_code,
			get_selling_rates,
			upsert_item_prices,
		)

		first, second = self.size_item_codes
		created = upsert_item_prices(
			{
				(first, self.default_price_list): 200.0,
				(first, self.sale_price_list): 150.0,
				(second, self.default_price_list): 200.0,
			},
			item_template=self.item_template,
		)
		self.assertEqual((created["created"], created["updated"], created["skipped"]), (3, 0, 0))
		self.assertEqual(get_default_rates([first, second]), {first: 200.0, second: 200.0})
		self.assertEqual(get_selling_rates([first, second]), {first: 150.0, second: 200.0})
		self.assertEqual(get_buyable_rates([first, second]), {first: 150.0, second: 200.0})
		self.assertEqual(
			get_item_templates_by_item_code([first, second]),
			{first: self.item_template, second: self.item_template},
		)

		with self.assertRaisesRegex(frappe.ValidationError, "must be higher than the discounted price"):
			upsert_item_prices(
				{(first, self.default_price_list): 100.0},
				item_template=self.item_template,
			)

		with memoize_public_rates():
			self.assertEqual(get_selling_rates([first])[first], 150.0)
			with patch(
				"commera.catalog.pricing.clear_template_price_cache",
				wraps=__import__(
					"commera.catalog.base_prices", fromlist=["clear_template_price_cache"]
				).clear_template_price_cache,
			) as clear_cache:
				updated = upsert_item_prices(
					{
						(first, self.sale_price_list): 140.0,
						(second, self.default_price_list): 200.0,
					},
					item_template=self.item_template,
				)
			self.assertEqual((updated["created"], updated["updated"], updated["skipped"]), (0, 1, 1))
			self.assertTrue(clear_cache.called)
			self.assertEqual(get_selling_rates([first])[first], 140.0)

	def test_set_variant_prices_and_save_size_prices_share_upsert_and_clear_cache(self):
		from commera.api.admin import variant_pricing
		from commera.catalog import pricing
		from commera.catalog.base_prices import clear_template_price_cache

		self.assertIs(variant_pricing.apply_variant_prices, pricing.apply_variant_prices)
		first, second = self.size_item_codes
		set_variant_prices(self.item_template, default_rate=300, sale_rate=250)

		with memoize_public_rates():
			self.assertEqual(pricing.get_selling_rates([first, second]), {first: 250.0, second: 250.0})
			with patch(
				"commera.catalog.pricing.clear_template_price_cache", wraps=clear_template_price_cache
			) as clear_cache:
				counts = set_variant_prices(
					self.item_template, default_rate=300, sale_rate=220, overwrite_existing=1
				)
			self.assertEqual(counts["updated"], 2)
			self.assertTrue(clear_cache.called)
			self.assertEqual(pricing.get_selling_rates([first, second]), {first: 220.0, second: 220.0})

			saved = self.variant.save_size_prices(
				[{"item_code": first, "default_rate": 300, "sale_rate": 210}]
			)
			self.assertEqual(saved, {"created": 0, "updated": 1})
			self.assertEqual(pricing.get_selling_rates([first])[first], 210.0)


class TestCatalogDomainSeams(ProductOnboardingTestCase):
	def make_erpnext_template(self, attributes, combinations):
		from erpnext.controllers.item_variant import create_variant

		template = frappe.new_doc("Item")
		template.item_code = f"SEAM-TPL-{frappe.generate_hash(length=6).upper()}"
		template.item_name = template.item_code
		template.item_group = self.item_group
		template.stock_uom = "Nos"
		template.has_variants = 1
		template.variant_based_on = "Item Attribute"
		for attribute in attributes:
			template.append("attributes", {"attribute": attribute})
		template.insert()
		variants = [create_variant(template.name, combo).insert().name for combo in combinations]
		return template.name, variants

	def make_named_attribute(self, label, values):
		attribute = frappe.new_doc("Item Attribute")
		attribute.attribute_name = f"Seam {label} {frappe.generate_hash(length=6).upper()}"
		for value in values:
			attribute.append("item_attribute_values", {"attribute_value": value, "abbr": value[:3].upper()})
		attribute.insert()
		return attribute.name

	def test_erpnext_import_add_product_populates_option_values(self):
		from commera.catalog.option_rules import VARIANT_OPTION_VALUE
		from commera.catalog.options import add_missing_attribute_values
		from commera.catalog.swatches import COLOUR_ATTRIBUTE
		from commera.importers import erpnext_items as erpnext_import

		ensure_attribute_exists(COLOUR_ATTRIBUTE, "Red", "RED")
		ensure_attribute_exists(SIZE_ATTRIBUTE, DEFAULT_SIZE_VALUE, "OS")
		ensure_attribute_exists(DEFAULT_OPTION_ATTRIBUTE, DEFAULT_OPTION_VALUE, "STD")
		add_missing_attribute_values(COLOUR_ATTRIBUTE, ["Red"])
		add_missing_attribute_values(SIZE_ATTRIBUTE, ["S", "M"])
		material = self.make_named_attribute("Material", ["Cotton"])
		storage = self.make_named_attribute("Storage", ["64 GB"])

		plain = self.make_plain_item()
		two_opt, (red_s, red_m) = self.make_erpnext_template(
			[COLOUR_ATTRIBUTE, SIZE_ATTRIBUTE],
			[{COLOUR_ATTRIBUTE: "Red", SIZE_ATTRIBUTE: "S"}, {COLOUR_ATTRIBUTE: "Red", SIZE_ATTRIBUTE: "M"}],
		)
		three_opt, (red_s_cotton,) = self.make_erpnext_template(
			[COLOUR_ATTRIBUTE, SIZE_ATTRIBUTE, material],
			[{COLOUR_ATTRIBUTE: "Red", SIZE_ATTRIBUTE: "S", material: "Cotton"}],
		)
		four_opt, (folded_item,) = self.make_erpnext_template(
			[COLOUR_ATTRIBUTE, SIZE_ATTRIBUTE, material, storage],
			[{COLOUR_ATTRIBUTE: "Red", SIZE_ATTRIBUTE: "S", material: "Cotton", storage: "64 GB"}],
		)

		for plan in erpnext_import.plan_products([plain, two_opt, three_opt, four_opt]):
			erpnext_import.add_product(plan)

		def read_option_rows(item_template):
			variant_names = frappe.get_all(
				"Style Attribute Variant", filters={"item_style": item_template}, pluck="name"
			)
			return [
				(row.item_code, row.attribute, row.value, row.position)
				for row in frappe.get_all(
					VARIANT_OPTION_VALUE,
					filters={"parenttype": "Style Attribute Variant", "parent": ["in", variant_names]},
					fields=["item_code", "attribute", "value", "position"],
					order_by="item_code asc, position asc",
				)
			]

		self.assertEqual(read_option_rows(plain), [(plain, SIZE_ATTRIBUTE, DEFAULT_SIZE_VALUE, 2)])
		self.assertEqual(
			set(read_option_rows(two_opt)),
			{(red_s, SIZE_ATTRIBUTE, "S", 2), (red_m, SIZE_ATTRIBUTE, "M", 2)},
		)
		self.assertEqual(
			read_option_rows(three_opt),
			[(red_s_cotton, SIZE_ATTRIBUTE, "S", 2), (red_s_cotton, material, "Cotton", 3)],
		)
		self.assertEqual(
			read_option_rows(four_opt),
			[(folded_item, SIZE_ATTRIBUTE, "S", 2), (folded_item, material, "Cotton", 3)],
		)

	def test_publish_blockers_and_publish_drafts_seam(self):
		from commera.catalog.pricing import upsert_item_prices
		from commera.catalog.publish import (
			get_publish_blockers,
			get_unpublishable_options,
			publish_drafts,
		)

		blockers = get_publish_blockers([self.variant.name])
		self.assertEqual(blockers[self.variant.name], ["Add a price before publishing"])
		self.assertIn(self.variant.name, [row["variant"] for row in get_unpublishable_options(limit=0)])

		draft = frappe.db.get_value(
			"Style Attribute Variant",
			self.variant.name,
			["name", "item_style", "attribute_value"],
			as_dict=True,
		)
		blocked_result = publish_drafts([draft])
		self.assertEqual(blocked_result["published"], 0)
		self.assertEqual(len(blocked_result["not_published"]), 1)

		upsert_item_prices(
			{(code, self.default_price_list): 250.0 for code in self.size_item_codes},
			item_template=self.item_template,
		)
		self.assertEqual(get_publish_blockers([self.variant.name])[self.variant.name], [])

		published_result = publish_drafts([draft])
		self.assertEqual(published_result["published"], 1)
		self.assertEqual(published_result["not_published"], [])
		self.assertEqual(frappe.db.get_value("Style Attribute Variant", self.variant.name, "is_published"), 1)

	def test_variants_and_recommendations_seams(self):
		from commera.catalog.pricing import upsert_item_prices
		from commera.catalog.recommendations import get_recommended_products
		from commera.catalog.variants import get_category, get_ecommerce_stock, get_variant_names

		self.assertEqual(get_category(self.item_group), self.item_group)
		self.assertEqual(get_variant_names([self.item_template]), [self.variant.name])
		self.assertEqual(get_ecommerce_stock(self.size_item_codes), {})

		# Create a second published product in the same item group to verify recommendations.
		second_item = self.make_plain_item()
		upsert_item_prices({(second_item, self.default_price_list): 199.0}, item_template=second_item)
		ensure_attribute_exists(DEFAULT_OPTION_ATTRIBUTE, DEFAULT_OPTION_VALUE, "STD")
		second_cfg = frappe.get_doc(
			{
				"doctype": "Style Attribute Configurator",
				"item_template": second_item,
				"item_attribute": DEFAULT_OPTION_ATTRIBUTE,
			}
		)
		second_cfg.flags.skip_variant_generation = True
		second_cfg.insert()
		second_variant = frappe.get_doc(
			{
				"doctype": "Style Attribute Variant",
				"configurator": second_cfg.name,
				"item_style": second_item,
				"attribute_value": DEFAULT_OPTION_VALUE,
				"attribute_name": DEFAULT_OPTION_VALUE,
				"display_name": second_item,
				"item_group": self.item_group,
				"is_published": 1,
				"sizes": [{"size": DEFAULT_SIZE_VALUE, "item_code": second_item}],
			}
		).insert()

		recommended = get_recommended_products(self.variant, limit=8)
		self.assertIn(second_variant.name, [card["name"] for card in recommended])
