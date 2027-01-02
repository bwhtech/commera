# Copyright (c) 2026, company@bwhstudios.com and Contributors

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils.file_manager import save_file
from frappe.utils.nestedset import NestedSetChildExistsError

from commera.api.admin.theme_files import check_theme, get_theme_file, get_theme_files
from commera.api.admin.theme_layout import get_editor
from commera.shop_themes.doctype.shop_theme.shop_theme import DESK_THEME_FOLDERS, get_theme_context
from commera.shop_themes.doctype.shop_theme_file.shop_theme_file import get_children
from commera.shop_themes.sections import get_page_layout
from commera.shop_themes.theme_css import can_build_css, save_output
from commera.shop_themes.theme_export import point_to_parent_folders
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
			("tailwind.extra.css", '.a{content:"/*"} @plugin "./x.js"; .b{content:"*/"}'),
			("tailwind.extra.css", ".a{content:'/*'} @config './x.js'; .b{content:'*/'}"),
			("tailwind.extra.css", '.a{content:"\\"/*"} @import "/etc/passwd"; .b{content:"*/"}'),
			("tailwind.extra.css", '@\\70 lugin "./x.js";'),
			("tailwind.extra.css", '@import "\\2f etc/passwd";'),
			("tailwind.extra.css", '@import "\\2e\\2e/\\2e\\2e/secret.css";'),
		):
			with self.subTest(path=path, content=content), self.assertRaises(frappe.ValidationError):
				self.add_file(path, content)

	def test_css_comments_and_single_parent_imports_remain_allowed(self):
		entry = self.add_file(
			"tailwind.extra.css",
			'/* note: never use @plugin here */\n@import "../commera_standard/tailwind.input.css";\n.a{content:"@plugin";}',
		)
		self.assertEqual(entry.path, "tailwind.extra.css")

	def test_a_theme_in_an_app_folder_takes_no_entries(self):
		with self.assertRaises(frappe.ValidationError):
			self.add_file(FOOTER, "x", theme=STANDARD)

	def test_a_theme_that_cannot_be_kept_in_desk_is_refused(self):
		for values in ({"parent_theme": None}, {"theme_type": "Classic", "parent_theme": "Shop Base Theme"}):
			with (
				self.subTest(values),
				patch.dict(frappe.conf, {"developer_mode": 0}),
				self.assertRaises(frappe.ValidationError),
			):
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

	def test_a_collection_named_by_its_record_and_not_its_handle_is_reported(self):
		collection = frappe.get_doc(doctype="Commera Collection", title="ZZ Off Menu").insert()
		layout = make_layout("featured_products")
		entry = frappe.get_doc("Shop Theme File", {"theme": THEME, "path": "layouts/index.json"})
		for handle, missing in ((collection.name, [collection.name]), (collection.route_slug, [])):
			layout["sections"][0]["settings"] = {"source": "collection", "collection": handle}
			entry.update({"content": frappe.as_json(layout)}).save()
			report = check_theme(THEME)
			index = next(page for page in report["pages"] if page["page"] == "index")
			self.assertEqual(report["missing_collections"], missing)
			self.assertEqual(index["status"], "Failed" if missing else "OK", index)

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

	def get_paths(self, **filters):
		return set(frappe.get_all("Shop Theme File", {"theme": THEME, **filters}, pluck="path"))

	def get_file(self, path):
		return frappe.get_doc("Shop Theme File", {"theme": THEME, "path": path})

	def test_a_new_theme_starts_with_the_folders_of_a_theme_in_code(self):
		self.assertEqual(self.get_paths(is_group=1), set(DESK_THEME_FOLDERS))
		self.assertLessEqual(
			{
				"sections/rich_text.html",
				"sections/rich_text.json",
				"layouts/index.json",
				"tailwind.input.css",
			},
			self.get_paths(is_group=0),
		)
		root = {row.title for row in get_children("Shop Theme File", THEME, THEME)}
		self.assertLessEqual({"sections", "tailwind.input.css"}, root)
		macros = get_children("Shop Theme File", self.get_file("components").name, THEME)
		self.assertEqual([row.title for row in macros], ["macros"])

	def test_a_path_and_a_folder_with_a_name_give_the_same_file(self):
		by_path = self.add_file("sections/promo/card.html", "x")
		folder = self.get_file("sections/promo")
		self.assertEqual((by_path.file_name, by_path.parent_shop_theme_file), ("card.html", folder.name))
		by_name = frappe.get_doc(
			doctype="Shop Theme File",
			theme=THEME,
			parent_shop_theme_file=folder.name,
			file_name="badge.html",
			content="x",
		).insert()
		self.assertEqual(by_name.path, "sections/promo/badge.html")

	def test_renaming_a_folder_moves_the_files_inside(self):
		self.add_file("components/macros/badge.html", "badge")
		folder = self.get_file("components/macros")
		folder.file_name = "parts"
		folder.save()
		self.assertEqual(self.read("components/parts/badge.html"), "badge")
		self.assertNotIn("components/macros/badge.html", self.get_paths())

		components = self.get_file("components")
		components.file_name = "other"
		with self.assertRaises(frappe.ValidationError):
			components.save()

	def test_a_folder_with_files_is_not_deleted(self):
		with self.assertRaises(NestedSetChildExistsError):
			self.get_file("sections").delete()

	def test_ticking_is_standard_moves_the_files_into_the_app(self):
		app_path = Path(tempfile.mkdtemp())
		self.addCleanup(shutil.rmtree, app_path)
		self.add_file(FOOTER, "own footer")
		image = save_file("zz-desk-hero.webp", b"image", "Shop Theme", THEME, is_private=0)
		self.addCleanup(Path(image.get_full_path()).unlink, missing_ok=True)
		frappe.get_doc(
			doctype="Shop Theme File", theme=THEME, path="images/hero.webp", file=image.file_url
		).insert()
		self.add_file("sections/promo.html", f'<img src="{image.file_url}">')

		theme = frappe.get_doc("Shop Theme", THEME)
		theme.update({"is_standard": 1, "module": "Shop Themes"})
		with patch.dict(frappe.conf, {"developer_mode": 0}), self.assertRaises(frappe.ValidationError):
			theme.save()

		theme.reload()
		theme.update({"is_standard": 1, "module": "Shop Themes"})
		get_app_path = frappe.get_app_path
		with (
			patch.dict(frappe.conf, {"developer_mode": 1}),
			patch(
				"commera.shop_themes.doctype.shop_theme.shop_theme.frappe.get_app_path",
				side_effect=lambda app, *parts: str(app_path) if not parts else get_app_path(app, *parts),
			),
			patch("commera.shop_themes.doctype.shop_theme.shop_theme.export_module_json") as export,
		):
			theme.save()

		theme_dir = app_path / "themes" / "zz_desk_theme"
		public_dir = app_path / "public" / "themes" / "zz_desk_theme"
		self.assertEqual((theme_dir / FOOTER).read_text(), "own footer")
		self.assertEqual((public_dir / "images/hero.webp").read_bytes(), b"image")
		self.assertIn(
			"/assets/commera/themes/zz_desk_theme/images/hero.webp",
			(theme_dir / "sections/promo.html").read_text(),
		)
		self.assertEqual(self.get_paths(), set())
		self.assertTrue(frappe.db.exists("File", image.name))
		self.assertTrue(export.call_args.kwargs["is_standard"])

	def test_a_file_that_is_off_blocks_the_move_into_an_app(self):
		entry = self.add_file(FOOTER, "own footer")
		entry.enabled = 0
		entry.save()
		theme = frappe.get_doc("Shop Theme", THEME)
		theme.update({"is_standard": 1, "module": "Shop Themes"})
		with (
			patch.dict(frappe.conf, {"developer_mode": 1}),
			self.assertRaisesRegex(frappe.ValidationError, FOOTER),
		):
			theme.save()

	def test_css_moved_into_another_app_still_finds_its_parent(self):
		css = '@import "../commera_standard/tailwind.input.css";\n@source "../commera_standard";'
		with patch(
			"commera.shop_themes.theme_export.get_theme_app",
			side_effect=lambda theme: "my_shop" if theme == THEME else "commera",
		):
			moved = point_to_parent_folders(frappe.get_doc("Shop Theme", THEME), css)
		folder = "../../../../commera/commera/themes/commera_standard"
		self.assertEqual(moved, f'@import "{folder}/tailwind.input.css";\n@source "{folder}";')
