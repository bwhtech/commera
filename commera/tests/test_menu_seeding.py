# Copyright (c) 2026, company@bwhstudios.com and Contributors
# See license.txt

"""The menu is a copy of the Item Group tree, taken once; afterwards the two trees are independent."""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils.nestedset import get_root_of

from commera.api.admin import menus
from commera.commera.doctype.commera_menu.commera_menu import (
	FOOTER,
	HEADER,
	MENU_DOCTYPE,
	THEME_SETTINGS,
	create_entry,
	create_menu,
	get_entry_count,
	get_menu_tree,
)
from commera.commera.doctype.commera_menu.legacy_menus import FOOTER_MENU, MAIN_MENU
from commera.commera.doctype.commera_settings.navbar import navbar_manager
from commera.patches import create_menus_from_categories_and_footer
from commera.patches import move_item_group_links_onto_the_menu_entry as link_migration
from commera.setup import migrate
from commera.storefront.frame import get_storefront_footer

PREFIX = "Test Seed"
# The shape the app briefly shipped between the single link and the table it is back on.
INTERIM_DOCTYPE = "Ecommerce Category Item Group Link"


def make_item_group(name, parent=None):
	return frappe.get_doc(
		{
			"doctype": "Item Group",
			"item_group_name": name,
			# commera makes the storefront display name mandatory on Item Group.
			"custom_displayname": name,
			"parent_item_group": parent or get_root_of("Item Group"),
			"is_group": 1,
		}
	).insert()


def walk(nodes):
	for node in nodes:
		yield node
		yield from walk(node["children"])


class TestMenuSeeding(IntegrationTestCase):
	def setUp(self):
		frappe.db.savepoint("menu_seeding_test")
		self.addCleanup(frappe.db.rollback, save_point="menu_seeding_test")
		self.prefix = f"{PREFIX} {frappe.generate_hash(length=8)}"
		self.shoes = make_item_group(f"{self.prefix} Shoes").name
		self.sneakers = make_item_group(f"{self.prefix} Sneakers", self.shoes).name
		self.boots = make_item_group(f"{self.prefix} Boots", self.shoes).name
		frappe.local.commera_storefront_menu = None
		self.addCleanup(setattr, frappe.local, "commera_storefront_menu", None)

	def seed(self):
		menu = create_menu(f"{self.prefix} Menu", HEADER).name
		navbar_manager.add_item_group_entries(menu)
		return menu

	def seeded_entries(self, menu):
		return {
			node["item_groups"][0]: node
			for node in walk(get_menu_tree(menu))
			if node["item_groups"] and node["item_groups"][0].startswith(self.prefix)
		}

	def item_group_snapshot(self):
		return frappe.get_all(
			"Item Group",
			filters={"name": ["like", f"{self.prefix}%"]},
			fields=["name", "parent_item_group", "is_group", "lft", "rgt", "modified"],
			order_by="name asc",
		)

	def test_seeding_copies_the_item_group_tree_shape(self):
		menu = self.seed()

		entries = self.seeded_entries(menu)
		self.assertEqual(set(entries), {self.shoes, self.sneakers, self.boots})
		root = entries[self.shoes]
		self.assertEqual(root["parent"], menu)
		self.assertEqual(root["label"], f"{self.prefix} Shoes")
		self.assertEqual(entries[self.sneakers]["parent"], root["name"])
		self.assertEqual(entries[self.boots]["parent"], root["name"])

	def test_seeding_gives_every_entry_valid_tree_bounds(self):
		entries = self.seeded_entries(self.seed())

		bounds = {
			item_group: frappe.db.get_value(MENU_DOCTYPE, entry["name"], ["lft", "rgt"])
			for item_group, entry in entries.items()
		}
		root_lft, root_rgt = bounds[self.shoes]
		self.assertGreater(root_rgt, root_lft)
		for item_group in (self.sneakers, self.boots):
			lft, rgt = bounds[item_group]
			self.assertGreater(lft, root_lft)
			self.assertLess(rgt, root_rgt)

	def test_the_menu_and_the_catalogue_stay_independent(self):
		entries = self.seeded_entries(self.seed())
		before = self.item_group_snapshot()

		menus.update_node(entries[self.sneakers]["name"], display_name=f"{self.prefix} Trainers")
		menus.delete_node(entries[self.boots]["name"])

		self.assertEqual(before, self.item_group_snapshot())
		self.assertTrue(frappe.db.exists("Item Group", self.boots))

	def test_a_new_item_group_does_not_appear_in_the_menu_on_its_own(self):
		menu = self.seed()

		sandals = make_item_group(f"{self.prefix} Sandals", self.shoes).name

		self.assertNotIn(sandals, self.seeded_entries(menu))

	def test_install_seeds_a_main_menu_only_when_the_store_has_none(self):
		frappe.db.delete(MENU_DOCTYPE)

		navbar_manager.seed_menu_when_empty()
		[main_menu] = frappe.get_all(
			MENU_DOCTYPE, filters={"parent_commera_menu": ("is", "not set")}, fields=["name", "title"]
		)
		self.assertEqual(main_menu.title, MAIN_MENU)
		self.assertIn(self.shoes, self.seeded_entries(main_menu.name))

		# A shop owner who built their own menu must not have the catalogue poured back into it.
		frappe.db.delete(MENU_DOCTYPE)
		hand_built = create_menu(f"{self.prefix} Hand Built", HEADER).name
		create_entry(hand_built, f"{self.prefix} Sale")

		navbar_manager.seed_menu_when_empty()
		self.assertEqual(frappe.db.count(MENU_DOCTYPE), 2)


class TestStarterFooter(IntegrationTestCase):
	def setUp(self):
		frappe.db.savepoint("starter_footer_test")
		self.addCleanup(frappe.clear_document_cache, THEME_SETTINGS, THEME_SETTINGS)
		self.addCleanup(frappe.db.rollback, save_point="starter_footer_test")
		frappe.db.delete(MENU_DOCTYPE)
		frappe.db.delete("Footer Section Mapping", {"parent": "Commera Settings"})
		frappe.clear_document_cache("Commera Settings", "Commera Settings")
		frappe.db.set_single_value(THEME_SETTINGS, {"header_menu": None, "footer_menu": None})
		frappe.clear_document_cache(THEME_SETTINGS, THEME_SETTINGS)

	def run_after_install(self):
		# These steps alter tables, and the implicit commit would end the test's savepoint.
		skipped = (
			migrate.sync_doctypes,
			migrate.create_customizations,
			migrate.ensure_performance_indexes,
			migrate.ensure_storefront_search_index,
		)
		steps = [step for step in migrate.STEPS if step.run not in skipped]
		with patch.object(migrate, "STEPS", steps):
			migrate.after_install()

	def get_footer(self):
		return [
			(column.title, [(link.title, link.url) for link in column.links])
			for column in get_storefront_footer()
		]

	def test_a_new_install_gets_the_starter_links(self):
		self.run_after_install()

		self.assertEqual(
			self.get_footer(),
			[
				("Shop", [("All products", "/products")]),
				("Account", [("My account", "/account/profile"), ("Orders", "/account/orders")]),
			],
		)

	def test_a_footer_with_entries_is_left_alone(self):
		footer = create_menu(FOOTER_MENU, FOOTER).name
		create_entry(footer, "Our story", "URL", "/our-story")

		self.run_after_install()

		self.assertEqual(self.get_footer(), [("Our story", [])])

	def test_the_upgrade_patch_leaves_an_empty_footer_empty(self):
		footer = create_menu(FOOTER_MENU, FOOTER).name

		create_menus_from_categories_and_footer.execute()

		self.assertEqual(get_entry_count(footer), 0)


class TestItemGroupLinkMigration(IntegrationTestCase):
	def tearDown(self):
		if frappe.db.exists("DocType", INTERIM_DOCTYPE):
			frappe.delete_doc("DocType", INTERIM_DOCTYPE, ignore_permissions=True)

	def test_the_interim_table_is_dropped(self):
		make_interim_child_doctype()

		link_migration.execute()

		self.assertFalse(frappe.db.exists("DocType", INTERIM_DOCTYPE))
		# Deleting the DocType does not drop its table, and an orphan table survives every later migrate.
		self.assertFalse(frappe.db.table_exists(INTERIM_DOCTYPE))


def make_interim_child_doctype():
	if frappe.db.exists("DocType", INTERIM_DOCTYPE):
		return

	frappe.get_doc(
		{
			"doctype": "DocType",
			"name": INTERIM_DOCTYPE,
			"module": "Commera",
			"custom": 1,
			"istable": 1,
			"fields": [
				{
					"fieldname": "item_group",
					"fieldtype": "Link",
					"label": "Item Group",
					"options": "Item Group",
				}
			],
			"permissions": [],
		}
	).insert()
