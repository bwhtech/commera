# Copyright (c) 2026, company@bwhstudios.com and Contributors
# See license.txt

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from commera.patches import remove_summer_theme
from commera.shop_themes.doctype.shop_theme.shop_theme import clear_theme_cache
from commera.shop_themes.doctype.shop_theme_settings.shop_theme_settings import clear_settings_cache

CHILD_THEME = "ZZ Summer Child Theme"
TEST_ITEM = "ZZ-SUMMER-IMAGE-ITEM"
TEST_VARIANT = "ZZ-SUMMER-IMAGE-VARIANT"


class TestRemoveSummerTheme(IntegrationTestCase):
	def setUp(self):
		self.addCleanup(clear_theme_cache)
		self.addCleanup(clear_settings_cache)
		self.addCleanup(frappe.db.rollback)

	def insert_theme(self, name: str, *, parent_theme: str | None = None, theme_settings: str | None = None):
		if frappe.db.exists("Shop Theme", name):
			frappe.db.set_value(
				"Shop Theme",
				name,
				{"parent_theme": parent_theme, "theme_settings": theme_settings, "is_standard": 1},
				update_modified=False,
			)
			return
		frappe.get_doc(
			{
				"doctype": "Shop Theme",
				"name": name,
				"theme_name": name,
				"theme_type": "Sections",
				"is_standard": 1,
				"parent_theme": parent_theme,
				"theme_settings": theme_settings,
			}
		).db_insert()

	def insert_layout(self, theme: str, page: str = "index") -> str:
		name = f"{theme}-{page}"
		if not frappe.db.exists("Theme Layout", name):
			frappe.get_doc(
				{
					"doctype": "Theme Layout",
					"name": name,
					"theme": theme,
					"page": page,
					"draft_layout": '{"sections": []}',
					"published_layout": '{"sections": []}',
				}
			).db_insert()
		return name

	def test_active_summer_theme_switches_to_commera_standard(self):
		self.insert_theme("Commera Standard")
		self.insert_theme("Summer Theme")
		frappe.db.set_single_value("Shop Theme Settings", "active_theme", "Summer Theme")

		with patch.object(remove_summer_theme, "drop_removed_tables"):
			remove_summer_theme.execute()

		self.assertEqual(
			frappe.db.get_single_value("Shop Theme Settings", "active_theme"),
			"Commera Standard",
		)
		self.assertFalse(frappe.db.exists("Shop Theme", "Summer Theme"))

	def test_active_non_summer_theme_is_untouched(self):
		self.insert_theme("Commera Standard")
		self.insert_theme("Shop Default Theme")
		frappe.db.set_single_value("Shop Theme Settings", "active_theme", "Shop Default Theme")

		with patch.object(remove_summer_theme, "drop_removed_tables"):
			remove_summer_theme.execute()

		self.assertEqual(
			frappe.db.get_single_value("Shop Theme Settings", "active_theme"),
			"Shop Default Theme",
		)

	def test_child_themes_and_layouts_are_repointed_and_cleaned_up(self):
		self.insert_theme("Commera Standard")
		self.insert_theme("Summer Theme", theme_settings="Summer Theme Settings")
		self.insert_theme(CHILD_THEME, parent_theme="Summer Theme", theme_settings="Summer Theme Settings")
		summer_layout = self.insert_layout("Summer Theme", "index")
		standard_layout = self.insert_layout("Commera Standard", "zz-keep")

		with patch.object(remove_summer_theme, "drop_removed_tables"):
			remove_summer_theme.execute()

		child = frappe.db.get_value(
			"Shop Theme", CHILD_THEME, ["parent_theme", "theme_settings"], as_dict=True
		)
		self.assertEqual(child.parent_theme, "Commera Standard")
		self.assertIsNone(child.theme_settings)
		self.assertFalse(frappe.db.exists("Theme Layout", summer_layout))
		self.assertTrue(frappe.db.exists("Theme Layout", standard_layout))

	def test_summer_content_is_backed_up_and_unusable_child_layouts_are_dropped(self):
		self.insert_theme("Commera Standard")
		self.insert_theme("Summer Theme")
		self.insert_theme(CHILD_THEME, parent_theme="Summer Theme")
		summer_section = {"id": "slides", "type": "hero_slider", "settings": {"title": "Eid sale"}}
		shared_section = {"id": "news", "type": "newsletter", "settings": {}, "blocks": []}
		for theme, page, section in (
			("Summer Theme", "index", summer_section),
			(CHILD_THEME, "index", summer_section),
			(CHILD_THEME, "footer_group", shared_section),
		):
			name = self.insert_layout(theme, page)
			frappe.db.set_value(
				"Theme Layout", name, "published_layout", frappe.as_json({"sections": [section]})
			)

		with patch.object(remove_summer_theme, "drop_removed_tables"):
			remove_summer_theme.execute()

		self.assertFalse(frappe.db.exists("Theme Layout", f"{CHILD_THEME}-index"))
		self.assertTrue(frappe.db.exists("Theme Layout", f"{CHILD_THEME}-footer_group"))
		backup = frappe.get_last_doc("File", {"file_name": ("like", "summer-theme-backup%")})
		self.assertTrue(backup.is_private)
		layouts = {row["name"]: row for row in frappe.parse_json(backup.get_content())["theme_layouts"]}
		self.assertIn("Eid sale", layouts["Summer Theme-index"]["published_layout"])
		self.assertIn("Eid sale", layouts[f"{CHILD_THEME}-index"]["published_layout"])

	def test_demo_image_urls_and_orphan_rows_are_migrated(self):
		old_item_image = "/assets/commera/themes/summer_theme/images/shop/product/1.png"
		old_variant_image = "/assets/commera/themes/summer_theme/images/products/lady-1.png"
		other_image = "/assets/commera/images/commera.svg"

		frappe.get_doc(
			{
				"doctype": "Item",
				"name": TEST_ITEM,
				"item_code": TEST_ITEM,
				"item_name": TEST_ITEM,
				"item_group": "All Item Groups",
				"stock_uom": "Nos",
				"image": old_item_image,
			}
		).db_insert()
		frappe.get_doc(
			{
				"doctype": "Style Attribute Variant",
				"name": TEST_VARIANT,
				"configurator": "ZZ-CFG",
				"item_style": TEST_ITEM,
				"attribute_value": "Pink",
				"display_name": "Test Variant",
				"og_image": old_variant_image,
			}
		).db_insert()
		product_slide = frappe.get_doc(
			{
				"doctype": "Website Slideshow Item",
				"name": "zz-product-slide",
				"parent": TEST_VARIANT,
				"parenttype": "Style Attribute Variant",
				"parentfield": "images",
				"image": old_variant_image,
			}
		)
		product_slide.db_insert()
		kept_slide = frappe.get_doc(
			{
				"doctype": "Website Slideshow Item",
				"name": "zz-other-slide",
				"parent": TEST_VARIANT,
				"parenttype": "Style Attribute Variant",
				"parentfield": "images",
				"image": other_image,
			}
		)
		kept_slide.db_insert()
		orphan_slide = frappe.get_doc(
			{
				"doctype": "Website Slideshow Item",
				"name": "zz-orphan-summer-slide",
				"parent": "Summer Theme Settings",
				"parenttype": "Summer Theme Settings",
				"parentfield": "shop_by_category",
				"image": old_item_image,
			}
		)
		orphan_slide.db_insert()

		singles = frappe.qb.Table("tabSingles")
		(
			frappe.qb.into(singles)
			.columns("doctype", "field", "value")
			.insert("Summer Theme Settings", "products_title", "Summer Picks")
			.run()
		)

		with patch.object(remove_summer_theme, "drop_removed_tables"):
			remove_summer_theme.execute()

		self.assertEqual(
			frappe.db.get_value("Item", TEST_ITEM, "image"),
			"/assets/commera/images/demo/fashion/shop/product/1.png",
		)
		self.assertEqual(
			frappe.db.get_value("Style Attribute Variant", TEST_VARIANT, "og_image"),
			"/assets/commera/images/demo/fashion/products/lady-1.png",
		)
		self.assertEqual(
			frappe.db.get_value("Website Slideshow Item", product_slide.name, "image"),
			"/assets/commera/images/demo/fashion/products/lady-1.png",
		)
		self.assertEqual(
			frappe.db.get_value("Website Slideshow Item", kept_slide.name, "image"),
			other_image,
		)
		self.assertFalse(frappe.db.exists("Website Slideshow Item", orphan_slide.name))
		self.assertFalse(
			frappe.qb.from_(singles)
			.select(singles.field)
			.where(singles.doctype == "Summer Theme Settings")
			.run()
		)

	def test_execute_is_idempotent(self):
		self.insert_theme("Commera Standard")
		self.insert_theme("Summer Theme")
		self.insert_theme("Pixio Theme")
		frappe.db.set_single_value("Shop Theme Settings", "active_theme", "Pixio Theme")

		with patch.object(remove_summer_theme, "drop_removed_tables"):
			remove_summer_theme.execute()
			remove_summer_theme.execute()

		self.assertEqual(
			frappe.db.get_single_value("Shop Theme Settings", "active_theme"),
			"Commera Standard",
		)
		self.assertFalse(frappe.db.exists("Shop Theme", "Summer Theme"))
		self.assertFalse(frappe.db.exists("Shop Theme", "Pixio Theme"))

	def test_drop_removed_tables_only_drops_existing_child_tables(self):
		existing = {"Summer Hero Slide", "Pixio Promo Banner"}
		with (
			patch.object(frappe.db, "table_exists", side_effect=lambda dt: dt in existing),
			patch.object(frappe.db, "sql_ddl") as sql_ddl,
		):
			remove_summer_theme.drop_removed_tables()

		self.assertEqual(sql_ddl.call_count, 2)
		queries = [call.args[0] for call in sql_ddl.call_args_list]
		self.assertTrue(any("tabSummer Hero Slide" in query for query in queries))
		self.assertTrue(any("tabPixio Promo Banner" in query for query in queries))
