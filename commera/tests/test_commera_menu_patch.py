# Copyright (c) 2026, company@bwhstudios.com and Contributors
# See license.txt

import unittest
from unittest.mock import patch

import frappe
from frappe.database.schema import add_column
from frappe.model.document import get_document_cache_key

from commera.api.admin.catalog import create_product
from commera.catalog.collections import save_category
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
from commera.commera_ecommerce.doctype.commera_menu.menu_links import ITEM_GROUP_LINK_DOCTYPE
from commera.localization.content import register
from commera.patches import (
	add_collection_slugs,
	create_menus_from_categories_and_footer,
	move_category_item_groups_into_collections,
	move_collections_into_ecommerce_categories,
)
from commera.product_collections import COLLECTION_PRODUCT, get_product_configurators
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
BETA_8_CATEGORY_COLUMNS = {
	column: kind
	for column, kind in LEGACY_CATEGORY_COLUMNS.items()
	if column not in ("show_in_menu", "item_group")
}


def drop_column(column):
	frappe.db.sql_ddl(f"alter table `tab{CATEGORY}` drop column if exists `{column}`")
	frappe.clear_cache(doctype=CATEGORY)


class LegacyCategoryTestCase(CommeraMenuTestCase):
	COLUMNS = LEGACY_CATEGORY_COLUMNS

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		missing = [c for c in cls.COLUMNS if not frappe.db.has_column(CATEGORY, c)]
		for column in missing:
			cls.addClassCleanup(drop_column, column)
			add_column(CATEGORY, column, cls.COLUMNS[column])
		frappe.clear_cache(doctype=CATEGORY)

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
		row = {column: value for column, value in row.items() if frappe.db.has_column(CATEGORY, column)}
		category = frappe.qb.DocType(CATEGORY)
		frappe.qb.into(category).columns(*row).insert(*row.values()).run()
		return name


class TestMenuPatch(LegacyCategoryTestCase):
	def make_category_tab(self):
		self.category_rows = 0
		tab = self.insert_category_row(f"{PREFIX} Tab {self.tag}", route_slug=f"test_cm_tab_{self.tag}")
		column = self.insert_category_row(f"{PREFIX} Column {self.tag}", parent=tab, display_order=1)
		self.insert_category_row(f"{PREFIX} Url {self.tag}", parent=column, link_type="URL", link_url="/sale")
		self.insert_category_row(f"{PREFIX} Hidden {self.tag}", parent=tab, display_order=2, enabled=0)
		return tab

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

		add_collection_slugs.execute()

		slugs = dict(
			frappe.get_all(
				CATEGORY, {"name": ("in", [tab, hidden, menu_only])}, ["name", "route_slug"], as_list=True
			)
		)
		self.assertTrue(slugs[tab])
		self.assertTrue(slugs[hidden])
		self.assertIsNone(slugs[menu_only])

	def test_saving_a_product_reuses_the_collection_with_a_retained_item_group_link(self):
		self.category_rows = 0
		group = save_category(f"{PREFIX} Clearance {self.tag}")["name"]
		product = create_product(title=f"{PREFIX} Clearance shirt {self.tag}", category=group)["name"]
		mirror = frappe.db.get_value(CATEGORY, {"title": group})
		frappe.db.delete(COLLECTION_PRODUCT, {"parent": mirror})
		frappe.db.delete(CATEGORY, {"name": mirror})
		legacy = self.insert_category_row(
			f"{PREFIX} Sale {self.tag}", item_group=group, route_slug=f"test_cm_sale_{self.tag}"
		)

		move_collections_into_ecommerce_categories.execute()

		new_product = create_product(title=f"{PREFIX} New Clearance shirt {self.tag}", category=group)["name"]
		configurators = get_product_configurators([product, new_product])
		self.assertCountEqual(
			frappe.get_all(COLLECTION_PRODUCT, {"parent": legacy}, pluck="product"), configurators.values()
		)
		self.assertFalse(frappe.db.exists(CATEGORY, {"title": group}))

	def test_saving_a_product_prefers_the_dedicated_mirror_over_an_older_child_link(self):
		self.category_rows = 0
		group = save_category(f"{PREFIX} Clearance {self.tag}")["name"]
		menu_entry = self.insert_category_row(
			f"{PREFIX} Sale {self.tag}", route_slug=f"test_cm_sale_{self.tag}", creation="2020-01-01"
		)
		link = frappe.new_doc(
			ITEM_GROUP_LINK_DOCTYPE, parent_doc=frappe._dict(name=menu_entry, doctype=CATEGORY)
		)
		link.update({"parentfield": "link_item_groups", "item_group": group})
		link.db_insert()
		mirror = self.insert_category_row(
			group, item_group=group, route_slug=f"test_cm_clearance_{self.tag}", creation="2020-01-02"
		)

		product = create_product(title=f"{PREFIX} Clearance shirt {self.tag}", category=group)["name"]
		configurator = get_product_configurators([product])[product]
		self.assertTrue(frappe.db.exists(COLLECTION_PRODUCT, {"parent": mirror, "product": configurator}))
		self.assertFalse(
			frappe.db.exists(COLLECTION_PRODUCT, {"parent": menu_entry, "product": configurator})
		)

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

	def test_footer_sections_are_copied_past_an_outdated_settings_cache(self):
		outdated = frappe.get_cached_doc("Commera Settings")
		self.make_footer_section(f"{PREFIX} New {self.tag}", [("Link", "/link")])
		frappe.cache.set_value(get_document_cache_key("Commera Settings", "Commera Settings"), outdated)
		self.addCleanup(frappe.clear_document_cache, "Commera Settings", "Commera Settings")
		menu = create_menu(f"{PREFIX} {self.tag}", FOOTER).name

		legacy_menus.copy_footer_sections(menu)

		self.assertIsNotNone(find_by_label(get_menu_tree(menu), f"{PREFIX} New {self.tag}"))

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


class TestBeta8MenuPatch(LegacyCategoryTestCase):
	"""Beta.8 tables have no show_in_menu, and a category listed the products of its linked item groups."""

	COLUMNS = BETA_8_CATEGORY_COLUMNS

	@classmethod
	def setUpClass(cls):
		if frappe.db.has_column(CATEGORY, "show_in_menu"):
			raise unittest.SkipTest("This site's category table has the beta.9 shape.")
		super().setUpClass()

	def make_product_group(self, label, parent=None):
		title = f"{PREFIX} {label} group {self.tag}"
		if parent:
			frappe.db.set_value("Item Group", parent, "is_group", 1)
			group = {"doctype": "Item Group", "item_group_name": title, "parent_item_group": parent}
			item_group = frappe.get_doc(group).insert().name
		else:
			item_group = save_category(title)["name"]
		product = create_product(title=f"{PREFIX} {label} {self.tag}", category=item_group)["name"]
		return item_group, get_product_configurators([product])[product]

	def insert_linked_row(self, label, item_group, **values):
		name = self.insert_category_row(f"{PREFIX} {label} {self.tag}", link_type="Item Group", **values)
		self.insert_item_group_link(name, item_group)
		return name

	def insert_item_group_link(self, name, item_group):
		link = frappe.new_doc(ITEM_GROUP_LINK_DOCTYPE, parent_doc=frappe._dict(name=name, doctype=CATEGORY))
		link.update({"parentfield": "link_item_groups", "item_group": item_group})
		link.db_insert()

	def get_products(self, collection):
		return frappe.get_all(COLLECTION_PRODUCT, {"parent": collection}, pluck="product")

	@patch.object(move_category_item_groups_into_collections, "enqueue_full_rebuild")
	def test_categories_keep_their_products_and_the_menu_keeps_the_tree(self, enqueue_full_rebuild):
		shirts_group, shirt = self.make_product_group("Shirts")
		_, polo = self.make_product_group("Polos", parent=shirts_group)
		clearance_group, clearance = self.make_product_group("Clearance")
		hidden_group, hidden_product = self.make_product_group("Hidden")
		mirror = frappe.db.get_value(CATEGORY, {"title": hidden_group})
		frappe.db.delete(COLLECTION_PRODUCT, {"parent": mirror})
		frappe.db.delete(CATEGORY, {"name": mirror})
		self.category_rows = 0
		tab = self.insert_category_row(f"{PREFIX} Tab {self.tag}", route_slug=f"test_cm_tab_{self.tag}")
		shirts = self.insert_linked_row("Shirts", shirts_group, parent=tab, display_order=1)
		archive = self.insert_category_row(
			f"{PREFIX} Archive {self.tag}", parent=tab, display_order=2, enabled=0
		)
		self.insert_linked_row("Clearance", clearance_group, parent=archive)
		self.insert_linked_row("Sale", clearance_group, route_slug=f"test_cm_sale_{self.tag}")
		hidden = self.insert_linked_row("Hidden", hidden_group, parent=tab, display_order=3, enabled=0)
		info = self.insert_category_row(f"{PREFIX} Info {self.tag}", route_slug=f"test_cm_info_{self.tag}")
		self.insert_category_row(f"{PREFIX} Help {self.tag}", parent=info, link_type="URL", link_url="/help")
		menu = create_menu(f"{PREFIX} {self.tag}", HEADER).name

		move_category_item_groups_into_collections.execute()
		legacy_menus.copy_category_menu(menu)

		# Beta.8 filtered an entry on its exact groups; only a tab's page added their descendants.
		self.assertEqual(
			(sorted(self.get_products(tab)), self.get_products(shirts)), (sorted([shirt, polo]), [shirt])
		)
		self.assertNotIn(clearance, self.get_products(tab), "A hidden branch listed nothing in beta.8")
		self.assertTrue(frappe.db.get_value(CATEGORY, shirts, "route_slug"))
		copied = get_menu_tree(menu)
		copied_shirts = find_by_label(copied, f"{PREFIX} Tab {self.tag}")["children"][0]
		self.assertEqual((copied_shirts["link_type"], copied_shirts["collection"]), ("Collection", shirts))
		self.assertEqual(find_by_label(copied, f"{PREFIX} Sale {self.tag}")["link_type"], "Item Group")
		copied_info = find_by_label(copied, f"{PREFIX} Info {self.tag}")
		self.assertEqual((copied_info["link_type"], copied_info["url"]), ("URL", "/products"))
		enqueue_full_rebuild.assert_called_once()

		move_collections_into_ecommerce_categories.execute()
		self.assertEqual(get_menu_tree(menu), copied, "New collections stay out of the copied menu")
		entry = find_by_label(copied, f"{PREFIX} Hidden {self.tag}")
		self.assertEqual((entry["collection"], entry["visible"]), (hidden, False))
		self.assertFalse(frappe.db.get_value(CATEGORY, hidden, "enabled"))
		mirror = frappe.db.get_value(CATEGORY, {"title": hidden_group, "enabled": 1})
		self.assertEqual(self.get_products(mirror), [hidden_product])

	@patch.object(move_category_item_groups_into_collections, "enqueue_full_rebuild")
	def test_a_title_collision_preserves_legacy_links_and_survives_a_rerun(self, _enqueue_full_rebuild):
		clearance_group, clearance = self.make_product_group("Clearance")
		sale_group, sale = self.make_product_group("Sale")
		self.category_rows = 0
		tab = self.insert_category_row(f"{PREFIX} Tab {self.tag}")
		legacy = self.insert_linked_row(
			"Sale", clearance_group, parent=tab, title=sale_group, route_slug=frappe.scrub(sale_group)
		)
		self.insert_item_group_link(legacy, sale_group)
		products = {clearance_group: clearance, sale_group: sale}
		for group in products:
			mirrored = frappe.get_all(CATEGORY, {"title": group, "name": ("!=", legacy)}, pluck="name")
			if mirrored:
				frappe.db.delete(COLLECTION_PRODUCT, {"parent": ("in", mirrored)})
				frappe.db.delete(CATEGORY, {"name": ("in", mirrored)})

		menu = create_menu(f"{PREFIX} {self.tag}", HEADER).name
		move_category_item_groups_into_collections.execute()
		legacy_menus.copy_category_menu(menu)
		move_collections_into_ecommerce_categories.execute()

		mirrors = {}
		for group in products:
			matches = frappe.get_all(CATEGORY, {"title": group, "name": ("!=", legacy)}, pluck="name")
			self.assertEqual(len(matches), 1)
			mirrors[group] = matches[0]
		self.assertNotEqual(mirrors[clearance_group], mirrors[sale_group])

		move_collections_into_ecommerce_categories.execute()

		for group, original in products.items():
			matches = frappe.get_all(CATEGORY, {"title": group, "name": ("!=", legacy)}, pluck="name")
			self.assertEqual(matches, [mirrors[group]])
			self.assertEqual(self.get_products(mirrors[group]), [original])
			product = create_product(title=f"{group} New product", category=group)["name"]
			configurator = get_product_configurators([product])[product]
			self.assertCountEqual(self.get_products(mirrors[group]), [original, configurator])

		self.assertCountEqual(self.get_products(legacy), [clearance, sale])
		entry = find_by_label(get_menu_tree(menu), f"{PREFIX} Sale {self.tag}")
		self.assertEqual((entry["link_type"], entry["collection"]), ("Collection", legacy))

	@patch.object(move_category_item_groups_into_collections, "enqueue_full_rebuild")
	def test_the_menu_root_keeps_only_the_products_from_its_legacy_branch(self, _enqueue_full_rebuild):
		clearance_group, clearance = self.make_product_group("Clearance")
		sale_group, sale = self.make_product_group("Sale")
		mirrored = frappe.get_all(CATEGORY, {"title": sale_group}, pluck="name")
		frappe.db.delete(COLLECTION_PRODUCT, {"parent": ("in", mirrored)})
		frappe.db.delete(CATEGORY, {"name": ("in", mirrored)})

		self.category_rows = 0
		root = self.insert_category_row(sale_group)
		self.insert_item_group_link(root, sale_group)
		self.insert_linked_row("Clearance", clearance_group, parent=root)
		menu = legacy_menus.get_or_create_menu(legacy_menus.MAIN_MENU, HEADER)
		legacy_menus.remove_entries(menu)

		move_category_item_groups_into_collections.execute()
		create_menus_from_categories_and_footer.execute()
		move_collections_into_ecommerce_categories.execute()

		entry = find_by_label(get_menu_tree(menu), sale_group)
		self.assertEqual((entry["link_type"], entry["collection"]), ("Collection", root))
		self.assertCountEqual(self.get_products(root), [clearance, sale])
		mirror = frappe.db.get_value(CATEGORY, {"title": sale_group, "name": ("!=", root)})
		self.assertEqual(self.get_products(mirror), [sale])

		move_collections_into_ecommerce_categories.execute()

		self.assertEqual(
			frappe.get_all(CATEGORY, {"title": sale_group, "name": ("!=", root)}, pluck="name"), [mirror]
		)
		self.assertEqual(self.get_products(mirror), [sale])


class TestCollectionPatch(CommeraMenuTestCase):
	def test_an_item_group_collection_gets_its_collection_and_products(self):
		item_group = save_category(f"{PREFIX} Linen {self.tag}")["name"]
		product = create_product(title=f"{PREFIX} Linen shirt {self.tag}", category=item_group)["name"]
		# A store from before collections were mirrored has no Commera Collection for the group.
		mirrored = frappe.get_all(CATEGORY, {"title": item_group}, pluck="name")
		frappe.db.delete(COLLECTION_PRODUCT, {"parent": ("in", mirrored or [""])})
		frappe.db.delete(CATEGORY, {"title": item_group})

		move_collections_into_ecommerce_categories.execute()

		collection = frappe.db.get_value(CATEGORY, {"title": item_group})
		self.assertEqual(
			frappe.get_all(COLLECTION_PRODUCT, {"parent": collection}, pluck="product"),
			[get_product_configurators([product])[product]],
		)


def count_menus():
	return (
		frappe.db.count(MENU_DOCTYPE, {"parent_commera_menu": ("is", "not set")}),
		frappe.db.count(MENU_DOCTYPE),
	)
