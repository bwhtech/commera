import frappe
from frappe.tests import IntegrationTestCase

from commera import seo
from commera.api.admin import menus
from commera.commera_ecommerce.doctype.commera_menu.commera_menu import FOOTER, create_entry
from commera.localization import (
	get_localization,
	get_translatable_fields,
	pin_localization,
	register,
	resolve,
)
from commera.localization.content import CURRENT, translate
from commera.sdk import shop
from commera.shop_data import get_header_data
from commera.tests import pick_test_menu
from commera.tests.test_content_translation import use_storefront_language
from commera.tests.test_localization import use_storefront_languages

SETTINGS = "Commera Settings"
MENU = "Commera Menu"
FOOTER_TEMPLATE = "templates/includes/footer.html"


class StoreFrameTestCase(IntegrationTestCase):
	"""A shop named in English and Arabic, with a footer menu of two columns."""

	def setUp(self):
		use_storefront_languages(self, "en", published=("en", "ar"))
		frappe.db.set_single_value(
			SETTINGS, {"store_name": "Linen House", "default_meta_description": "Shirts for summer"}
		)
		self.footer_menu = pick_test_menu(self, FOOTER)
		self.section = self.make_column("Help", [("Shipping", "/pages/shipping"), ("Linen care", "/returns")])
		self.other = self.make_column("About", [("Story", "/pages/story")])
		self.shipping, self.returns = self.section.links

		register(SETTINGS, SETTINGS, "store_name", "ar", "بيت الكتان")
		register(SETTINGS, SETTINGS, "default_meta_description", "ar", "قمصان للصيف")
		register(MENU, self.section.name, "title", "ar", "مساعدة")
		register(MENU, self.shipping.name, "title", "ar", "الشحن")

	def make_column(self, title, links):
		column = create_entry(self.footer_menu, f"{title} {frappe.generate_hash(length=8)}")
		column.links = [create_entry(column.name, label, "URL", url) for label, url in links]
		return column

	def get_link_names(self, column):
		return frappe.get_all(
			MENU, filters={"parent_commera_menu": column.name}, order_by="display_order asc", pluck="name"
		)

	def serve(self, language):
		use_storefront_language(self, language)

	def has_translations(self, doctype, name):
		return bool(
			frappe.db.exists("Content Translation", {"reference_doctype": doctype, "reference_name": name})
		)


class TestStoreFrameTranslation(StoreFrameTestCase):
	def test_the_registry_declares_the_footer_and_the_shop_details(self):
		self.assertEqual(get_translatable_fields(MENU), {"title"})
		self.assertEqual(get_translatable_fields(SETTINGS), {"store_name", "default_meta_description"})

	def test_a_single_and_a_menu_entry_are_keyed_by_their_own_names(self):
		arabic = resolve("/ar")[0]
		settings = translate(
			[{"name": SETTINGS, "store_name": "Linen House"}], ["store_name"], arabic, SETTINGS
		)
		link = translate([{"name": self.shipping.name, "title": "Shipping"}], ["title"], arabic, MENU)

		self.assertEqual(
			(settings[0]["store_name"].value, settings[0]["store_name"].status), ("بيت الكتان", CURRENT)
		)
		self.assertEqual((link[0]["title"].value, link[0]["title"].status), ("الشحن", CURRENT))

	def test_the_shop_returns_its_translated_name_description_and_footer(self):
		self.serve("ar")
		result = shop.get_shop()

		self.assertEqual((result["name"], result["description"]), ("بيت الكتان", "قمصان للصيف"))
		self.assertEqual(
			result["footer"][0],
			{
				"title": "مساعدة",
				"links": [
					{"title": "الشحن", "url": "/ar/pages/shipping"},
					{"title": "Linen care", "url": "/ar/returns"},
				],
			},
		)
		self.assertEqual(result["footer"][1]["title"], self.other.title)

	def test_the_footer_menu_returns_translated_titles_and_localized_links(self):
		self.serve("ar")
		section = shop.get_menu("footer")["items"][0]

		self.assertEqual(section["title"], "مساعدة")
		self.assertEqual(
			[(link["title"], link["target"]) for link in section["items"]],
			[("الشحن", "/ar/pages/shipping"), ("Linen care", "/ar/returns")],
		)

	def test_the_default_language_returns_the_source(self):
		self.serve("en")
		result = shop.get_shop()

		self.assertEqual((result["name"], result["description"]), ("Linen House", "Shirts for summer"))
		self.assertEqual(result["footer"][0]["title"], self.section.title)
		self.assertEqual(result["footer"][0]["links"][0]["title"], "Shipping")

	def test_the_header_shows_the_translated_store_name(self):
		self.serve("ar")
		frappe.local.commera_storefront_menu = None
		self.addCleanup(setattr, frappe.local, "commera_storefront_menu", None)

		self.assertEqual(get_header_data().store_name, "بيت الكتان")

	def test_a_pinned_localization_wins_over_the_request_until_the_block_ends(self):
		self.serve("en")
		with pin_localization(resolve("/ar")[0]):
			self.assertEqual(shop.get_shop()["name"], "بيت الكتان")
			self.assertEqual(shop.get_menu("footer")["items"][0]["title"], "مساعدة")

		self.assertEqual(get_localization().language.code, "en")
		self.assertEqual(shop.get_shop()["name"], "Linen House")

	def test_the_footer_template_renders_translations_escaped(self):
		register(MENU, self.returns.name, "title", "ar", "<b>الإرجاع</b>")
		html = frappe.render_template(FOOTER_TEMPLATE, {"localization": resolve("/ar")[0]})

		self.assertIn("مساعدة", html)
		self.assertIn("><bdi>الشحن</bdi></a>", html)
		self.assertIn("&lt;b&gt;الإرجاع&lt;/b&gt;", html)
		self.assertIn('href="/pages/shipping"', html)
		self.assertIn("بيت الكتان", html)

	def test_a_moved_link_keeps_its_translation(self):
		menus.move_node(self.shipping.name, self.other.name, 0)
		self.serve("ar")

		self.assertEqual(self.get_link_names(self.other)[0], self.shipping.name)
		self.assertEqual(
			[link["title"] for link in shop.get_shop()["footer"][1]["links"]], ["الشحن", "Story"]
		)

	def test_a_link_moved_within_its_section_keeps_its_row_and_translation(self):
		menus.move_node(self.shipping.name, self.section.name, 1)

		self.assertEqual(self.get_link_names(self.section), [self.returns.name, self.shipping.name])
		self.assertTrue(self.has_translations(MENU, self.shipping.name))

	def test_deleting_a_section_deletes_its_and_its_links_translations(self):
		menus.delete_node(self.section.name)

		self.assertFalse(self.has_translations(MENU, self.section.name))
		self.assertFalse(self.has_translations(MENU, self.shipping.name))


class TestRemovedFooterLinkTranslations(StoreFrameTestCase):
	def setUp(self):
		super().setUp()
		register(MENU, self.returns.name, "title", "ar", "العناية بالكتان")

	def test_deleting_a_link_in_the_editor_deletes_only_its_translations(self):
		menus.delete_node(self.shipping.name)

		self.assertFalse(self.has_translations(MENU, self.shipping.name))
		self.assertTrue(self.has_translations(MENU, self.returns.name))
		self.assertTrue(self.has_translations(MENU, self.section.name))

	def test_a_moved_then_deleted_link_leaves_no_translations(self):
		menus.move_node(self.shipping.name, self.other.name, 0)
		self.assertTrue(self.has_translations(MENU, self.shipping.name))

		menus.delete_node(self.shipping.name)

		self.assertFalse(self.has_translations(MENU, self.shipping.name))
		self.assertTrue(self.has_translations(MENU, self.returns.name))


class TestStoreFrameSeo(StoreFrameTestCase):
	def setUp(self):
		super().setUp()
		frappe.db.set_single_value(SETTINGS, "seo_title_template", "{title} | {store}")
		frappe.clear_document_cache(SETTINGS, SETTINGS)

	def test_titles_and_json_ld_carry_the_translated_store_name(self):
		self.serve("ar")

		self.assertEqual(seo.apply_title_template("قمصان"), "قمصان | بيت الكتان")
		self.assertEqual(seo.default_seo()["title"], "بيت الكتان")
		self.assertEqual(seo.default_seo()["description"], "قمصان للصيف")
		self.assertEqual([entry["name"] for entry in seo.org_website_json_ld()], ["بيت الكتان"] * 2)

	def test_og_site_name_is_the_translated_store_name(self):
		self.serve("ar")
		html = frappe.render_template(
			'{% from "templates/macros/seo.html" import seo_meta %}{{ seo_meta(seo) }}', {"seo": {}}
		)

		self.assertIn('<meta property="og:site_name" content="بيت الكتان">', html)

	def test_the_default_language_keeps_the_source_store_name(self):
		self.serve("en")

		self.assertEqual(seo.apply_title_template("Shirts"), "Shirts | Linen House")
		self.assertEqual(seo.default_seo()["description"], "Shirts for summer")


class TestStoreFrameTranslationExchange(StoreFrameTestCase):
	def test_the_csv_carries_the_shop_and_footer_and_round_trips(self):
		import csv
		import io

		from commera.localization import exchange

		content = exchange.export_csv("ar")
		rows = list(csv.DictReader(io.StringIO(content)))
		translated = {(row["Identification"], row["Field"]): row["Translated content"] for row in rows}

		self.assertEqual(translated[(SETTINGS, "store_name")], "بيت الكتان")
		self.assertEqual(translated[(self.section.name, "title")], "مساعدة")
		self.assertEqual(translated[(self.shipping.name, "title")], "الشحن")
		report = exchange.import_csv(content, "ar")
		self.assertEqual((report.updated, report.errors), (0, []))
