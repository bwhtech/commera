# Copyright (c) 2026, company@bwhstudios.com and Contributors
# See license.txt

import frappe
from frappe.tests import IntegrationTestCase

from commera.patches import remove_shop_default_theme
from commera.shop_themes.doctype.shop_theme.shop_theme import clear_theme_cache
from commera.shop_themes.doctype.shop_theme_settings.shop_theme_settings import clear_settings_cache

REMOVED = "Shop Default Theme"
SETTINGS = "Shop Default Theme Settings"
CHILD = "ZZ Default Child Theme"


class TestRemoveShopDefaultTheme(IntegrationTestCase):
	def setUp(self):
		self.addCleanup(clear_theme_cache)
		self.addCleanup(clear_settings_cache)
		self.addCleanup(frappe.db.rollback)
		self.insert_theme(REMOVED, parent_theme="Shop Base Theme", theme_settings=SETTINGS)

	def insert_theme(self, name, **values):
		if frappe.db.exists("Shop Theme", name):
			return
		frappe.get_doc(
			doctype="Shop Theme", name=name, theme_name=name, theme_type="Classic", is_standard=1, **values
		).db_insert()

	def get_active_theme(self):
		return frappe.db.get_single_value("Shop Theme Settings", "active_theme")

	def test_a_store_on_the_removed_theme_moves_to_commera_standard(self):
		frappe.db.set_single_value("Shop Theme Settings", "active_theme", REMOVED)

		remove_shop_default_theme.execute()
		remove_shop_default_theme.execute()

		self.assertEqual(self.get_active_theme(), "Commera Standard")
		self.assertFalse(frappe.db.exists("Shop Theme", REMOVED))

	def test_a_store_on_another_theme_keeps_it(self):
		frappe.db.set_single_value("Shop Theme Settings", "active_theme", "Shop Base Theme")

		remove_shop_default_theme.execute()

		self.assertEqual(self.get_active_theme(), "Shop Base Theme")

	def test_a_child_theme_inherits_from_the_base_theme(self):
		self.insert_theme(CHILD, parent_theme=REMOVED, theme_settings=SETTINGS)

		remove_shop_default_theme.execute()

		child = frappe.db.get_value("Shop Theme", CHILD, ["parent_theme", "theme_settings"], as_dict=True)
		self.assertEqual(child, {"parent_theme": "Shop Base Theme", "theme_settings": None})

	def test_homepage_content_is_backed_up_before_it_is_deleted(self):
		singles = frappe.qb.Table("tabSingles")
		frappe.qb.into(singles).columns("doctype", "field", "value").insert(
			SETTINGS, "categories_title", "ZZ Eid picks"
		).run()
		banner = frappe.get_doc(
			doctype="Landing Page Hero Banner",
			name="zz-default-banner",
			parent=SETTINGS,
			parenttype=SETTINGS,
			parentfield="hero_banners",
			banner_image="/files/zz-banner.png",
		)
		banner.db_insert()

		remove_shop_default_theme.execute()

		self.assertFalse(frappe.db.exists("Landing Page Hero Banner", banner.name))
		self.assertFalse(frappe.db.exists("Singles", {"doctype": SETTINGS}))
		backup = frappe.get_last_doc("File", {"file_name": ("like", "shop-default-theme-backup%")})
		self.assertTrue(backup.is_private)
		content = backup.get_content()
		self.assertIn("ZZ Eid picks", content)
		self.assertIn("/files/zz-banner.png", content)
