import json
import os
from unittest.mock import patch

import frappe
import requests
from frappe.tests import IntegrationTestCase
from frappe.utils.file_manager import save_file

from commera.api.admin.theme import (
	activate_theme,
	delete_theme,
	get_editor_data,
	get_store_themes,
	install_store_theme,
)
from commera.cloud.theme_store import fetch_catalog
from commera.cloud.urls import CLOUD_URL_CONFIG_KEY
from commera.shop_themes.doctype.shop_theme.shop_theme import get_theme_context, resolve_active_theme
from commera.shop_themes.theme_records import get_records
from commera.shop_themes.theme_resolver import find_theme_file, read_template_source

STORE_URL = "https://cloud.example.test"
THEME = "ZZ Store Theme"
IMAGE_URL = f"{STORE_URL}/assets/zz-store-hero.webp"
FONT_URL = f"{STORE_URL}/assets/zz-store.woff2"
CSS_URL = f"{STORE_URL}/assets/tailwind.output.css"
CARD = {"name": "zz-store", "theme_name": THEME, "description": "ZZ look", "thumbnail": IMAGE_URL}
BUNDLE = {
	**CARD,
	"version": "1.2.0",
	"parent_theme": "Commera Standard",
	"files": [
		{"path": "tailwind.output.css", "url": CSS_URL},
		{"path": "fonts/zz-store.woff2", "url": FONT_URL},
		{"path": "images/zz-store-hero.webp", "url": IMAGE_URL},
		{"path": "sections/footer.html", "content": f'<footer><img src="{IMAGE_URL}"></footer>'},
	],
}


def make_response(content, status_code=200):
	response = requests.Response()
	response.status_code = status_code
	response._content = content if isinstance(content, bytes) else json.dumps(content).encode()
	return response


class TestThemeStore(IntegrationTestCase):
	def setUp(self):
		self.addCleanup(frappe.clear_cache)
		self.addCleanup(frappe.db.rollback)
		self.addCleanup(fetch_catalog.clear_cache)
		self.addCleanup(frappe.set_user, "Administrator")
		fetch_catalog.clear_cache()
		self.enterContext(patch.dict(frappe.conf, {CLOUD_URL_CONFIG_KEY: STORE_URL}))
		self.responses = {
			f"{STORE_URL}/v1/themes": make_response({"themes": [CARD]}),
			f"{STORE_URL}/v1/themes/zz-store": make_response(BUNDLE),
			IMAGE_URL: make_response(b"zz store image"),
			FONT_URL: make_response(b"zz store font"),
			CSS_URL: make_response(f"@font-face{{src:url({FONT_URL})}}".encode()),
		}
		self.get = self.enterContext(
			patch("commera.cloud.theme_store.requests.get", side_effect=lambda url, **_: self.responses[url])
		)

	def test_an_installed_theme_joins_the_library_and_is_marked_in_the_store(self):
		live_theme = resolve_active_theme()
		self.assertIsNone(get_store_themes()[0]["installed_theme"])

		screen = install_store_theme("zz-store")

		installed = next(theme for theme in screen["themes"] if theme["name"] == THEME)
		self.assertEqual(installed["source"], "Commera")
		self.assertEqual(installed["description"], "ZZ look")
		self.assertEqual(resolve_active_theme(), live_theme)
		self.assertEqual(get_store_themes()[0]["installed_theme"], THEME)

	def test_a_running_install_shows_in_the_store_and_refuses_a_second_one(self):
		seen = []
		download = self.get.side_effect

		def open_page_while_downloading(url, **kwargs):
			if url == IMAGE_URL:
				seen.append(get_store_themes()[0]["installing"])
				self.assertRaisesRegex(
					frappe.ValidationError, "already being", install_store_theme, "zz-store"
				)
			return download(url, **kwargs)

		self.get.side_effect = open_page_while_downloading
		install_store_theme("zz-store")
		self.assertEqual(seen, [True])

	def test_installing_again_changes_nothing(self):
		install_store_theme("zz-store")
		theme = frappe.get_doc("Shop Theme", THEME).as_dict()
		files = frappe.get_all("Shop Theme File", {"theme": THEME}, ["name", "modified"], order_by="name")
		attached = {"attached_to_doctype": "Shop Theme", "attached_to_name": THEME}
		attachments = frappe.db.count("File", attached)
		self.get.reset_mock()

		screen = install_store_theme("zz-store")

		self.get.assert_not_called()
		self.assertEqual([row["name"] for row in screen["themes"]].count(THEME), 1)
		self.assertEqual(frappe.get_doc("Shop Theme", THEME).as_dict(), theme)
		self.assertEqual(
			frappe.get_all("Shop Theme File", {"theme": THEME}, ["name", "modified"], order_by="name"), files
		)
		self.assertEqual(frappe.db.count("File", attached), attachments)

	def test_a_failed_install_can_be_tried_again(self):
		bundle = self.responses[f"{STORE_URL}/v1/themes/zz-store"]
		self.responses[f"{STORE_URL}/v1/themes/zz-store"] = make_response({}, status_code=503)
		self.assertRaises(frappe.ValidationError, install_store_theme, "zz-store")
		frappe.db.rollback()

		self.assertFalse(get_store_themes()[0]["installing"])
		self.responses[f"{STORE_URL}/v1/themes/zz-store"] = bundle
		install_store_theme("zz-store")

	def test_an_install_that_stops_partway_leaves_nothing_and_can_be_tried_again(self):
		theme_url = f"{STORE_URL}/v1/themes/zz-store"
		bundle = self.responses[theme_url]
		attached = {"attached_to_doctype": "Shop Theme", "attached_to_name": THEME}

		with self.subTest("a download fails"):
			image = self.responses[IMAGE_URL]
			self.responses[IMAGE_URL] = make_response(b"", status_code=503)
			self.assertRaises(frappe.ValidationError, install_store_theme, "zz-store")
			self.assertFalse(frappe.db.exists("Shop Theme", THEME))
			frappe.db.rollback()
			self.responses[IMAGE_URL] = image

		with self.subTest("saving the files fails"):
			broken = {**BUNDLE, "files": [*BUNDLE["files"], {"path": "../outside.html", "content": "x"}]}
			self.responses[theme_url] = make_response(broken)
			saved_paths = []
			with patch(
				"commera.cloud.theme_store.save_file",
				side_effect=lambda *args, **kwargs: (
					saved_paths.append((file := save_file(*args, **kwargs)).get_full_path()) or file
				),
			):
				self.assertRaises(frappe.ValidationError, install_store_theme, "zz-store")
			self.assertTrue(saved_paths)
			frappe.db.rollback()
			self.assertFalse(frappe.db.exists("Shop Theme", THEME))
			self.assertFalse(frappe.db.exists("Shop Theme File", {"theme": THEME}))
			self.assertFalse(frappe.db.exists("File", attached))
			self.assertEqual([path for path in saved_paths if os.path.exists(path)], [])

		self.responses[theme_url] = bundle
		install_store_theme("zz-store")
		self.assertEqual(set(get_records(THEME)), {file["path"] for file in BUNDLE["files"]})

	def test_an_installed_theme_has_only_its_own_files_and_uses_local_images(self):
		install_store_theme("zz-store")

		records = get_records(THEME)
		self.assertEqual(set(records), {file["path"] for file in BUNDLE["files"]})
		footer = read_template_source(
			find_theme_file(get_theme_context(THEME)["dirs"], "sections/footer.html")
		)[0]
		image = records["images/zz-store-hero.webp"].file
		self.assertTrue(image.startswith("/files/"))
		self.assertIn(f'src="{image}"', footer)
		self.assertEqual(frappe.db.get_value("Shop Theme", THEME, "thumbnail"), image)

	def test_an_installed_theme_remembers_its_marketplace_version(self):
		install_store_theme("zz-store")
		self.assertEqual(
			frappe.db.get_value("Shop Theme", THEME, ["marketplace_theme", "version"]), ("zz-store", "1.2.0")
		)

	def test_ready_made_css_uses_the_fonts_on_this_site(self):
		install_store_theme("zz-store")

		records = get_records(THEME)
		css = frappe.get_doc("File", {"file_url": records["tailwind.output.css"].file}).get_content()
		css = css.decode() if isinstance(css, bytes) else css
		self.assertEqual(css, f"@font-face{{src:url({records['fonts/zz-store.woff2'].file})}}")

	def test_a_deleted_theme_leaves_nothing_behind_and_returns_to_the_store(self):
		install_store_theme("zz-store")
		frappe.new_doc("Theme Layout", theme=THEME, page="index", draft_layout="{}").db_insert()

		screen = delete_theme(THEME)

		self.assertNotIn(THEME, [theme["name"] for theme in screen["themes"]])
		self.assertFalse(frappe.db.exists("Shop Theme File", {"theme": THEME}))
		self.assertFalse(frappe.db.exists("Theme Layout", {"theme": THEME}))
		self.assertFalse(
			frappe.db.exists("File", {"attached_to_doctype": "Shop Theme", "attached_to_name": THEME})
		)
		self.assertIsNone(get_store_themes()[0]["installed_theme"])

	def test_only_a_spare_theme_kept_in_desk_can_be_deleted(self):
		install_store_theme("zz-store")
		can_delete = {theme["name"]: theme["can_delete"] for theme in get_editor_data()["themes"]}
		self.assertTrue(can_delete[THEME])
		self.assertFalse(can_delete["Commera Standard"])
		self.assertRaises(frappe.ValidationError, delete_theme, "Shop Base Theme")

		child = frappe.new_doc("Shop Theme", theme_name="ZZ Child", theme_type="Sections", parent_theme=THEME)
		child.flags.has_own_files = True
		child.insert()
		self.assertRaisesRegex(frappe.ValidationError, "ZZ Child", delete_theme, THEME)
		child.delete()

		activate_theme(THEME)
		self.assertRaisesRegex(frappe.ValidationError, "live theme", delete_theme, THEME)

	def test_a_file_from_another_host_stops_the_install(self):
		files = [{"path": "images/other.webp", "url": "https://other.example.test/other.webp"}]
		self.responses[f"{STORE_URL}/v1/themes/zz-store"] = make_response({**BUNDLE, "files": files})

		self.assertRaises(frappe.ValidationError, install_store_theme, "zz-store")
		self.assertFalse(frappe.db.exists("Shop Theme", THEME))

	def test_a_cloud_without_themes_yet_shows_none(self):
		self.responses[f"{STORE_URL}/v1/themes"] = make_response({}, status_code=404)
		self.assertEqual(get_store_themes(), [])

	def test_a_cloud_that_fails_says_so_and_can_be_tried_again(self):
		catalog = self.responses[f"{STORE_URL}/v1/themes"]
		self.responses[f"{STORE_URL}/v1/themes"] = make_response({}, status_code=503)
		self.assertRaises(frappe.ValidationError, get_store_themes)

		self.responses[f"{STORE_URL}/v1/themes"] = catalog
		self.assertEqual([theme["theme_name"] for theme in get_store_themes()], [THEME])

	def test_an_empty_cloud_url_makes_no_request(self):
		with patch.dict(frappe.conf, {CLOUD_URL_CONFIG_KEY: ""}):
			self.assertEqual(get_store_themes(), [])
		self.get.assert_not_called()

	def test_only_a_user_who_can_add_theme_files_can_install(self):
		frappe.set_user("Guest")
		self.assertEqual(get_store_themes(), [])
		self.assertRaises(frappe.PermissionError, install_store_theme, "zz-store")
		self.assertRaises(frappe.PermissionError, delete_theme, "Commera Standard")
		self.get.assert_not_called()

	def test_an_oversized_bundle_is_rejected(self):
		with patch("commera.cloud.theme_store.MAX_BUNDLE_BYTES", 32):
			self.assertRaises(frappe.ValidationError, install_store_theme, "zz-store")
		self.assertFalse(frappe.db.exists("Shop Theme", THEME))

	def test_too_many_bundle_files_or_assets_are_rejected(self):
		with patch("commera.cloud.theme_store.MAX_BUNDLE_FILES", 2):
			self.assertRaises(frappe.ValidationError, install_store_theme, "zz-store")
		self.assertFalse(frappe.db.exists("Shop Theme", THEME))

		with patch("commera.cloud.theme_store.MAX_ASSET_FILES", 2):
			self.assertRaises(frappe.ValidationError, install_store_theme, "zz-store")
		self.assertFalse(frappe.db.exists("Shop Theme", THEME))

	def test_an_oversized_asset_or_total_download_is_rejected(self):
		with patch("commera.cloud.theme_store.MAX_ASSET_BYTES", 4):
			self.assertRaises(frappe.ValidationError, install_store_theme, "zz-store")
		self.assertFalse(frappe.db.exists("Shop Theme", THEME))

		bundle_size = len(self.responses[f"{STORE_URL}/v1/themes/zz-store"].content)
		with patch("commera.cloud.theme_store.MAX_TOTAL_BYTES", bundle_size + 20):
			self.assertRaises(frappe.ValidationError, install_store_theme, "zz-store")
		self.assertFalse(frappe.db.exists("Shop Theme", THEME))

		oversized = make_response(b"small")
		oversized.headers["Content-Length"] = "999999999"
		self.responses[IMAGE_URL] = oversized
		self.assertRaises(frappe.ValidationError, install_store_theme, "zz-store")
		self.assertFalse(frappe.db.exists("Shop Theme", THEME))

	def test_a_download_past_the_install_deadline_is_rejected(self):
		clock = [0.0]

		def advance():
			clock[0] += 15.0
			return clock[0]

		with (
			patch("commera.cloud.theme_store.MAX_INSTALL_SECONDS", 10),
			patch("commera.cloud.theme_store.time.monotonic", side_effect=advance),
		):
			self.assertRaises(frappe.ValidationError, install_store_theme, "zz-store")
		self.assertFalse(frappe.db.exists("Shop Theme", THEME))

	def test_disallowed_asset_or_thumbnail_extensions_are_rejected(self):
		bad_cases = [
			{
				**BUNDLE,
				"files": [{"path": "images/hero.webp", "url": f"{STORE_URL}/assets/page.html"}],
			},
			{
				**BUNDLE,
				"files": [{"path": "images/hero.webp", "url": f"{STORE_URL}/assets/page.html?.webp"}],
			},
			{
				**BUNDLE,
				"files": [{"path": "images/script.js", "url": f"{STORE_URL}/assets/script.js"}],
			},
			{
				**BUNDLE,
				"thumbnail": f"{STORE_URL}/assets/thumb.html",
			},
			{
				**BUNDLE,
				"thumbnail": f"{STORE_URL}/assets/thumb.css",
			},
		]
		for bad_bundle in bad_cases:
			with self.subTest(bad_bundle=bad_bundle):
				self.responses[f"{STORE_URL}/v1/themes/zz-store"] = make_response(bad_bundle)
				for entry in bad_bundle["files"]:
					if entry.get("url"):
						self.responses[entry["url"]] = make_response(b"<html></html>")
				if bad_bundle.get("thumbnail"):
					self.responses[bad_bundle["thumbnail"]] = make_response(b"<html></html>")
				self.assertRaises(frappe.ValidationError, install_store_theme, "zz-store")
				self.assertFalse(frappe.db.exists("Shop Theme", THEME))

	def test_disallowed_asset_content_type_is_rejected(self):
		bad_response = make_response(b"<html></html>")
		bad_response.headers["Content-Type"] = "text/html; charset=utf-8"
		self.responses[IMAGE_URL] = bad_response

		self.assertRaises(frappe.ValidationError, install_store_theme, "zz-store")
		self.assertFalse(frappe.db.exists("Shop Theme", THEME))

	def test_svg_assets_are_sanitized_and_saved_with_declared_filename(self):
		svg_url = f"{STORE_URL}/assets/raw-name.svg?v=1"
		raw_svg = (
			b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" onload="alert(1)">'
			b'<script>alert(1)</script><path d="M0 0h24v24H0z"/></svg>'
		)
		svg_response = make_response(raw_svg)
		svg_response.headers["Content-Type"] = "image/svg+xml"
		self.responses[svg_url] = svg_response
		bundle = {
			**BUNDLE,
			"files": [*BUNDLE["files"], {"path": "images/brand-logo.svg", "url": svg_url}],
		}
		self.responses[f"{STORE_URL}/v1/themes/zz-store"] = make_response(bundle)

		install_store_theme("zz-store")

		file_url = get_records(THEME)["images/brand-logo.svg"].file
		file_doc = frappe.get_doc("File", {"file_url": file_url})
		self.assertEqual(file_doc.file_name, "brand-logo.svg")
		content = file_doc.get_content()
		text = content.decode() if isinstance(content, bytes) else content
		self.assertIn("<svg", text)
		self.assertIn("<path", text)
		self.assertNotIn("<script", text.lower())
		self.assertNotIn("onload", text.lower())
