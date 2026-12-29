# Copyright (c) 2026, company@bwhstudios.com and Contributors
# See license.txt

import base64
import copy
import io

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import set_request
from frappe.utils.jinja import get_jenv
from PIL import Image

import commera.sdk
from commera.api.admin import theme_layout as theme_layout_api
from commera.api.admin.theme import activate_theme
from commera.api.admin.theme_layout import discard, get_editor, make_live, save_thumbnail
from commera.shop_themes.doctype.shop_theme.shop_theme import (
	clear_render_theme_context,
	get_previewed_theme,
	get_render_theme_context,
	resolve_active_theme,
)
from commera.shop_themes.theme_resolver import add_preview_bar, get_theme_environment

STARTER_THEME = "Commera Standard"
CLASSIC_THEME = "Shop Default Theme"


def current_revision(theme, page):
	return get_editor(theme, page)["revision"]


def save_draft(theme, page, layout):
	"""The editor's save, made over the page as it is stored now."""
	return theme_layout_api.save_draft(theme, page, layout, current_revision(theme, page))


def publish(theme, page, layout):
	return theme_layout_api.publish(theme, page, layout, current_revision(theme, page))


def image_data_url(image_format, color="red"):
	buffer = io.BytesIO()
	Image.new("RGB", (8, 5), color).save(buffer, format=image_format)
	return f"data:image/{image_format.lower()};base64,{base64.b64encode(buffer.getvalue()).decode()}"


class TestAdminThemeLayout(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.clear_cache)
		self.addCleanup(frappe.db.rollback)
		self.addCleanup(frappe.set_user, "Administrator")

		frappe.db.delete("Theme Layout", {"theme": STARTER_THEME, "page": "index"})
		self.file_layout = get_editor(STARTER_THEME)["default_layout"]

	def edited_layout(self, heading):
		layout = copy.deepcopy(self.file_layout)
		layout["sections"][0]["settings"]["heading"] = heading
		return layout

	def render_home_layout(self):
		activate_theme(STARTER_THEME)
		theme_environment = get_theme_environment(get_jenv(), get_render_theme_context()["dirs"])
		return theme_environment.from_string("{{ render_layout('index') }}").render(commera=commera.sdk)

	def test_get_editor_says_whether_the_theme_is_live(self):
		activate_theme(STARTER_THEME)
		self.assertTrue(get_editor(STARTER_THEME)["live"])

		activate_theme(CLASSIC_THEME)
		self.assertFalse(get_editor(STARTER_THEME)["live"])

	def test_get_editor_opens_the_theme_file_layout_when_nothing_is_saved(self):
		editor = get_editor(STARTER_THEME, "index")

		self.assertEqual(editor["theme_type"], "Sections")
		self.assertIn("index", editor["pages"])
		self.assertIsNone(editor["published_layout"])
		self.assertFalse(editor["has_unpublished_changes"])
		self.assertEqual(editor["draft_layout"], editor["default_layout"])
		self.assertEqual(editor["settings"]["doctype"], "Commera Standard Settings")

		schemas = {schema["type"]: schema for schema in editor["section_schemas"]}
		self.assertEqual(schemas["hero"]["category"], "Banners")
		self.assertIn("slide", schemas["hero"]["blocks"])
		for section in editor["default_layout"]["sections"]:
			self.assertIn(section["type"], schemas)

	def test_get_editor_says_where_the_images_of_the_theme_are_served(self):
		image = "images/banner-banner-media2.webp"
		layout = copy.deepcopy(self.file_layout)
		hero = next(section for section in layout["sections"] if section["type"] == "hero")
		hero["blocks"] = [{"id": "theme_image", "type": "slide", "settings": {"image": image}}]
		save_draft(STARTER_THEME, "index", layout)

		image_urls = get_editor(STARTER_THEME, "index")["image_urls"]
		self.assertEqual(image_urls[image], f"/assets/commera/themes/commera_standard/{image}")

	def test_save_draft_round_trips_without_touching_the_live_layout(self):
		layout = self.edited_layout("ZZ Draft Heading")

		saved = save_draft(STARTER_THEME, "index", frappe.as_json(layout))

		self.assertEqual(saved["draft_layout"], layout)
		self.assertIsNone(saved["published_layout"])
		self.assertTrue(saved["has_unpublished_changes"])
		self.assertEqual(get_editor(STARTER_THEME)["draft_layout"], layout)
		self.assertNotIn("ZZ Draft Heading", self.render_home_layout())

	def test_save_draft_refuses_a_layout_the_theme_cannot_render(self):
		layout = copy.deepcopy(self.file_layout)
		layout["sections"].append({"id": "zz-ghost", "type": "no_such_section"})

		self.assertRaises(frappe.ValidationError, save_draft, STARTER_THEME, "index", layout)
		self.assertFalse(frappe.db.exists("Theme Layout", {"theme": STARTER_THEME, "page": "index"}))

	def test_publish_changes_what_the_storefront_renders(self):
		layout = self.edited_layout("ZZ Published Heading")

		published = publish(STARTER_THEME, "index", layout)

		self.assertEqual(published["published_layout"], layout)
		self.assertFalse(published["has_unpublished_changes"])
		self.assertIn("ZZ Published Heading", self.render_home_layout())

	def test_discard_restores_the_published_layout(self):
		published_layout = self.edited_layout("ZZ Published Heading")
		publish(STARTER_THEME, "index", published_layout)
		save_draft(STARTER_THEME, "index", self.edited_layout("ZZ Draft Heading"))

		discarded = discard(STARTER_THEME, "index")

		self.assertEqual(discarded["draft_layout"], published_layout)
		self.assertFalse(discarded["has_unpublished_changes"])

	def test_discard_restores_the_theme_file_layout_when_never_published(self):
		save_draft(STARTER_THEME, "index", self.edited_layout("ZZ Draft Heading"))

		discarded = discard(STARTER_THEME, "index")

		self.assertEqual(discarded["draft_layout"], self.file_layout)
		self.assertFalse(discarded["has_unpublished_changes"])

	def test_a_classic_theme_has_no_layouts_to_edit(self):
		self.assertRaises(frappe.ValidationError, get_editor, CLASSIC_THEME)
		self.assertRaises(frappe.ValidationError, save_draft, CLASSIC_THEME, "index", self.file_layout)

	def test_a_page_the_theme_ships_no_layout_for_is_refused(self):
		self.assertRaises(frappe.ValidationError, get_editor, STARTER_THEME, "zz-no-such-page")

	def test_only_store_managers_reach_the_editor(self):
		frappe.set_user("Guest")

		self.assertRaises(frappe.PermissionError, get_editor, STARTER_THEME)
		self.assertRaises(frappe.PermissionError, save_draft, STARTER_THEME, "index", self.file_layout)
		self.assertRaises(frappe.PermissionError, publish, STARTER_THEME, "index", self.file_layout)
		self.assertRaises(frappe.PermissionError, discard, STARTER_THEME, "index")
		self.assertRaises(frappe.PermissionError, save_thumbnail, STARTER_THEME, image_data_url("WEBP"))

	def test_a_save_over_a_page_changed_elsewhere_is_refused(self):
		stale = get_editor(STARTER_THEME)["revision"]
		save_draft(STARTER_THEME, "index", self.edited_layout("ZZ Saved Elsewhere"))

		for endpoint in (theme_layout_api.save_draft, theme_layout_api.publish):
			with self.subTest(endpoint.__name__), self.assertRaises(frappe.TimestampMismatchError):
				endpoint(STARTER_THEME, "index", self.edited_layout("ZZ Stale Heading"), stale)

		self.assertEqual(get_editor(STARTER_THEME)["draft_layout"], self.edited_layout("ZZ Saved Elsewhere"))
		fresh = get_editor(STARTER_THEME)["revision"]
		theme_layout_api.save_draft(STARTER_THEME, "index", self.edited_layout("ZZ Fresh Heading"), fresh)

	def preview_on_storefront(self, theme):
		self.addCleanup(setattr, frappe.local, "request", getattr(frappe.local, "request", None))
		set_request(method="GET", path="/", headers={"Cookie": f"preview_theme={theme.replace(' ', '%20')}"})
		self.addCleanup(clear_render_theme_context)
		clear_render_theme_context()

	def test_make_live_publishes_the_drafts_of_every_page_and_switches_the_theme(self):
		activate_theme(CLASSIC_THEME)
		save_draft(STARTER_THEME, "index", self.edited_layout("Home draft"))
		footer = copy.deepcopy(get_editor(STARTER_THEME, "footer_group")["draft_layout"])
		footer["sections"][0]["hidden"] = not footer["sections"][0].get("hidden")
		save_draft(STARTER_THEME, "footer_group", footer)

		make_live(STARTER_THEME)

		self.assertEqual(resolve_active_theme(), STARTER_THEME)
		for page in ("index", "footer_group"):
			self.assertFalse(get_editor(STARTER_THEME, page)["has_unpublished_changes"])
		self.assertIn("Home draft", frappe.as_json(get_editor(STARTER_THEME, "index")["published_layout"]))

	def test_make_live_leaves_a_page_without_changes_inherited(self):
		make_live(STARTER_THEME)

		self.assertIsNone(get_editor(STARTER_THEME, "index")["published_layout"])

	def test_a_theme_without_layouts_can_be_made_live(self):
		activate_theme(STARTER_THEME)
		make_live(CLASSIC_THEME)

		self.assertEqual(resolve_active_theme(), CLASSIC_THEME)

	def test_a_commera_admin_makes_a_theme_with_drafts_live(self):
		activate_theme(CLASSIC_THEME)
		save_draft(STARTER_THEME, "index", self.edited_layout("Admin draft"))
		user = frappe.get_doc(
			doctype="User", email="theme-admin@example.com", first_name="Theme Admin", send_welcome_email=0
		).insert()
		user.add_roles("Commera Admin")
		frappe.set_user(user.name)

		make_live(STARTER_THEME)

		self.assertEqual(resolve_active_theme(), STARTER_THEME)
		self.assertFalse(get_editor(STARTER_THEME)["has_unpublished_changes"])

	def test_make_live_is_refused_to_shoppers(self):
		activate_theme(CLASSIC_THEME)
		frappe.set_user("Guest")
		with self.assertRaises(frappe.PermissionError):
			make_live(STARTER_THEME)

		self.assertEqual(resolve_active_theme(), CLASSIC_THEME)

	def test_a_manager_previews_the_saved_draft_of_a_theme_that_is_not_live(self):
		activate_theme(CLASSIC_THEME)
		save_draft(STARTER_THEME, "index", self.edited_layout("Draft heading"))
		self.preview_on_storefront(STARTER_THEME)

		theme_environment = get_theme_environment(get_jenv(), get_render_theme_context()["dirs"])
		html = theme_environment.from_string("{{ render_layout('index') }}").render(commera=commera.sdk)

		self.assertIn("Draft heading", html)
		self.assertIn("data-theme-preview-bar", add_preview_bar("<html><body></body></html>"))

	def test_a_shopper_with_the_preview_cookie_gets_the_live_theme(self):
		activate_theme(CLASSIC_THEME)
		self.preview_on_storefront(STARTER_THEME)
		frappe.set_user("Guest")

		self.assertIsNone(get_previewed_theme())
		self.assertEqual(get_render_theme_context()["theme_name"], CLASSIC_THEME)
		self.assertNotIn("data-theme-preview-bar", add_preview_bar("<html><body></body></html>"))

	def test_a_preview_ends_when_its_theme_goes_live(self):
		activate_theme(STARTER_THEME)
		self.preview_on_storefront(STARTER_THEME)

		self.assertIsNone(get_previewed_theme())


class TestThemeThumbnail(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.db.rollback)
		self.addCleanup(self.delete_thumbnail_files)
		self.addCleanup(frappe.set_user, "Administrator")
		self.delete_thumbnail_files()

	def delete_thumbnail_files(self):
		frappe.db.set_value(
			"Shop Theme", STARTER_THEME, {"thumbnail": None, "thumbnail_dark": None}, update_modified=False
		)
		for fieldname in ("thumbnail", "thumbnail_dark"):
			for file_name in self.thumbnail_files(fieldname):
				frappe.delete_doc("File", file_name, ignore_permissions=True)

	def thumbnail_files(self, fieldname="thumbnail"):
		return frappe.get_all(
			"File",
			filters={
				"attached_to_doctype": "Shop Theme",
				"attached_to_name": STARTER_THEME,
				"attached_to_field": fieldname,
			},
			pluck="name",
		)

	def test_save_thumbnail_attaches_a_public_image_without_touching_modified(self):
		modified = frappe.db.get_value("Shop Theme", STARTER_THEME, "modified")

		file_url = save_thumbnail(STARTER_THEME, image_data_url("WEBP"))

		self.assertEqual(frappe.db.get_value("Shop Theme", STARTER_THEME, "thumbnail"), file_url)
		self.assertEqual(frappe.db.get_value("Shop Theme", STARTER_THEME, "modified"), modified)
		thumbnail = frappe.get_doc("File", {"file_url": file_url})
		self.assertFalse(thumbnail.is_private)
		self.assertTrue(file_url.endswith(".webp"))
		self.assertTrue(thumbnail.exists_on_disk())

	def test_save_thumbnail_replaces_the_previous_file(self):
		first_url = save_thumbnail(STARTER_THEME, image_data_url("WEBP", "red"))
		first_file = frappe.get_doc("File", {"file_url": first_url})

		second_url = save_thumbnail(STARTER_THEME, image_data_url("PNG", "blue"))

		self.assertEqual(self.thumbnail_files(), [frappe.db.get_value("File", {"file_url": second_url})])
		self.assertFalse(frappe.db.exists("File", first_file.name))
		self.assertNotEqual(second_url, first_url)
		self.assertEqual(frappe.db.get_value("Shop Theme", STARTER_THEME, "thumbnail"), second_url)

	def test_save_thumbnail_keeps_the_light_and_the_dark_image_apart(self):
		light_url = save_thumbnail(STARTER_THEME, image_data_url("WEBP", "white"))
		first_dark_url = save_thumbnail(STARTER_THEME, image_data_url("WEBP", "black"), scheme="dark")
		dark_url = save_thumbnail(STARTER_THEME, image_data_url("PNG", "black"), scheme="dark")

		thumbnails = frappe.db.get_value("Shop Theme", STARTER_THEME, ["thumbnail", "thumbnail_dark"])
		self.assertEqual(thumbnails, (light_url, dark_url))
		self.assertEqual(self.thumbnail_files(), [frappe.db.get_value("File", {"file_url": light_url})])
		self.assertEqual(
			self.thumbnail_files("thumbnail_dark"), [frappe.db.get_value("File", {"file_url": dark_url})]
		)
		self.assertFalse(frappe.db.exists("File", {"file_url": first_dark_url}))

	def test_save_thumbnail_refuses_an_unknown_scheme(self):
		self.assertRaises(
			frappe.ValidationError, save_thumbnail, STARTER_THEME, image_data_url("WEBP"), scheme="sepia"
		)
		self.assertEqual(frappe.db.get_value("Shop Theme", STARTER_THEME, "thumbnail"), None)
		self.assertEqual(self.thumbnail_files(), [])

	def test_save_thumbnail_refuses_anything_but_an_image(self):
		not_an_image = f"data:image/webp;base64,{base64.b64encode(b'<svg onload=alert(1)>').decode()}"

		self.assertRaises(frappe.ValidationError, save_thumbnail, STARTER_THEME, not_an_image)
		self.assertEqual(self.thumbnail_files(), [])

	def test_save_thumbnail_needs_an_editable_theme(self):
		image = image_data_url("WEBP")

		self.assertRaises(frappe.ValidationError, save_thumbnail, CLASSIC_THEME, image)
		self.assertRaises(frappe.DoesNotExistError, save_thumbnail, "zz-no-such-theme", image)
