# Copyright (c) 2026, company@bwhstudios.com and Contributors
# See license.txt

"""Fixture helpers shared across the app's test suites."""

import frappe

from commera.install import TEST_ITEM_GROUP


def get_test_item() -> str:
	"""A plain sellable item to hang fixtures off: a bare CI site ships none, and `Item[0]` throws."""
	item_code = "ZZ Test Item"
	if not frappe.db.exists("Item", item_code):
		frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": item_code,
				"item_name": item_code,
				"item_group": TEST_ITEM_GROUP,
				"stock_uom": "Nos",
				"is_stock_item": 0,
			}
		).insert(ignore_permissions=True)

	return item_code


def make_test_configurator(item_group: str) -> str:
	"""A product of the test's own, filed in `item_group`'s collection the way a created product is."""
	item = frappe.get_doc(
		{
			"doctype": "Item",
			"item_code": f"ZZ-STYLE-{frappe.generate_hash(length=8).upper()}",
			"item_group": item_group,
			"stock_uom": "Nos",
		}
	).insert(ignore_permissions=True)
	return (
		frappe.get_doc(
			{
				"doctype": "Style Attribute Configurator",
				"item_template": item.name,
				"item_attribute": get_test_attribute(),
			}
		)
		.insert(ignore_permissions=True)
		.name
	)


def get_test_attribute() -> str:
	attribute = "ZZ Test Attribute"
	if not frappe.db.exists("Item Attribute", attribute):
		frappe.get_doc(
			{
				"doctype": "Item Attribute",
				"attribute_name": attribute,
				"item_attribute_values": [{"attribute_value": "ZZ Value", "abbr": "ZZV"}],
			}
		).insert(ignore_permissions=True)
	return attribute


def get_test_configurator() -> str:
	"""The configurator every Style Attribute Variant fixture points at, created on first ask."""
	attribute = "ZZ Test Attribute"
	if not frappe.db.exists("Item Attribute", attribute):
		frappe.get_doc(
			{
				"doctype": "Item Attribute",
				"attribute_name": attribute,
				"item_attribute_values": [{"attribute_value": "ZZ Value", "abbr": "ZZV"}],
			}
		).insert(ignore_permissions=True)

	name = f"{get_test_item()} {attribute}"
	if not frappe.db.exists("Style Attribute Configurator", name):
		frappe.get_doc(
			{
				"doctype": "Style Attribute Configurator",
				"item_template": get_test_item(),
				"item_attribute": attribute,
			}
		).insert(ignore_permissions=True)

	return name


def pick_test_menu(test, menu_type="Header"):
	"""A new menu the storefront shows in its `menu_type` slot until the test ends, then removed."""
	from commera.commera_ecommerce.doctype.commera_menu.commera_menu import (
		SLOT_FIELDS,
		THEME_SETTINGS,
		create_menu,
		delete_subtree,
	)
	from commera.commera_ecommerce.doctype.commera_menu.menu_links import clear_menu_tree_cache

	def set_slot(menu):
		frappe.db.set_single_value(THEME_SETTINGS, SLOT_FIELDS[menu_type], menu)
		frappe.clear_document_cache(THEME_SETTINGS, THEME_SETTINGS)
		clear_menu_tree_cache()

	menu = create_menu(f"Test Menu {frappe.generate_hash(length=8)}", menu_type).name
	previous = frappe.db.get_single_value(THEME_SETTINGS, SLOT_FIELDS[menu_type])
	set_slot(menu)
	test.addCleanup(delete_subtree, menu)
	test.addCleanup(set_slot, previous)
	return menu
