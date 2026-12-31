# Copyright (c) 2026, company@bwhstudios.com and Contributors

from unittest.mock import patch

import frappe

from commera.api.admin.catalog import (
	create_attribute,
	update_product,
)
from commera.catalog.option_rules import DEFAULT_OPTION_VALUE, TITLE_MAX_LENGTH, get_product_name
from commera.patches import name_products_by_their_option
from commera.sdk.lines import get_cart_options
from commera.shop_themes import jinja_helpers
from commera.tests.test_admin_add_product import AddProductTestCase

PRODUCT = "Style Attribute Variant"


class TestProductOptionNames(AddProductTestCase):
	def setUp(self):
		super().setUp()
		self.title = f"Shoes {self.suffix}"
		shade = create_attribute(f"Name Shade {self.suffix}", "Red, Blue")["name"]
		self.item_template = self.add_product(
			title=self.title,
			options=[{"attribute": shade, "values": ["Red", "Blue"]}],
			price=1000,
		)

	def get_names(self):
		rows = frappe.get_all(
			PRODUCT, filters={"item_style": self.item_template}, fields=["attribute_value", "display_name"]
		)
		return {row.attribute_value: row.display_name for row in rows}

	def test_each_option_is_named_after_its_value_and_the_template_keeps_its_title(self):
		self.assertEqual(self.get_names(), {"Red": f"{self.title} - Red", "Blue": f"{self.title} - Blue"})
		self.assertEqual(frappe.db.get_value("Item", self.item_template, "item_name"), self.title)

	def test_the_value_is_not_repeated_and_the_placeholder_is_not_shown(self):
		self.assertEqual(get_product_name("Shoes - red", "Red"), "Shoes - red")
		self.assertEqual(get_product_name("Redwood Chair", "Red"), "Redwood Chair - Red")
		self.assertEqual(get_product_name("Mug", DEFAULT_OPTION_VALUE), "Mug")
		self.assertEqual(get_product_name("Mug", None), "Mug")
		long_name = get_product_name("T" * TITLE_MAX_LENGTH, "Red")
		self.assertEqual(len(long_name), TITLE_MAX_LENGTH)
		self.assertTrue(long_name.endswith("… - Red"))

	def test_the_cart_drops_a_color_the_title_names_but_always_shows_the_size(self):
		product = frappe._dict(title="Men's Shirt - Red", attribute_value="Red", size="S")
		self.assertEqual(get_cart_options(product), "S")
		product.title = "Men's Shirt"
		self.assertEqual(get_cart_options(product), "Red · S")

	def test_a_new_title_renames_the_options_but_not_a_name_the_merchant_wrote(self):
		blue = frappe.db.get_value(PRODUCT, {"item_style": self.item_template, "attribute_value": "Blue"})
		frappe.db.set_value(PRODUCT, blue, "display_name", "Ocean Runner")

		update_product(self.item_template, title="Sneakers")

		self.assertEqual(self.get_names(), {"Red": "Sneakers - Red", "Blue": "Ocean Runner"})

	def test_the_patch_names_products_that_still_carry_the_template_title(self):
		red = frappe.db.get_value(PRODUCT, {"item_style": self.item_template, "attribute_value": "Red"})
		blue = frappe.db.get_value(PRODUCT, {"item_style": self.item_template, "attribute_value": "Blue"})
		frappe.db.set_value(PRODUCT, red, "display_name", self.title)
		frappe.db.set_value(PRODUCT, blue, "display_name", "Ocean Runner")

		with patch.object(name_products_by_their_option, "enqueue_full_rebuild") as rebuild:
			name_products_by_their_option.execute()
			name_products_by_their_option.execute()

		self.assertEqual(self.get_names(), {"Red": f"{self.title} - Red", "Blue": "Ocean Runner"})
		rebuild.assert_called_once()


class TestThemeEditorUrl(AddProductTestCase):
	def get_url(self, theme_type, *args):
		context = {"theme_type": theme_type, "theme_name": "Commera Standard"}
		with patch.object(jinja_helpers, "get_render_theme_context", return_value=context):
			return jinja_helpers.get_theme_editor_url(*args)

	def test_it_opens_the_page_and_the_record_shown(self):
		self.assertEqual(
			self.get_url("Sections", "product", "red-shoes"),
			"/commera/storefront/theme/Commera%20Standard/editor?page=product&entry=red-shoes",
		)
		self.assertEqual(
			self.get_url("Sections", "index"),
			"/commera/storefront/theme/Commera%20Standard/editor?page=index",
		)

	def test_a_theme_without_sections_has_no_editor(self):
		self.assertIsNone(self.get_url("Classic", "index"))
