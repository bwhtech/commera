import frappe
from frappe.tests import IntegrationTestCase

from commera.patches import move_summer_theme_settings_to_home_layout as patch

HOME_LAYOUT = {"theme": patch.THEME, "page": "index"}
HEADLINE_FIELDS = (
	"hero_caption_label",
	"hero_caption",
	"categories_title",
	"categories_description",
	"products_title",
	"deals_title",
	"deals_link_label",
	"deals_url",
	"offers_title",
	"featured_title",
)


class TestMoveSummerThemeSettings(IntegrationTestCase):
	def setUp(self):
		self.addCleanup(frappe.db.rollback)
		if not frappe.db.exists("Shop Theme", patch.THEME):
			self.skipTest("Summer Theme is not installed")
		frappe.db.delete("Theme Layout", HOME_LAYOUT)

	def test_headline_copy_saved_before_the_fields_left_the_doctype_moves_to_the_home_layout(self):
		frappe.db.delete("Singles", {"doctype": patch.SETTINGS_DOCTYPE, "field": ["in", HEADLINE_FIELDS]})
		frappe.db.set_single_value(patch.SETTINGS_DOCTYPE, "hero_caption", "ZZ Old Caption")
		frappe.db.set_single_value(patch.SETTINGS_DOCTYPE, "deals_title", "ZZ Old Deals")

		patch.execute()

		layout = frappe.parse_json(frappe.db.get_value("Theme Layout", HOME_LAYOUT, "published_layout"))
		settings_by_type = {section["type"]: section["settings"] for section in layout["sections"]}
		self.assertEqual(settings_by_type["hero_slider"]["caption"], "ZZ Old Caption")
		self.assertEqual(settings_by_type["deals"]["title"], "ZZ Old Deals")
