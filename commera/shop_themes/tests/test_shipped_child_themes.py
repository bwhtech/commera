# Copyright (c) 2026, company@bwhstudios.com and Contributors
# See license.txt

import re
from pathlib import Path

import frappe
from frappe.tests import IntegrationTestCase

from commera.shop_themes.doctype.shop_theme.shop_theme import get_theme_context
from commera.shop_themes.sections import get_page_layout, get_section_schema, validate_layout

PARENT = "Commera Standard"
FIRST_HOME_SECTIONS = {
	"Commera Atelier": "photo_hero",
	"Commera Avenue": "campaign_hero",
	"Commera Volt": "inset_hero",
	"Commera Meadow": "split_hero",
	"Commera Bazaar": "department_hero",
	"Commera Solo": "shape_hero",
}
THEMES_DIR = Path(frappe.get_app_path("commera", "themes"))
COPIED_TEMPLATES = (
	"sections/main_product.html",
	"sections/main_collection.html",
	"components/macros/product_card.html",
	"components/product_grid.html",
)
BEHAVIOUR = re.compile(
	r"""(?:x-[\w.:-]+|@[\w.:-]+|\s:(?!class)[\w-]+)=(?:"[^"]*"|'[^']*')|_\("[^"]*"\)|{%-?\s*(?:if|elif|for)[^%]*%}"""
)


class TestShippedChildThemes(IntegrationTestCase):
	def setUp(self):
		frappe.db.delete("Theme Layout", {"theme": ("in", [PARENT, *FIRST_HOME_SECTIONS])})
		self.addCleanup(frappe.db.rollback)

	def test_the_pages_they_ship_can_be_saved_in_the_editor(self):
		for theme, first_section in FIRST_HOME_SECTIONS.items():
			theme_context = get_theme_context(theme)
			for page in ("index", "products", "product"):
				with self.subTest(theme=theme, page=page):
					layout = get_page_layout(theme_context, page)
					validate_layout(theme_context, layout, page)
			with self.subTest(theme=theme):
				home = get_page_layout(theme_context, "index")
				self.assertEqual(home["sections"][0]["type"], first_section)

	def test_copied_templates_keep_the_behaviour_of_the_standard_ones(self):
		for theme in FIRST_HOME_SECTIONS:
			for template in COPIED_TEMPLATES:
				copy_path = THEMES_DIR / frappe.scrub(theme) / template
				if not copy_path.exists():
					continue
				standard = (THEMES_DIR / "commera_standard" / template).read_text()
				copy = copy_path.read_text()
				with self.subTest(theme=theme, template=template):
					self.assertEqual([part for part in BEHAVIOUR.findall(standard) if part not in copy], [])

	def test_copied_sections_keep_the_settings_of_the_standard_ones(self):
		standard_dirs = get_theme_context(PARENT)["dirs"]
		for theme in FIRST_HOME_SECTIONS:
			for section in ("main_product", "main_collection"):
				with self.subTest(theme=theme, section=section):
					standard = get_section_schema(standard_dirs, section)
					copy = get_section_schema(get_theme_context(theme)["dirs"], section)
					self.assertEqual(copy["blocks"], standard["blocks"])
					copied_settings = {setting["id"] for setting in copy["settings"]}
					self.assertLessEqual({setting["id"] for setting in standard["settings"]}, copied_settings)
