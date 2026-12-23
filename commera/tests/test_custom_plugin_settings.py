# Copyright (c) 2026, company@bwhstudios.com and Contributors

from unittest.mock import patch

import frappe
from frappe.core.doctype.user_permission.test_user_permission import create_user

from commera.api.admin.custom_plugins import (
	create_custom_plugin,
	delete_custom_plugin,
	get_custom_plugins,
	get_linkable_apps,
	link_studio_app,
	update_custom_plugin,
)
from commera.roles import COMMERA_USER
from commera.tests.test_custom_plugins import (
	COMMERA_ADMIN_USER,
	SHOP_USER,
	STUDIO_ADMIN,
	STUDIO_OUTSIDER,
	SYSTEM_MANAGER,
	CustomPluginTestCase,
)
from commera.www import commera as dashboard

SHOP_BUILDER = "custom-plugins-shop-builder@example.com"


class CustomPluginSettingsTestCase(CustomPluginTestCase):
	def setUp(self):
		super().setUp()
		create_user(SHOP_BUILDER, COMMERA_USER, "Studio User")

	def get_plugin(self, name: str) -> dict:
		(plugin,) = [plugin for plugin in get_custom_plugins()["plugins"] if plugin["name"] == name]
		return plugin


class TestCreateCustomPlugin(CustomPluginSettingsTestCase):
	def test_creating_makes_a_studio_app_with_a_draft_home_page_and_links_it(self):
		plugin = create_custom_plugin("Returns desk", "repeat")

		self.assertEqual(plugin, {"name": "returns-desk", "studio_url": "/studio/app/returns-desk"})
		app = frappe.get_doc("Studio App", "returns-desk")
		(page,) = frappe.get_all(
			"Studio Page",
			{"studio_app": app.name},
			["name", "page_title", "route", "published", "draft_blocks"],
		)
		self.assertEqual((app.app_title, app.publish_as_island, app.app_home), ("Returns desk", 1, page.name))
		self.assertEqual((page.page_title, page.route, page.published), ("Returns desk", "/home", 0))
		(root,) = frappe.parse_json(page.draft_blocks)
		self.assertEqual((root["componentId"], root["originalElement"]), ("root", "body"))
		# Studio builds nothing for a page without a component.
		self.assertEqual([block["componentName"] for block in root["children"]], ["TextBlock"])
		self.assertFalse(app.show_on_desktop)

		listed = self.get_plugin("returns-desk")
		self.assertEqual(
			(listed["title"], listed["icon"], listed["state"]), ("Returns desk", "repeat", "draft")
		)

	def test_a_second_plugin_with_the_same_name_gets_its_own_app(self):
		create_custom_plugin("Returns desk", "repeat")
		self.assertEqual(create_custom_plugin("Returns desk", "repeat")["name"], "returns-desk-1")
		self.assertTrue(frappe.db.exists("Studio App", "returns-desk-1"))

	def test_a_name_with_punctuation_or_in_another_script_works(self):
		create_custom_plugin("Returns / Exchanges, 2026", "repeat")
		self.assertTrue(frappe.db.exists("Studio App", "returns-exchanges-2026"))
		create_custom_plugin("متابعة المرتجعات", "repeat")
		self.assertTrue(frappe.db.exists("Studio App", "متابعة-المرتجعات"))

	def test_the_longest_name_works(self):
		for title in ("Returns " * 17, "वापसी " * 20):
			with self.subTest(title=title):
				name = create_custom_plugin(title, "repeat")["name"]
				self.assertTrue(frappe.db.exists("Commera Custom Plugin", name))
				self.assertLessEqual(len(name.encode()), 120)

	def test_the_app_address_never_shadows_a_page_of_the_site(self):
		create_custom_plugin("Products", "package")
		self.assertEqual(frappe.db.get_value("Studio App", "products", "route"), "plugin-products")

		frappe.get_doc(
			{"doctype": "Web Page", "title": "Sizes", "route": "plugin-sizes", "published": 1}
		).insert()
		create_custom_plugin("Sizes", "tags")
		self.assertEqual(frappe.db.get_value("Studio App", "sizes", "route"), "plugin-sizes-1")

	def test_a_site_where_every_address_answers_still_gets_an_app(self):
		with patch("commera.plugins.studio.has_theme_page", return_value=True):
			create_custom_plugin("Returns desk", "repeat")
		self.assertTrue(
			frappe.db.get_value("Studio App", "returns-desk", "route").startswith("plugin-returns-desk-")
		)

	def test_creating_commits_nothing_before_the_plugin_is_saved(self):
		with patch.object(frappe.db, "commit") as commit, self.assertRaises(frappe.ValidationError):
			create_custom_plugin("Returns desk", "skull")
		commit.assert_not_called()

	def test_a_plugin_needs_a_name(self):
		for title in ("  ", ".", "..", "!!!"):
			with self.subTest(title=title), self.assertRaisesRegex(frappe.ValidationError, "name"):
				create_custom_plugin(title, "repeat")


class TestLinkStudioApp(CustomPluginSettingsTestCase):
	def test_only_apps_that_can_be_linked_are_listed(self):
		self.make_studio_app("free-draft", pages=())
		self.make_studio_app("free-live", publish_as_island=0)
		self.make_studio_app("linked")
		self.make_plugin("linked")
		for name, publish_as_island in (("exported-off", 0), ("exported-on", 1)):
			self.make_studio_app(name)
			frappe.db.set_value(
				"Studio App",
				name,
				{"is_standard": 1, "frappe_app": "commera", "publish_as_island": publish_as_island},
			)

		apps = {app["name"]: app["is_published"] for app in get_linkable_apps()}

		names = {"free-draft", "free-live", "linked", "exported-off", "exported-on"}
		self.assertEqual(
			{name: is_published for name, is_published in apps.items() if name in names},
			{"exported-on": True, "free-draft": False, "free-live": True},
		)

	def test_a_linked_app_is_building_until_its_rebuild_ends(self):
		app = self.make_studio_app(publish_as_island=0)
		with patch("frappe.enqueue_doc") as enqueue_doc:
			name = link_studio_app(app.name, "Refund desk", "coins")["name"]
		queued = {enqueue_doc.call_args.kwargs["job_id"]}

		with patch("commera.plugins.studio.is_job_enqueued", side_effect=queued.__contains__):
			self.assertEqual(self.get_plugin(name)["state"], "building")
			self.assertEqual(self.get_boot_apps(), ["custom/refund-desk"])
			queued.clear()
			self.assertEqual(self.get_plugin(name)["state"], "build_failed")
			self.write_build(app)
			self.assertEqual(self.get_plugin(name)["state"], "live")

	def get_boot_apps(self) -> list[str]:
		with patch.object(frappe.db, "commit"):
			return [app for app in dashboard.get_boot().plugins["apps"] if app.startswith("custom/")]

	def test_a_deleted_plugin_leaves_an_app_that_can_be_linked_again(self):
		app = self.make_studio_app()
		name = link_studio_app(app.name, "Refund desk", "coins")["name"]
		self.assertNotIn(app.name, [each["name"] for each in get_linkable_apps()])

		delete_custom_plugin(name)

		self.assertFalse(frappe.db.exists("Commera Custom Plugin", name))
		self.assertIn(app.name, [each["name"] for each in get_linkable_apps()])


class TestUpdateCustomPlugin(CustomPluginSettingsTestCase):
	def setUp(self):
		super().setUp()
		app = self.make_studio_app(pages=("Returns", "Exchanges", ("Return", "returns/:name")))
		self.write_build(app)
		self.make_plugin(icon="repeat")

	def test_each_setting_saves_alone(self):
		for field, value in (
			("title", "Refund desk"),
			("icon", "coins"),
			("enabled", False),
			("share_with_users", True),
			("hidden_pages", ["page-1"]),
		):
			with self.subTest(field=field):
				before = self.get_plugin("returns-desk")
				self.assertEqual(update_custom_plugin("returns-desk", **{field: value}), {field: value})
				after = self.get_plugin("returns-desk")
				self.assertEqual(after[field], value)
				unchanged = {"title", "icon", "enabled", "share_with_users", "hidden_pages"} - {field}
				self.assertEqual(
					{key: before[key] for key in unchanged}, {key: after[key] for key in unchanged}
				)

	def test_a_plugin_cannot_lose_its_name(self):
		self.assertRaises(frappe.ValidationError, update_custom_plugin, "returns-desk", title=" ")

	def test_the_list_carries_every_page_a_menu_can_link_to_and_the_sidebar_as_it_is_now(self):
		pages = {page["title"]: page["name"] for page in self.get_plugin("returns-desk")["pages"]}
		self.assertEqual(list(pages), ["Returns", "Exchanges"])

		update_custom_plugin("returns-desk", hidden_pages=[pages["Exchanges"]])

		self.assertEqual(len(self.get_plugin("returns-desk")["pages"]), 2)
		(row,) = [row for row in get_custom_plugins()["sidebar"] if row["app"] == "custom/returns-desk"]
		self.assertEqual((row["label"], row["app_title"]), ("Returns desk", "Returns desk"))

		update_custom_plugin("returns-desk", enabled=False)
		self.assertEqual(get_custom_plugins()["sidebar"], [])

	def test_a_builder_who_is_only_a_commera_user_can_open_a_plugin_once_it_is_shared(self):
		with self.set_user(SHOP_BUILDER):
			self.assertFalse(self.get_plugin("returns-desk")["can_open"])
			update_custom_plugin("returns-desk", share_with_users=True)
			self.assertTrue(self.get_plugin("returns-desk")["can_open"])


class TestCustomPluginSettingsAccess(CustomPluginSettingsTestCase):
	def test_only_builders_reach_the_settings(self):
		self.make_studio_app()
		calls = (
			get_custom_plugins,
			get_linkable_apps,
			lambda: create_custom_plugin("Fit guide", "tags"),
			lambda: link_studio_app("returns-desk", "Returns desk", "repeat"),
			lambda: update_custom_plugin("returns-desk", enabled=False),
			lambda: delete_custom_plugin("returns-desk"),
		)
		for user, is_builder in (
			(SYSTEM_MANAGER, True),
			(STUDIO_ADMIN, True),
			(SHOP_BUILDER, True),
			(STUDIO_OUTSIDER, False),
			(COMMERA_ADMIN_USER, False),
			(SHOP_USER, False),
		):
			with self.subTest(user=user), self.set_user(user), patch.object(frappe.db, "commit"):
				if user != STUDIO_OUTSIDER:
					self.assertEqual(dashboard.get_boot().can_build_custom_plugins, is_builder)
				for call in calls:
					if is_builder:
						call()
					else:
						self.assertRaises(frappe.PermissionError, call)

	def test_a_site_whose_studio_has_no_islands_has_no_settings(self):
		with (
			patch("commera.plugins.custom.has_studio_islands", return_value=False),
			patch.object(frappe.db, "commit"),
		):
			self.assertFalse(dashboard.get_boot().can_build_custom_plugins)
			self.assertRaises(frappe.PermissionError, get_custom_plugins)
