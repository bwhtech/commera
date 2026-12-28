import json
from unittest.mock import patch

import frappe
import requests
from frappe.tests import IntegrationTestCase

from commera.api.admin.theme import get_store_themes, install_store_theme
from commera.cloud.theme_store import fetch_catalog
from commera.marketplace import MARKETPLACE_URL_CONFIG_KEY
from commera.shop_themes.doctype.shop_theme.shop_theme import get_theme_context, resolve_active_theme
from commera.shop_themes.theme_records import get_records
from commera.shop_themes.theme_resolver import find_theme_file, read_template_source

STORE_URL = "https://marketplace.example.test"
THEME = "ZZ Store Theme"
IMAGE_URL = f"{STORE_URL}/assets/zz-store-hero.webp"
CARD = {"name": "zz-store", "theme_name": THEME, "description": "ZZ look", "thumbnail": IMAGE_URL}
BUNDLE = {
	**CARD,
	"parent_theme": "Commera Standard",
	"files": [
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
		self.enterContext(patch.dict(frappe.conf, {MARKETPLACE_URL_CONFIG_KEY: STORE_URL}))
		self.responses = {
			f"{STORE_URL}/v1/themes": make_response({"themes": [CARD]}),
			f"{STORE_URL}/v1/themes/zz-store": make_response(BUNDLE),
			IMAGE_URL: make_response(b"zz store image"),
		}
		self.get = self.enterContext(
			patch("commera.cloud.theme_store.requests.get", side_effect=lambda url, **_: self.responses[url])
		)

	def test_an_installed_theme_joins_the_library_and_leaves_the_store(self):
		live_theme = resolve_active_theme()
		self.assertEqual([theme["theme_name"] for theme in get_store_themes()], [THEME])

		screen = install_store_theme("zz-store")

		installed = next(theme for theme in screen["themes"] if theme["name"] == THEME)
		self.assertEqual(installed["source"], "Commera")
		self.assertEqual(installed["description"], "ZZ look")
		self.assertEqual(resolve_active_theme(), live_theme)
		self.assertEqual(get_store_themes(), [])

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

	def test_an_empty_marketplace_url_makes_no_request(self):
		with patch.dict(frappe.conf, {MARKETPLACE_URL_CONFIG_KEY: ""}):
			self.assertEqual(get_store_themes(), [])
		self.get.assert_not_called()

	def test_only_a_user_who_can_add_theme_files_can_install(self):
		frappe.set_user("Guest")
		self.assertEqual(get_store_themes(), [])
		self.assertRaises(frappe.PermissionError, install_store_theme, "zz-store")
		self.get.assert_not_called()
