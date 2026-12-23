# Copyright (c) 2026, company@bwhstudios.com and Contributors

import json
import shutil
import unittest
from pathlib import Path
from unittest.mock import patch

import frappe
from frappe.core.doctype.user_permission.test_user_permission import create_user
from frappe.permissions import add_user_permission
from frappe.share import add_docshare
from frappe.studio.files import write_db_file
from frappe.tests import IntegrationTestCase
from frappe.utils import add_to_date

from commera.plugins.custom import (
	PluginState,
	can_build_custom_plugins,
	get_custom_plugins,
	has_studio_islands,
)
from commera.roles import COMMERA_ADMIN, COMMERA_USER, add_commera_roles
from commera.www import commera as dashboard

COMMERA_ADMIN_USER = "custom-plugins-admin@example.com"
SHOP_USER = "custom-plugins-user@example.com"
STUDIO_ADMIN = "custom-plugins-studio-admin@example.com"
STUDIO_OUTSIDER = "custom-plugins-studio-only@example.com"
SYSTEM_MANAGER = "custom-plugins-system-manager@example.com"


class CustomPluginTestCase(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		if not has_studio_islands():
			raise unittest.SkipTest("Frappe has no Studio islands")

	def setUp(self):
		# A site with plugins of its own would add them to every boot.
		frappe.db.delete("Commera Custom Plugin")
		add_commera_roles()
		create_user(COMMERA_ADMIN_USER, COMMERA_ADMIN)
		create_user(SHOP_USER, COMMERA_USER)
		create_user(STUDIO_ADMIN, COMMERA_ADMIN, "Studio User")
		create_user(STUDIO_OUTSIDER, "Studio User")
		create_user(SYSTEM_MANAGER, "System Manager")

	def make_studio_app(self, name="returns-desk", pages=("Returns",), **fields):
		"""Pages are titles, or (title, route) pairs. The first is the app's home page, as in Studio."""
		app = frappe.get_doc(
			{"doctype": "Studio App", "app_name": name, "app_title": name, "publish_as_island": 1, **fields}
		).insert()
		for page in pages:
			title, route = page if isinstance(page, tuple) else (page, frappe.scrub(page))
			self.make_page(app.name, title, route)
		return app

	def make_page(self, studio_app: str, title: str, route: str, published: int = 1):
		page = frappe.get_doc(
			{
				"doctype": "Studio Page",
				"page_title": title,
				"route": route,
				"studio_app": studio_app,
				"published": published,
			}
		).insert()
		# A page published just now may still be building.
		page.db_set("modified", add_to_date(None, hours=-1), update_modified=False)
		return page

	def write_build(self, app, entry: str = "island"):
		"""What a finished Studio build leaves on disk."""
		folder = Path(app.get_build_path())
		self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
		(folder / ".vite").mkdir(parents=True, exist_ok=True)
		manifest = {f"{entry}-{app.name}.js": {"file": f"{entry}.js"}}
		(folder / ".vite" / "manifest.json").write_text(json.dumps(manifest))

	def make_plugin(self, studio_app: str = "returns-desk", title: str = "Returns desk", **fields):
		return frappe.get_doc(
			{"doctype": "Commera Custom Plugin", "title": title, "studio_app": studio_app, **fields}
		).insert()


class TestCustomPluginRecord(CustomPluginTestCase):
	def test_the_name_is_a_slug_of_the_title_that_a_new_title_keeps(self):
		self.make_studio_app()
		plugin = self.make_plugin(title="Returns & Exchanges / 2026")
		self.assertEqual(plugin.name, "returns-exchanges-2026")

		plugin.title = "Refund desk"
		plugin.save()

		self.assertEqual(plugin.name, "returns-exchanges-2026")

	def test_two_plugins_with_one_title_get_different_names(self):
		for studio_app in ("returns-desk", "returns-desk-two"):
			self.make_studio_app(studio_app)
		names = [self.make_plugin(app).name for app in ("returns-desk", "returns-desk-two")]
		self.assertEqual(names, ["returns-desk", "returns-desk-1"])

	def test_a_title_in_another_script_keeps_its_letters(self):
		self.make_studio_app()
		self.assertEqual(self.make_plugin(title="متابعة المرتجعات").name, "متابعة-المرتجعات")

	def test_a_title_without_letters_still_gets_a_name(self):
		self.make_studio_app()
		self.assertEqual(self.make_plugin(title="!!!").name, "plugin")

	def test_a_studio_app_belongs_to_at_most_one_plugin(self):
		self.make_studio_app()
		self.make_plugin()
		with self.assertRaises(frappe.UniqueValidationError):
			self.make_plugin(title="Second")

	def test_an_icon_outside_the_plugin_icon_set_is_refused(self):
		self.make_studio_app()
		self.assertEqual(self.make_plugin(icon="repeat").icon, "repeat")
		self.make_studio_app("returns-desk-two")
		with self.assertRaisesRegex(frappe.ValidationError, "skull"):
			self.make_plugin("returns-desk-two", icon="skull")

	def test_hidden_pages_must_be_a_list_of_page_names(self):
		self.make_studio_app()
		plugin = self.make_plugin(hidden_pages=["page-1"])
		self.assertEqual(frappe.parse_json(plugin.reload().hidden_pages), ["page-1"])
		for value in ('{"returns": 1}', "[1]", "page-1"):
			plugin.reload().hidden_pages = value
			with self.assertRaisesRegex(frappe.ValidationError, "must be a list"):
				plugin.save()

	def test_a_frappe_without_studio_islands_says_so(self):
		self.make_studio_app()
		with patch("commera.plugins.custom.has_studio_islands", return_value=False):
			with self.assertRaisesRegex(frappe.PermissionError, "newer version of Frappe"):
				self.make_plugin()


class TestCustomPluginLinking(CustomPluginTestCase):
	def link(self, **app_fields):
		app = self.make_studio_app(**app_fields)
		with patch("frappe.enqueue_doc") as enqueue_doc:
			self.make_plugin(app.name)
		return app.reload(), enqueue_doc

	def test_linking_turns_the_island_on_and_rebuilds_the_published_pages_after_commit(self):
		app, enqueue_doc = self.link(publish_as_island=0)

		self.assertTrue(app.publish_as_island)
		enqueue_doc.assert_called_once()
		self.assertEqual(enqueue_doc.call_args.args[:3], ("Studio App", app.name, "build_app_bundle"))
		self.assertTrue(enqueue_doc.call_args.kwargs["enqueue_after_commit"])

	def test_linking_an_app_without_published_pages_builds_nothing(self):
		app, enqueue_doc = self.link(publish_as_island=0, pages=())
		self.assertTrue(app.publish_as_island)
		enqueue_doc.assert_not_called()

	def test_linking_an_island_builds_it_only_when_it_has_no_build(self):
		app, enqueue_doc = self.link()
		enqueue_doc.assert_called_once()

		frappe.db.delete("Commera Custom Plugin")
		self.write_build(app)
		with patch("frappe.enqueue_doc") as enqueue_doc:
			self.make_plugin(app.name)
		enqueue_doc.assert_not_called()

	def test_an_exported_app_is_linked_only_when_it_is_already_an_island(self):
		app = self.make_studio_app(publish_as_island=0)
		frappe.db.set_value("Studio App", app.name, {"is_standard": 1, "frappe_app": "commera"})
		with self.assertRaisesRegex(frappe.ValidationError, "Publish as Island"):
			self.make_plugin()

		frappe.db.set_value("Studio App", app.name, "publish_as_island", 1)
		self.assertTrue(self.make_plugin().name)

	def test_the_linked_app_cannot_change(self):
		self.make_studio_app()
		self.make_studio_app("returns-desk-two")
		plugin = self.make_plugin()
		plugin.studio_app = "returns-desk-two"
		self.assertRaises(frappe.CannotChangeConstantError, plugin.save)

	def test_deleting_a_plugin_keeps_its_app_which_can_be_linked_again(self):
		app = self.make_studio_app()
		self.make_plugin().delete()
		self.assertTrue(frappe.db.exists("Studio App", app.name))
		self.assertTrue(self.make_plugin().name)


class TestCustomPluginPermissions(CustomPluginTestCase):
	def test_only_a_dashboard_user_who_builds_studio_apps_may_create_a_plugin(self):
		self.make_studio_app()
		for user, is_allowed in (
			(SYSTEM_MANAGER, True),
			(STUDIO_ADMIN, True),
			(STUDIO_OUTSIDER, False),
			(COMMERA_ADMIN_USER, False),
			(SHOP_USER, False),
		):
			with self.subTest(user=user), self.set_user(user):
				if not is_allowed:
					self.assertRaises(frappe.PermissionError, self.make_plugin)
					continue
				plugin = self.make_plugin()
				plugin.enabled = 0
				plugin.save()
				plugin.delete()

	def test_a_studio_user_without_the_dashboard_cannot_read_or_change_a_plugin(self):
		self.make_studio_app()
		plugin = self.make_plugin()
		for permission_type in ("read", "write", "delete"):
			self.assertTrue(plugin.has_permission(permission_type, user=STUDIO_ADMIN))
			self.assertFalse(plugin.has_permission(permission_type, user=STUDIO_OUTSIDER))
		for user, names in ((STUDIO_ADMIN, [plugin.name]), (STUDIO_OUTSIDER, [])):
			with self.set_user(user):
				self.assertEqual(frappe.get_list("Commera Custom Plugin", pluck="name"), names)

	def test_a_studio_user_without_the_dashboard_cannot_change_the_code_of_a_plugin(self):
		app = self.make_studio_app()
		page = frappe.get_doc("Studio Page", frappe.db.get_value("Studio App", app.name, "app_home"))
		write_db_file(app.name, "labels.js", "export const label = 'Returns'")

		def change_code():
			page.reload().update({"script": "export default () => ({})"}).save()
			write_db_file(app.name, "labels.js", "export const label = 'Changed'")
			write_db_file(app.name, "extra.js", "export const extra = 1")

		with self.set_user(STUDIO_OUTSIDER):
			change_code()
		self.make_plugin()
		with self.set_user(STUDIO_ADMIN):
			page.reload().save()
		with self.set_user(STUDIO_OUTSIDER):
			for change in (
				lambda: page.reload().save(),
				lambda: page.reload().publish(),
				lambda: page.reload().delete(),
				lambda: app.reload().save(),
				lambda: write_db_file(app.name, "labels.js", "export const label = 'Stolen'"),
				lambda: write_db_file(app.name, "new.js", "export const extra = 2"),
				lambda: self.make_page(app.name, "Another", "another"),
			):
				self.assertRaises(frappe.PermissionError, change)
			self.assertTrue(page.reload().has_permission("read"))
			self.make_studio_app("someone-elses-app")

	def test_a_part_of_a_plugin_cannot_be_moved_to_another_app(self):
		app = self.make_studio_app()
		self.make_plugin()
		page = frappe.get_doc("Studio Page", frappe.db.get_value("Studio App", app.name, "app_home"))
		with self.set_user(STUDIO_OUTSIDER):
			self.make_studio_app("someone-elses-app")
			page.studio_app = "someone-elses-app"
			self.assertRaises(frappe.PermissionError, page.save)

	def test_a_component_of_every_app_is_part_of_every_plugin(self):
		def make_component(name):
			block = json.dumps({"componentId": "root", "componentName": "div"})
			return frappe.get_doc(
				{"doctype": "Studio Component", "component_name": name, "block": block}
			).insert()

		self.make_studio_app()
		with self.set_user(STUDIO_OUTSIDER):
			component = make_component("Status label")
			component.save()
		self.make_plugin()
		with self.set_user(STUDIO_OUTSIDER):
			self.assertRaises(frappe.PermissionError, component.reload().save)
			self.assertRaises(frappe.PermissionError, component.delete)
			self.assertRaises(frappe.PermissionError, make_component, "Another label")
		with self.set_user(STUDIO_ADMIN):
			component.reload().save()

	def test_a_share_from_before_the_link_does_not_open_the_code_of_a_plugin(self):
		app = self.make_studio_app()
		page = frappe.get_doc("Studio Page", frappe.db.get_value("Studio App", app.name, "app_home"))
		add_docshare(page.doctype, page.name, STUDIO_OUTSIDER, write=1)
		self.make_plugin()
		with self.set_user(STUDIO_OUTSIDER):
			with self.assertRaisesRegex(frappe.PermissionError, "part of a Commera plugin"):
				page.reload().save()

	def test_linking_takes_write_access_to_that_studio_app(self):
		self.make_studio_app()
		self.make_studio_app("returns-desk-two")
		add_user_permission("Studio App", "returns-desk-two", STUDIO_ADMIN)
		with self.set_user(STUDIO_ADMIN):
			self.assertRaises(frappe.PermissionError, self.make_plugin)
			self.assertTrue(self.make_plugin("returns-desk-two").name)


class TestCustomPluginsInTheBoot(CustomPluginTestCase):
	def get_plugins(self, user: str = "Administrator") -> dict:
		with self.set_user(user), patch.object(frappe.db, "commit"):
			return dashboard.get_boot().plugins

	def get_labels(self, user: str = "Administrator") -> list[str]:
		return [entry["label"] for entry in self.get_entries(user)]

	def get_entries(self, user: str = "Administrator") -> list[dict]:
		return [entry for entry in self.get_plugins(user)["entries"] if entry["app"] == "custom/returns-desk"]

	def make_live_plugin(self, pages=("Returns", "Inspection", "Exchanges"), **fields):
		app = self.make_studio_app(pages=pages)
		self.write_build(app)
		return self.make_plugin(app.name, **fields)

	def test_a_live_plugin_puts_its_pages_in_the_boot_home_first_then_by_title(self):
		self.make_live_plugin(icon="repeat")

		self.assertEqual(self.get_labels(), ["Returns", "Exchanges", "Inspection"])
		first = min(self.get_entries(), key=lambda entry: entry["order"])
		self.assertEqual(
			{field: first[field] for field in ("place", "name", "label", "icon")},
			{"place": "pages", "name": "returns", "label": "Returns", "icon": "repeat"},
		)
		self.assertEqual(self.get_plugins()["apps"]["custom/returns-desk"]["title"], "Returns desk")

	def test_a_page_with_route_parameters_is_not_listed(self):
		self.make_live_plugin(pages=("Returns", "Exchanges", ("Return", "returns/:name")))
		self.assertEqual(self.get_labels(), ["Returns", "Exchanges"])

	def test_an_unpublished_page_is_not_listed(self):
		self.make_live_plugin()
		self.make_page("returns-desk", "Notes", "notes", published=0)
		self.assertNotIn("Notes", self.get_labels())

	def test_a_hidden_page_is_not_listed_and_a_deleted_one_does_no_harm(self):
		plugin = self.make_live_plugin()
		exchanges = frappe.db.get_value(
			"Studio Page", {"studio_app": plugin.studio_app, "page_title": "Exchanges"}
		)
		plugin.hidden_pages = [exchanges, "page-deleted"]
		plugin.save()
		self.assertEqual(self.get_labels(), ["Returns", "Inspection"])

	def test_a_plugin_with_one_listed_page_goes_by_its_own_title(self):
		self.make_live_plugin(pages=("Home", ("Return", "returns/:name")))
		(entry,) = self.get_entries()
		self.assertEqual((entry["label"], entry["keywords"]), ("Returns desk", ["home"]))

	def test_only_admins_see_a_plugin_until_it_is_shared(self):
		plugin = self.make_live_plugin()
		for user, is_visible in ((COMMERA_ADMIN_USER, True), (SYSTEM_MANAGER, True), (SHOP_USER, False)):
			with self.subTest(user=user):
				self.assertEqual("custom/returns-desk" in self.get_plugins(user)["apps"], is_visible)
				self.assertEqual(bool(self.get_labels(user)), is_visible)

		plugin.share_with_users = 1
		plugin.save()

		self.assertEqual(self.get_labels(SHOP_USER), ["Returns", "Exchanges", "Inspection"])

	def test_a_plugin_that_is_off_or_a_draft_is_not_in_the_boot(self):
		plugin = self.make_live_plugin()
		plugin.enabled = 0
		plugin.save()
		self.make_studio_app("fit-guide", pages=())
		self.make_page("fit-guide", "Fit", "fit", published=0)
		self.make_plugin("fit-guide", title="Fit guide")

		self.assertEqual([app for app in self.get_plugins()["apps"] if app.startswith("custom/")], [])

	def test_a_published_plugin_without_an_island_build_is_broken_and_lists_no_page(self):
		app = self.make_studio_app()
		self.make_plugin(share_with_users=1)
		# A page build from before the app was an island is not an island build.
		self.write_build(app, entry="renderer")

		self.assertEqual(self.get_entries(), [])
		for user, studio_url in (
			(STUDIO_ADMIN, "/studio/app/returns-desk"),
			(COMMERA_ADMIN_USER, None),
			(SHOP_USER, None),
		):
			with self.subTest(user=user):
				plugin = self.get_plugins(user)["apps"]["custom/returns-desk"]
				self.assertEqual((plugin["state"], plugin["studio_url"]), ("build_failed", studio_url))

	def test_a_plugin_that_is_building_opens_by_address_and_lists_no_page(self):
		app = self.make_studio_app()
		self.make_plugin()
		frappe.get_doc("Studio Page", frappe.db.get_value("Studio App", app.name, "app_home")).publish()
		self.assertEqual(self.get_plugins()["apps"]["custom/returns-desk"]["state"], "building")
		self.assertEqual(self.get_entries(), [])

	def test_the_boot_says_when_a_page_has_the_own_address_of_the_plugin_even_a_hidden_one(self):
		plugin = self.make_live_plugin(pages=("Returns",))
		self.assertFalse(self.get_plugins()["apps"]["custom/returns-desk"]["has_root_page"])

		plugin.hidden_pages = [self.make_page("returns-desk", "Overview", "/").name]
		plugin.save()

		self.assertTrue(self.get_plugins()["apps"]["custom/returns-desk"]["has_root_page"])
		self.assertEqual([entry["name"] for entry in self.get_entries()], ["returns"])

	def test_a_site_whose_studio_has_no_islands_boots_without_custom_plugins(self):
		self.make_live_plugin()
		with patch("commera.plugins.custom.has_studio_islands", return_value=False):
			self.assertEqual([app for app in self.get_plugins()["apps"] if app.startswith("custom/")], [])
			self.assertFalse(can_build_custom_plugins(SYSTEM_MANAGER))


class TestCustomPluginState(CustomPluginTestCase):
	def get_state(self) -> str:
		(plugin,) = [plugin for plugin in get_custom_plugins() if plugin.name == "returns-desk"]
		return plugin.state

	def test_a_plugin_goes_from_draft_to_live_and_off(self):
		app = self.make_studio_app(pages=())
		plugin = self.make_plugin()
		self.assertEqual(self.get_state(), PluginState.DRAFT)

		page = self.make_page(app.name, "Returns", "returns")
		self.assertEqual(self.get_state(), PluginState.BUILD_FAILED)

		self.write_build(app)
		self.assertEqual(self.get_state(), PluginState.LIVE)

		frappe.db.set_value("Studio App", app.name, "publish_as_island", 0)
		self.assertEqual(self.get_state(), PluginState.BUILD_FAILED)

		page.unpublish()
		self.assertEqual(self.get_state(), PluginState.DRAFT)

		plugin.enabled = 0
		plugin.save()
		self.assertEqual(self.get_state(), PluginState.OFF)

	def test_a_plugin_is_building_right_after_its_pages_are_published(self):
		app = self.make_studio_app()
		self.make_plugin()
		self.assertEqual(self.get_state(), PluginState.BUILD_FAILED)

		frappe.get_doc("Studio Page", frappe.db.get_value("Studio App", app.name, "app_home")).publish()

		self.assertEqual(self.get_state(), PluginState.BUILDING)

	def test_a_builder_can_open_the_dashboard_and_write_studio_apps(self):
		for user, is_builder in (
			(SYSTEM_MANAGER, True),
			(STUDIO_ADMIN, True),
			(STUDIO_OUTSIDER, False),
			(COMMERA_ADMIN_USER, False),
			(SHOP_USER, False),
		):
			with self.subTest(user=user):
				self.assertEqual(can_build_custom_plugins(user), is_builder)
