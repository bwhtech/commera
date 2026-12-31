from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from commera.commera.doctype.commera_menu.commera_menu import create_entry, get_menu_tree
from commera.localization import get_translatable_fields, register
from commera.sdk import catalog, shop
from commera.storefront.shop_data import find_menu_root, get_category_facets, get_storefront_menu
from commera.tests import pick_test_menu
from commera.tests.test_content_translation import use_storefront_language
from commera.tests.test_localization import set_storefront_languages
from commera.themes.commera_standard.pages.products import details
from commera.themes.commera_standard.pages.products.list import add_seo
from commera.www.products.list import apply_category_scope

CATEGORY = "Commera Collection"
MENU = "Commera Menu"


class TestCategoryTranslation(IntegrationTestCase):
	def setUp(self):
		set_storefront_languages("en", published=("en", "ar"))
		self.addCleanup(frappe.clear_document_cache, "Commera Settings", "Commera Settings")
		self.tab = self.make_category("Tab", meta_title="Tab title", meta_description="Tab text")
		self.entry = self.make_category("Entry")
		register(CATEGORY, self.tab.name, "title", "ar", "رجال")
		register(CATEGORY, self.tab.name, "meta_title", "ar", "ملابس الرجال")
		register(CATEGORY, self.tab.name, "meta_description", "ar", "تسوق ملابس الرجال")
		register(CATEGORY, self.entry.name, "title", "ar", "قمصان")
		self.menu = pick_test_menu(self)
		self.menu_tab_entry = create_entry(
			self.menu, f"Men {frappe.generate_hash(length=8)}", "Collection", self.tab.name
		)
		self.menu_entry = self.make_menu_entry("Shirts")
		register(MENU, self.menu_tab_entry.name, "title", "ar", "رجال")
		register(MENU, self.menu_entry.name, "title", "ar", "قمصان")

	def make_menu_entry(self, label):
		return create_entry(self.menu_tab_entry.name, f"{label} {frappe.generate_hash(length=8)}")

	def make_category(self, label, **values):
		category = frappe.get_doc(
			{
				"doctype": CATEGORY,
				"title": f"{label} {frappe.generate_hash(length=8)}",
				"enabled": 1,
				**values,
			}
		).insert(ignore_permissions=True)
		return category

	def serve(self, language):
		use_storefront_language(self, language)
		frappe.local.commera_storefront_menu = None
		self.addCleanup(setattr, frappe.local, "commera_storefront_menu", None)

	def menu_tab(self):
		return next(item for item in shop.get_shop()["menu"] if item["target"] == self.tab.route_slug)

	def test_the_registry_declares_the_title_and_seo_fields(self):
		self.assertEqual(get_translatable_fields(CATEGORY), {"title", "meta_title", "meta_description"})

	def test_a_collection_shows_its_translated_title_and_seo(self):
		self.serve("ar")
		collection = catalog.get_collection(self.tab.route_slug)

		self.assertEqual((collection["title"], collection["description"]), ("رجال", ""))
		self.assertEqual(
			collection["seo"],
			{
				"title": "ملابس الرجال",
				"custom_title": True,
				"description": "تسوق ملابس الرجال",
				"noindex": False,
			},
		)
		listed = next(c for c in catalog.list_collections() if c["handle"] == self.tab.route_slug)
		self.assertEqual((listed["title"], listed["description"]), ("رجال", ""))

	def test_the_default_language_shows_the_source(self):
		self.serve("en")
		collection = catalog.get_collection(self.tab.route_slug)

		self.assertEqual(collection["title"], self.tab.title)
		self.assertEqual(collection["seo"]["title"], "Tab title")
		self.assertEqual(self.menu_tab()["items"][0]["title"], self.menu_entry.title)

	def test_the_menu_shows_translated_labels_at_every_level(self):
		self.serve("ar")
		tab = self.menu_tab()

		self.assertEqual((tab["title"], tab["items"][0]["title"]), ("رجال", "قمصان"))

	def test_an_untranslated_menu_entry_falls_back_to_frappe_translation_then_the_source(self):
		frappe_translated = self.make_menu_entry("Frappe")
		untranslated = self.make_menu_entry("Plain")
		translation = frappe.get_doc(
			{
				"doctype": "Translation",
				"language": "ar",
				"source_text": frappe_translated.title,
				"translated_text": "من فرابيه",
			}
		).insert()
		self.addCleanup(frappe.delete_doc, "Translation", translation.name, force=True)

		self.serve("ar")
		titles = [item["title"] for item in self.menu_tab()["items"]]

		self.assertEqual(titles, ["قمصان", "من فرابيه", untranslated.title])

	def test_the_menu_editor_reads_the_untranslated_tree(self):
		self.serve("ar")
		get_storefront_menu()
		root = next(node for node in get_menu_tree(self.menu) if node["name"] == self.menu_tab_entry.name)

		self.assertEqual(root["label"], self.menu_tab_entry.title)

	def test_the_listing_sidebar_and_collection_seo_use_the_translation(self):
		self.serve("ar")
		self.assertIn("رجال", get_category_facets(self.tab.route_slug))

		context = frappe._dict(
			query="", collection=catalog.get_collection(self.tab.route_slug), listing={"total": 3}
		)
		add_seo(context)
		self.assertEqual(context.seo["title"], "ملابس الرجال")
		self.assertEqual(context.seo["description"], "تسوق ملابس الرجال")

	def test_deleting_a_category_deletes_its_translations(self):
		entry = self.entry.name
		frappe.delete_doc(CATEGORY, entry)

		self.assertFalse(
			frappe.db.exists("Content Translation", {"reference_doctype": CATEGORY, "reference_name": entry})
		)

	def test_queuing_a_merge_keeps_the_sources_translations(self):
		from frappe.model.rename_doc import update_document_title

		self.enterContext(patch.dict(frappe.conf, maintenance_mode=0, pause_scheduler=0, disable_scheduler=0))
		settings = getattr(frappe.local, "system_settings", None)
		self.addCleanup(setattr, frappe.local, "system_settings", settings)
		frappe.local.system_settings = frappe._dict(enable_scheduler=1)
		other = self.make_category("Queued source")
		register(CATEGORY, other.name, "title", "ar", "أخرى")
		with patch("frappe.model.document.Document.queue_action") as dispatch:
			update_document_title(
				doctype=CATEGORY, docname=other.name, name=self.entry.name, merge=True, enqueue=True
			)
		self.assertEqual(dispatch.call_args.args, ("rename",))
		self.assertTrue(frappe.db.exists(CATEGORY, other.name))
		self.assertEqual(
			frappe.db.get_value("Content Translation", {"reference_name": other.name}, "translated_value"),
			"أخرى",
		)

	def test_rolling_back_a_merge_restores_the_sources_translations(self):
		other = self.make_category("Rolled back source")
		register(CATEGORY, other.name, "title", "ar", "أخرى")
		frappe.db.savepoint("translation_merge")
		frappe.rename_doc(CATEGORY, other.name, self.entry.name, merge=True)
		frappe.db.rollback(save_point="translation_merge")
		self.assertTrue(frappe.db.exists(CATEGORY, other.name))
		self.assertEqual(
			frappe.db.get_value("Content Translation", {"reference_name": other.name}, "translated_value"),
			"أخرى",
		)

	def test_a_translation_requires_an_existing_source(self):
		with self.assertRaises(frappe.LinkValidationError):
			register(CATEGORY, "missing-translation-source", "title", "ar", "أخرى")

	def test_a_rejected_self_merge_keeps_its_translations(self):
		with self.assertRaises(frappe.ValidationError):
			frappe.rename_doc(CATEGORY, self.entry.name, self.entry.name, merge=True)
		self.assertEqual(
			frappe.db.get_value(
				"Content Translation", {"reference_name": self.entry.name}, "translated_value"
			),
			"قمصان",
		)

	def test_renaming_a_category_moves_its_translations(self):
		old = self.entry.name
		new = f"renamed-{frappe.generate_hash(length=10)}"
		frappe.rename_doc(CATEGORY, old, new)
		self.assertFalse(frappe.db.exists("Content Translation", {"reference_name": old}))
		self.assertEqual(
			frappe.db.get_value("Content Translation", {"reference_name": new}, "translated_value"),
			"قمصان",
		)

	def test_merging_a_category_keeps_the_targets_translations(self):
		other = self.make_category("Other", meta_description="Other text")
		register(CATEGORY, other.name, "title", "ar", "أخرى")
		register(CATEGORY, other.name, "meta_description", "ar", "قصة أخرى")

		frappe.rename_doc(CATEGORY, other.name, self.entry.name, merge=True)

		translations = frappe.get_all(
			"Content Translation",
			filters={"reference_doctype": CATEGORY, "reference_name": ("in", [other.name, self.entry.name])},
			fields=["reference_name", "reference_field", "translated_value"],
			as_list=True,
		)
		self.assertCountEqual(
			translations,
			[(self.entry.name, "title", "قمصان"), (self.entry.name, "meta_description", "قصة أخرى")],
		)

	def test_a_source_label_category_link_keeps_filtering_in_every_language(self):
		label = self.menu_tab_entry.title
		for language in ("en", "ar"):
			with self.subTest(language=language):
				self.serve(language)
				self.assertEqual(
					find_menu_root(get_storefront_menu(), label)["name"], self.menu_tab_entry.name
				)

				selected = {"category": label}
				self.assertEqual(apply_category_scope(selected)["name"], self.tab.name)
				self.assertEqual(selected["category"], label)
				self.assertTrue(get_category_facets(label))

	def test_a_translated_label_is_no_category_identifier(self):
		self.serve("ar")
		self.assertIsNone(find_menu_root(get_storefront_menu(), "رجال"))

	def test_a_category_without_a_description_has_an_empty_one(self):
		self.serve("ar")
		self.assertEqual(catalog.get_collection(self.make_category("Bare").route_slug)["description"], "")

	def test_a_meta_title_equal_to_the_collection_title_is_kept(self):
		self.serve("en")
		tab = self.make_category("Same")
		tab.db_set("meta_title", tab.title)

		self.assertEqual(self.collection_seo_title(tab), tab.title)

	def test_a_collection_without_a_meta_title_uses_the_title_template(self):
		self.serve("en")
		tab = self.make_category("Untitled")

		self.assertEqual(catalog.get_collection(tab.route_slug)["seo"]["custom_title"], False)
		self.assertTrue(self.collection_seo_title(tab).startswith(f"{tab.title} | "))

	def test_a_product_meta_title_equal_to_the_product_title_is_kept(self):
		context = frappe._dict(breadcrumb_links=[{"label": "Shoes"}])
		product = {
			"id": "SHOES",
			"handle": "shoes",
			"title": "Shoes",
			"color": None,
			"selected_variant_id": None,
			"vendor": None,
			"description_html": "",
			"images": [],
			"price": 10,
			"available": True,
			"currency": "USD",
			"rating": {"count": 0, "average": 0},
			"variants": [],
			"seo": catalog.get_seo("Shoes", "Shoes", None, 0),
		}
		details.add_seo(context, product)

		self.assertEqual(context.seo["title"], "Shoes")

	def collection_seo_title(self, category):
		context = frappe._dict(
			query="", collection=catalog.get_collection(category.route_slug), listing={"total": 1}
		)
		add_seo(context)
		return context.seo["title"]
