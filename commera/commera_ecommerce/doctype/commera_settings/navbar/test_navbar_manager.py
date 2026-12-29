# Copyright (c) 2026, company@bwhstudios.com and Contributors
# See license.txt

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils.nestedset import get_root_of

from commera.api.admin import menus
from commera.commera_ecommerce.doctype.commera_menu.commera_menu import (
	MENU_DOCTYPE,
	create_entry,
	create_menu,
	get_menu_tree,
	get_sibling_names,
)
from commera.commera_ecommerce.doctype.commera_settings.navbar import navbar_manager

PREFIX = "Test MM"
ITEM_GROUP_SNAPSHOT_FIELDS = ["name", "parent_item_group", "is_group", "lft", "rgt", "modified"]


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


def find_node(menu, name):
	for node in menu:
		if node["name"] == name:
			return node
		found = find_node(node["children"], name)
		if found:
			return found
	return None


class TestNavbarManager(IntegrationTestCase):
	def setUp(self):
		frappe.db.savepoint("navbar_manager_test")
		self.addCleanup(frappe.db.rollback, save_point="navbar_manager_test")
		make_item_group(f"{PREFIX} Shirts")
		make_item_group(f"{PREFIX} Bags")
		frappe.get_doc({"doctype": "Brand", "brand": f"{PREFIX} Brand 1"}).insert()
		self.menu = create_menu(f"{PREFIX} Menu {frappe.generate_hash(length=8)}", "Header").name
		self.men = create_entry(self.menu, f"{PREFIX} Men").name

	def add_node(self, display_name, link_type=None, link_target=None, parent=None):
		entry = create_entry(parent or self.men, display_name, link_type, link_target)
		return find_node(get_menu_tree(self.menu), entry.name)

	def item_group_snapshot(self):
		return frappe.get_all(
			"Item Group", fields=ITEM_GROUP_SNAPSHOT_FIELDS, order_by="name asc", limit_page_length=0
		)

	def test_an_item_group_link_keeps_every_group_in_order(self):
		bags = self.add_node(f"{PREFIX} Both", "Item Group", [f"{PREFIX} Shirts", f"{PREFIX} Bags"])

		self.assertEqual(bags["item_groups"], [f"{PREFIX} Shirts", f"{PREFIX} Bags"])
		self.assertIn("subcategory=Test%20MM%20Shirts%2CTest%20MM%20Bags", bags["href"])

	def test_a_form_encoded_item_group_list_is_read_as_a_list(self):
		bags = self.add_node(f"{PREFIX} Bags", "Item Group", frappe.as_json([f"{PREFIX} Bags"]))

		self.assertEqual(bags["item_groups"], [f"{PREFIX} Bags"])

	def test_brand_url_and_heading_links(self):
		brand = self.add_node(f"{PREFIX} Brand Tab", "Brand", f"{PREFIX} Brand 1")
		external = self.add_node(f"{PREFIX} Blog", "URL", "https://example.com/blog")
		heading = self.add_node(f"{PREFIX} Heading")

		self.assertIn("brands=Test%20MM%20Brand%201", brand["href"])
		self.assertEqual(external["href"], "https://example.com/blog")
		self.assertIsNone(heading["href"])

	def test_a_script_url_and_an_unknown_link_type_are_refused(self):
		for link_type, link_target in (("URL", "javascript:alert(1)"), ("URL", ""), ("Sidebar", "x")):
			with self.subTest(link_type=link_type, link_target=link_target):
				with self.assertRaises(frappe.ValidationError):
					self.add_node(f"{PREFIX} Bad", link_type, link_target)

	def test_a_fragment_url_is_kept(self):
		# Legacy footers use "#" as a placeholder link; copying them into menus must not fail.
		for target in ("#", "#faq"):
			with self.subTest(target=target):
				node = self.add_node(f"{PREFIX} Anchor {target}", "URL", target)
				self.assertEqual(node["href"], target)

	def test_relinking_an_entry_drops_the_old_target(self):
		entry = self.add_node(f"{PREFIX} Bags", "Item Group", [f"{PREFIX} Bags"])

		doc = frappe.get_doc(MENU_DOCTYPE, entry["name"])
		navbar_manager.set_link(doc, "Brand", f"{PREFIX} Brand 1")
		doc.save()

		node = find_node(get_menu_tree(self.menu), entry["name"])
		self.assertEqual(
			(node["link_type"], node["brand"], node["item_groups"]), ("Brand", f"{PREFIX} Brand 1", [])
		)

	def test_editing_the_menu_never_touches_item_group(self):
		accessories = self.add_node(f"{PREFIX} Accessories")
		bags = self.add_node(f"{PREFIX} Bags", "Item Group", [f"{PREFIX} Bags"], parent=accessories["name"])
		women = create_entry(self.menu, f"{PREFIX} Women").name
		before = self.item_group_snapshot()

		menus.update_node(bags["name"], display_name=f"{PREFIX} Handbags")
		menus.move_node(accessories["name"], women, 0)
		menus.set_visibility(bags["name"], 0)
		menus.delete_node(accessories["name"])

		self.assertEqual(before, self.item_group_snapshot())
		self.assertTrue(frappe.db.exists("Item Group", f"{PREFIX} Bags"))

	def test_apply_order_writes_the_display_order_in_the_given_order(self):
		women = create_entry(self.menu, f"{PREFIX} Women").name
		kids = create_entry(self.menu, f"{PREFIX} Kids").name

		navbar_manager.apply_order([kids, women, self.men], MENU_DOCTYPE)

		self.assertEqual(get_sibling_names(self.menu), [kids, women, self.men])
		self.assertEqual(
			frappe.get_all(
				MENU_DOCTYPE,
				filters={"name": ["in", [kids, women, self.men]]},
				order_by="display_order asc",
				pluck="display_order",
			),
			[1, 2, 3],
		)
