# Copyright (c) 2026, company@bwhstudios.com and Contributors

import unittest
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from commera.api.admin.theme_files import check_theme, get_theme_file, get_theme_files
from commera.api.admin.theme_layout import get_editor
from commera.shop_themes.doctype.shop_theme.shop_theme import get_theme_context
from commera.shop_themes.sections import get_page_layout
from commera.shop_themes.theme_css import can_build_css, save_output
from commera.shop_themes.theme_records import get_asset_url
from commera.shop_themes.theme_resolver import find_theme_file, read_template_source

STANDARD = "Commera Standard"
PARENT = "ZZ Desk Parent"
THEME = "ZZ Desk Theme"
FOOTER = "sections/footer.html"


def make_layout(section_type):
	return {"sections": [{"id": "a", "type": section_type, "hidden": False, "settings": {}, "blocks": []}]}


def get_section_types(layout):
	return [section["type"] for section in layout["sections"]]


class TestThemeRecords(IntegrationTestCase):
	def setUp(self):
		self.addCleanup(frappe.clear_cache)
		self.addCleanup(frappe.db.rollback)
		self.add_theme(PARENT, STANDARD)
		self.add_theme(THEME, PARENT)

	def add_theme(self, theme_name, parent_theme=STANDARD, **values):
		return frappe.get_doc(
			{
				"doctype": "Shop Theme",
				"theme_name": theme_name,
				"theme_type": "Sections",
				"parent_theme": parent_theme,
				"files_in_desk": 1,
				"module": "Shop Themes",
				**values,
			}
		).insert()

	def add_file(self, path, content, theme=THEME):
		return frappe.get_doc(doctype="Shop Theme File", theme=theme, path=path, content=content).insert()

	def save_home_layout(self, section_type):
		name = frappe.db.get_value("Shop Theme File", {"theme": THEME, "path": "layouts/index.json"})
		content = frappe.as_json(make_layout(section_type))
		frappe.get_doc("Shop Theme File", name).update({"content": content}).save()

	def publish_home(self, theme, section_type):
		layout = frappe.new_doc("Theme Layout", theme=theme, page="index")
		layout.draft_layout = frappe.as_json(make_layout(section_type))
		layout.save().publish()

	def read(self, path):
		return read_template_source(find_theme_file(get_theme_context(THEME)["dirs"], path))[0]

	def test_an_entry_wins_over_the_parent_and_unticking_it_falls_back(self):
		parent_footer = self.read(FOOTER)
		self.add_file(FOOTER, "parent entry", theme=PARENT)
		self.assertEqual(self.read(FOOTER), "parent entry")
		entry = self.add_file(FOOTER, "own entry")
		self.assertEqual(self.read(FOOTER), "own entry")
		entry.enabled = 0
		entry.save()
		self.assertEqual(self.read(FOOTER), "parent entry")
		frappe.delete_doc(
			"Shop Theme File", frappe.db.get_value("Shop Theme File", {"theme": PARENT, "path": FOOTER})
		)
		self.assertEqual(self.read(FOOTER), parent_footer)

	@unittest.skipUnless(can_build_css(), "The Tailwind CLI is not installed")
	def test_saving_html_builds_its_tailwind_classes(self):
		self.add_file(FOOTER, '<footer class="mt-[123px]"></footer>')
		css_url = get_asset_url(THEME, "tailwind.output.css")
		css = frappe.get_doc("File", {"file_url": css_url}).get_content()
		self.assertIn("123px", css if isinstance(css, str) else css.decode())

	def test_code_that_runs_on_the_server_is_refused(self):
		for path, content in (
			("pages/index.py", "import os"),
			("sections/../../x.html", "x"),
			("tailwind.extra.css", '@plugin "./x.js";'),
			("tailwind.extra.css", '@source "/etc";'),
			("tailwind.extra.css", '@import /* ; */ "/etc/passwd";'),
			("tailwind.extra.css", '@import "tailwindcss" source("../../");'),
			("tailwind.extra.css", "@import url(/etc/passwd);"),
		):
			with self.subTest(path=path, content=content), self.assertRaises(frappe.ValidationError):
				self.add_file(path, content)

	def test_a_theme_in_an_app_folder_takes_no_entries(self):
		with self.assertRaises(frappe.ValidationError):
			self.add_file(FOOTER, "x", theme=STANDARD)

	def test_only_a_sections_theme_with_a_parent_can_be_kept_in_desk(self):
		for values in ({"parent_theme": None}, {"theme_type": "Classic", "parent_theme": "Shop Base Theme"}):
			with self.subTest(values), self.assertRaises(frappe.ValidationError):
				self.add_theme("ZZ Refused Theme", **values)

	def test_deleting_the_theme_deletes_its_entries(self):
		frappe.delete_doc("Shop Theme", THEME)
		self.assertFalse(frappe.db.exists("Shop Theme File", {"theme": THEME}))

	def test_files_are_listed_with_the_theme_they_come_from(self):
		self.add_file(FOOTER, "own entry")
		sources = {row["path"]: row["theme"] for row in get_theme_files(THEME)}
		self.assertEqual(sources[FOOTER], THEME)
		self.assertEqual(sources["sections/hero.html"], STANDARD)
		self.assertEqual(get_theme_file(THEME, FOOTER)["content"], "own entry")

	def test_python_and_outside_files_cannot_be_read(self):
		for path in ("pages/index.py", "../commera_standard/README.md", "/etc/passwd"):
			with self.subTest(path), self.assertRaises(frappe.DoesNotExistError):
				get_theme_file(THEME, path)

	def test_check_reports_what_is_wrong_with_the_design(self):
		self.assertEqual([page for page in check_theme(THEME)["pages"] if page["status"] == "Failed"], [])
		self.add_file(
			"sections/hero.html",
			'<b class="rounded-3xl rounded-2xl" style="background:url(/files/other.webp)">{{ 1 / 0 }}</b>',
		)
		save_output(THEME, b".rounded-2xl{border-radius:1rem}")
		report = check_theme(THEME)
		index = next(page for page in report["pages"] if page["page"] == "index")
		self.assertEqual(index["failures"][0]["section"], "hero")
		self.assertIn("rounded-3xl", report["classes_without_css"])
		self.assertNotIn("rounded-2xl", report["classes_without_css"])
		self.assertEqual(report["files_without_entry"], ["/files/other.webp"])

	def test_a_layout_with_an_unknown_section_is_reported(self):
		self.save_home_layout("zz_missing")
		self.assertEqual(check_theme(THEME)["sections_without_schema"], ["zz_missing"])

	def test_the_themes_own_home_wins_over_the_home_its_parent_published(self):
		self.save_home_layout("newsletter")
		self.publish_home(PARENT, "product_list")
		self.assertEqual(
			get_section_types(get_page_layout(get_theme_context(THEME), "index")), ["newsletter"]
		)
		self.assertEqual(get_section_types(get_editor(THEME)["draft_layout"]), ["newsletter"])
		self.publish_home(THEME, "hero")
		self.assertEqual(get_section_types(get_page_layout(get_theme_context(THEME), "index")), ["hero"])

	def test_a_new_theme_starts_from_the_home_its_parent_published(self):
		self.publish_home(PARENT, "product_list")
		self.add_theme("ZZ Desk Child", PARENT)
		layout = get_page_layout(get_theme_context("ZZ Desk Child"), "index")
		self.assertEqual(get_section_types(layout), ["product_list"])

	def test_check_says_when_the_server_built_no_css(self):
		with patch("commera.shop_themes.theme_css.can_build_css", return_value=False):
			self.add_theme("ZZ Unstyled Theme")
		self.assertFalse(check_theme("ZZ Unstyled Theme")["css_built"])
