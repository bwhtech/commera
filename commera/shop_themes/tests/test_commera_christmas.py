# Copyright (c) 2026, company@bwhstudios.com and Contributors
# See license.txt

import re
from pathlib import Path

import frappe
from frappe.tests import IntegrationTestCase

from commera.shop_themes.doctype.shop_theme.shop_theme import get_theme_context
from commera.shop_themes.sections import get_page_layout, get_section_schema, validate_layout

THEME = "Commera Christmas"
THEMES_DIR = Path(frappe.get_app_path("commera", "themes"))
COPIED_TEMPLATES = (
	"sections/main_product.html",
	"sections/main_collection.html",
	"components/macros/product_card.html",
)
BEHAVIOUR = re.compile(
	r"""(?:x-[\w.:-]+|@[\w.:-]+|\s:[\w-]+)=(?:"[^"]*"|'[^']*')|_\("[^"]*"\)|{%-?\s*(?:if|elif|for)[^%]*%}"""
)


class TestCommeraChristmas(IntegrationTestCase):
	def setUp(self):
		frappe.db.delete("Theme Layout", {"theme": THEME})
		self.addCleanup(frappe.db.rollback)
		self.theme_context = get_theme_context(THEME)

	def test_the_home_page_it_ships_can_be_saved_in_the_editor(self):
		layout = get_page_layout(self.theme_context, "index")

		validate_layout(self.theme_context, layout, "index")

		self.assertEqual(layout["sections"][0]["type"], "ornament_hero")

	def test_copied_templates_keep_the_behaviour_of_the_standard_ones(self):
		for template in COPIED_TEMPLATES:
			standard, christmas = (
				(THEMES_DIR / theme / template).read_text()
				for theme in ("commera_standard", "commera_christmas")
			)
			missing = [match for match in BEHAVIOUR.findall(standard) if match not in christmas]
			self.assertEqual(missing, [], template)

	def test_copied_sections_keep_the_settings_of_the_standard_ones(self):
		standard_dirs = get_theme_context("Commera Standard")["dirs"]
		for section in ("main_product", "main_collection"):
			standard = get_section_schema(standard_dirs, section)
			christmas = get_section_schema(self.theme_context["dirs"], section)
			self.assertEqual(christmas["blocks"], standard["blocks"])
			for setting in standard["settings"]:
				self.assertIn(setting, christmas["settings"])
