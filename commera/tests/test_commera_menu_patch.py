# Copyright (c) 2026, company@bwhstudios.com and Contributors
# See license.txt

import frappe
from frappe.database.schema import add_column

from commera.api.admin.catalog import create_product, save_category
from commera.commera_ecommerce.doctype.commera_menu import legacy_menus
from commera.commera_ecommerce.doctype.commera_menu.commera_menu import (
	FOOTER,
	HEADER,
	MENU_DOCTYPE,
	THEME_SETTINGS,
	create_menu,
	get_entry_count,
	get_menu_tree,
)
from commera.localization.content import register
from commera.patches import create_menus_from_categories_and_footer, restore_missing_collection_slugs
from commera.product_collections import (
	COLLECTION_PRODUCT,
	add_category_collection,
	remove_collection_products,
)
from commera.tests.test_commera_menu import PREFIX, CommeraMenuTestCase, find_by_label

CATEGORY = legacy_menus.CATEGORY
# Columns the old category tree left behind; a fresh install never has them.
LEGACY_CATEGORY_COLUMNS = {
	"category_name": "Data",
	"display_name": "Data",
	"parent_commera_collection": "Data",
	"show_in_menu": "Check",
	"display_order": "Int",
	"link_type": "Data",
	"link_url": "Data",
	"item_group": "Data",
	"lft": "Int",
	"rgt": "Int",
}


def drop_column(column):
	frappe.db.sql_ddl(f"alter table `tab{CATEGORY}` drop column if exists `{column}`")
	frappe.clear_cache(doctype=CATEGORY)


class TestMenuPatch(CommeraMenuTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		missing = [c for c in LEGACY_CATEGORY_COLUMNS if not frappe.db.has_column(CATEGORY, c)]
		for column in missing:
			cls.addClassCleanup(drop_column, column)
			add_column(CATEGORY, column, LEGACY_CATEGORY_COLUMNS[column])
		frappe.clear_cache(doctype=CATEGORY)

	def make_category_tab(self):
		self.category_rows = 0
		tab = self.insert_category_row(f"{PREFIX} Tab {self.tag}", route_slug=f"test_cm_tab_{self.tag}")
		column = self.insert_category_row(f"{PREFIX} Column {self.tag}", parent=tab, display_order=1)
		self.insert_category_row(f"{PREFIX} Url {self.tag}", parent=column, link_type="URL", link_url="/sale")
		self.insert_category_row(f"{PREFIX} Hidden {self.tag}", parent=tab, display_order=2, enabled=0)
		return tab

	def insert_category_row(self, label, parent=None, display_order=0, enabled=1, **values):
		name = frappe.generate_hash(length=10)
		self.category_rows += 1
		row = {
			"name": name,
			"title": label,
			"category_name": label,
			"display_name": label,
			"parent_commera_collection": parent,
			"show_in_menu": 1,
			"enabled": enabled,
			"display_order": display_order,
			"lft": 10**7 + self.category_rows,
			"rgt": 10**7 + self.category_rows,
			**values,
		}
		category = frappe.qb.DocType(CATEGORY)
		frappe.qb.into(category).columns(*row).insert(*row.values()).run()
		return name

	def make_footer_section(self, title, links, enabled=1):
		section = frappe.new_doc("Footer Section Config")
		section.section_title = title
		section.enabled = 1
		for order, (label, url) in enumerate(links, start=1):
			section.append(
				"footer_links", {"link_label": label, "link_url": url, "link_order": order, "enabled": 1}
			)
		section.insert()
		settings = frappe.get_doc("Commera Settings")
		settings.append(
			"footer_sections", {"footer_section": section.name, "section_order": 99, "enabled": enabled}
		)
		settings.save()
		frappe.clear_document_cache("Commera Settings", "Commera Settings")
		return section

	def test_the_category_menu_is_copied_with_its_order_nesting_and_links(self):
		tab = self.make_category_tab()
		menu = create_menu(f"{PREFIX} {self.tag}", HEADER).name

		legacy_menus.copy_category_menu(menu)

		copied = get_menu_tree(menu)
		self.assertEqual(
			[node["label"] for node in copied],
			[node["label"] for node in legacy_menus.get_category_menu_tree()],
		)
		copied_tab = find_by_label(copied, f"{PREFIX} Tab {self.tag}")
		self.assertEqual((copied_tab["link_type"], copied_tab["collection"]), ("Collection", tab))
		self.assertEqual(copied_tab["href"], f"/products?category=test_cm_tab_{self.tag}")
		self.assertEqual(
			[child["label"] for child in copied_tab["children"]],
			[f"{PREFIX} Column {self.tag}", f"{PREFIX} Hidden {self.tag}"],
		)
		self.assertFalse(copied_tab["children"][1]["visible"])
		url_entry = find_by_label(copied, f"{PREFIX} Url {self.tag}")
		self.assertEqual((url_entry["link_type"], url_entry["href"]), ("URL", "/sale"))

	def test_the_slug_patch_runs_on_the_columns_the_flat_doctype_dropped(self):
		"""post_model_sync sees the flat meta, so a meta gate made this patch a no-op on every upgrade."""
		self.category_rows = 0
		tab = self.insert_category_row(f"{PREFIX} Tab {self.tag}")
		hidden = self.insert_category_row(f"{PREFIX} Hidden {self.tag}", parent=tab, show_in_menu=0)
		menu_only = self.insert_category_row(f"{PREFIX} Menu only {self.tag}", parent=tab)

		restore_missing_collection_slugs.execute()

		slugs = dict(
			frappe.get_all(
				CATEGORY, {"name": ("in", [tab, hidden, menu_only])}, ["name", "route_slug"], as_list=True
			)
		)
		self.assertTrue(slugs[tab])
		self.assertTrue(slugs[hidden])
		self.assertIsNone(slugs[menu_only])

	def test_slug_repair_leaves_a_removed_product_out_of_its_collection(self):
		item_group = save_category(f"{PREFIX} Group {self.tag}")["name"]
		collection = add_category_collection(item_group)
		frappe.db.set_value(CATEGORY, collection, "item_group", item_group)
		item = create_product(f"{PREFIX} Product {self.tag}", category=item_group, collections=[collection])
		product = frappe.db.get_value("Style Attribute Configurator", {"item_template": item["name"]})
		membership = {"parent": collection, "parenttype": CATEGORY, "product": product}
		self.assertTrue(
			frappe.db.exists("Style Attribute Variant", {"configurator": product, "item_group": item_group})
		)
		self.assertTrue(frappe.db.exists(COLLECTION_PRODUCT, membership))
		remove_collection_products(product, [collection])

		restore_missing_collection_slugs.execute()

		self.assertFalse(frappe.db.exists(COLLECTION_PRODUCT, membership))

	def test_footer_sections_become_columns_of_links_with_their_translations(self):
		section = self.make_footer_section(
			f"{PREFIX} Help {self.tag}", [("Returns", "/returns"), ("Contact", "/contact")]
		)
		register("Footer Section Config", section.name, "section_title", "ar", "مساعدة")
		menu = create_menu(f"{PREFIX} {self.tag}", FOOTER).name

		legacy_menus.copy_footer_sections(menu)

		column = find_by_label(get_menu_tree(menu), f"{PREFIX} Help {self.tag}")
		self.assertEqual(
			[(link["label"], link["link_type"]) for link in column["children"]],
			[("Returns", "URL"), ("Contact", "URL")],
		)
		self.assertEqual(
			frappe.db.get_value(
				"Content Translation",
				{"reference_doctype": MENU_DOCTYPE, "reference_name": column["name"], "language": "ar"},
				"translated_value",
			),
			"مساعدة",
		)

	def test_a_disabled_footer_section_is_copied_hidden(self):
		self.make_footer_section(f"{PREFIX} Off {self.tag}", [("Link", "/link")], enabled=0)
		menu = create_menu(f"{PREFIX} {self.tag}", FOOTER).name

		legacy_menus.copy_footer_sections(menu)

		self.assertFalse(find_by_label(get_menu_tree(menu), f"{PREFIX} Off {self.tag}")["visible"])

	def test_no_footer_sections_leaves_an_empty_footer_menu(self):
		settings = frappe.get_doc("Commera Settings")
		settings.footer_sections = []
		settings.save()
		frappe.clear_document_cache("Commera Settings", "Commera Settings")
		menu = create_menu(f"{PREFIX} {self.tag}", FOOTER).name

		legacy_menus.copy_footer_sections(menu)

		self.assertEqual(get_entry_count(menu), 0)

	def test_the_patch_runs_twice_without_duplicating_and_points_empty_slots_at_its_menus(self):
		frappe.db.set_single_value(THEME_SETTINGS, {"header_menu": None, "footer_menu": None})
		self.reset_caches()

		create_menus_from_categories_and_footer.execute()
		first = count_menus()
		create_menus_from_categories_and_footer.execute()

		self.assertEqual(count_menus(), first)
		settings = frappe.get_doc(THEME_SETTINGS)
		self.assertEqual(
			frappe.db.get_value(MENU_DOCTYPE, settings.header_menu, "title"), legacy_menus.MAIN_MENU
		)
		self.assertEqual(
			frappe.db.get_value(MENU_DOCTYPE, settings.footer_menu, "title"), legacy_menus.FOOTER_MENU
		)

	def test_the_patch_leaves_a_slot_the_merchant_already_picked(self):
		mine = create_menu(f"{PREFIX} {self.tag}", HEADER).name
		frappe.db.set_single_value(THEME_SETTINGS, "header_menu", mine)
		self.reset_caches()

		create_menus_from_categories_and_footer.execute()

		self.assertEqual(frappe.db.get_single_value(THEME_SETTINGS, "header_menu"), mine)


def count_menus():
	return (
		frappe.db.count(MENU_DOCTYPE, {"parent_commera_menu": ("is", "not set")}),
		frappe.db.count(MENU_DOCTYPE),
	)
