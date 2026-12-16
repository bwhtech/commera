import frappe
from frappe.tests import IntegrationTestCase

from commera.patches import keep_existing_store_homepages
from commera.shop_themes.doctype.shop_theme.shop_theme import build_theme_context, clear_theme_cache
from commera.shop_themes.sections import find_image_url, get_page_layout, validate_layout

THEME = "Commera Standard"
CHILD_THEME = "ZZ Standard Child"
OLD_PHOTO = "images/banner-banner-media2.webp"


class TestKeepExistingStoreHomepages(IntegrationTestCase):
	def setUp(self):
		self.addCleanup(clear_theme_cache)
		self.addCleanup(frappe.db.rollback)
		frappe.db.delete("Theme Layout", {"theme": THEME})

	def insert_layout(self, published_layout=None, draft_layout=None, theme=THEME, page="index"):
		frappe.get_doc(
			doctype="Theme Layout",
			name=f"{theme}-{page}",
			theme=theme,
			page=page,
			draft_layout=frappe.as_json(draft_layout) if draft_layout else None,
			published_layout=frappe.as_json(published_layout) if published_layout else None,
		).db_insert()

	def get_sections(self, theme=THEME, page="index"):
		layout = get_page_layout(build_theme_context(theme), page)
		return {section["id"]: section for section in layout["sections"]}

	def test_a_store_that_never_saved_its_homepage_keeps_the_old_one(self):
		self.assertIn("products", self.get_sections())

		keep_existing_store_homepages.execute()

		sections = self.get_sections()
		self.assertEqual(list(sections), ["hero", "new-arrivals", "collections", "our-process", "newsletter"])
		self.assertEqual(sections["hero"]["settings"]["heading"], "Clothes made to be lived in.")
		theme_context = build_theme_context(THEME)
		for slide in sections["hero"]["blocks"]:
			self.assertTrue(find_image_url(theme_context, slide["settings"]["image"]))
		# The theme editor must still be able to save it.
		frappe.get_doc("Theme Layout", f"{THEME}-index").save()

	def test_a_saved_homepage_keeps_its_edits_and_the_text_it_never_set(self):
		hero = {
			"id": "hero",
			"type": "hero",
			"settings": {"heading": "Our shop", "badge": ""},
			"blocks": [{"id": "s", "type": "slide", "settings": {"image": OLD_PHOTO}}],
		}
		self.insert_layout(published_layout={"sections": [hero]}, draft_layout={"sections": [hero]})

		keep_existing_store_homepages.execute()

		row = frappe.get_doc("Theme Layout", f"{THEME}-index")
		for fieldname in ("draft_layout", "published_layout"):
			layout = frappe.parse_json(row.get(fieldname))
			(section,) = layout["sections"]
			self.assertEqual(section["settings"]["heading"], "Our shop")
			self.assertEqual(section["settings"]["badge"], "")
			self.assertEqual(section["settings"]["primary_label"], "Shop the edit")
			validate_layout(build_theme_context(THEME), layout, "index")

	def test_an_unpublished_draft_does_not_go_live(self):
		draft = {"sections": [{"id": "draft", "type": "newsletter", "settings": {}, "blocks": []}]}
		self.insert_layout(draft_layout=draft)

		keep_existing_store_homepages.execute()

		self.assertIn("hero", self.get_sections())
		saved_draft = frappe.parse_json(frappe.db.get_value("Theme Layout", f"{THEME}-index", "draft_layout"))
		self.assertEqual([section["id"] for section in saved_draft["sections"]], ["draft"])

	def test_translations_of_the_default_homepage_are_kept(self):
		self.insert_layout(published_layout={"translations": {"hero": {"heading": {"ar": "ملابس"}}}})

		keep_existing_store_homepages.execute()

		heading = self.get_sections()["hero"]["settings"]["heading"]
		self.assertEqual(heading["ar"], "ملابس")
		self.assertIn("Clothes made to be lived in.", heading.values())

	def test_a_saved_footer_and_a_child_theme_keep_their_text(self):
		frappe.get_doc(
			doctype="Shop Theme",
			name=CHILD_THEME,
			theme_name=CHILD_THEME,
			theme_type="Sections",
			parent_theme=THEME,
		).db_insert()
		newsletter = {"id": "n", "type": "newsletter", "settings": {}, "blocks": []}
		self.insert_layout(published_layout={"sections": [newsletter]}, page="footer_group")
		self.insert_layout(published_layout={"sections": [newsletter]}, theme=CHILD_THEME)

		keep_existing_store_homepages.execute()

		for theme, page in ((THEME, "footer_group"), (CHILD_THEME, "index")):
			with self.subTest(theme=theme):
				settings = self.get_sections(theme, page)["n"]["settings"]
				self.assertEqual(settings["heading"], "Letters from the studio")

	def test_a_second_run_changes_nothing(self):
		keep_existing_store_homepages.execute()
		first = frappe.db.get_value("Theme Layout", f"{THEME}-index", ["published_layout", "modified"])
		keep_existing_store_homepages.execute()
		self.assertEqual(
			first, frappe.db.get_value("Theme Layout", f"{THEME}-index", ["published_layout", "modified"])
		)
