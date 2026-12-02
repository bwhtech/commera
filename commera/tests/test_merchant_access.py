import frappe
from frappe.core.doctype.user_permission.test_user_permission import create_user
from frappe.tests import IntegrationTestCase

from commera.api.admin.analytics import get_inventory_report, get_revenue_report, get_storefront_report
from commera.api.admin.theme import activate_theme, get_editor_data
from commera.api.admin.theme_layout import get_editor
from commera.roles import COMMERA_ADMIN
from commera.www import theme_editor_preview

MERCHANT = "access-merchant@example.com"
SUMMER_THEME = "Summer Theme"


class TestMerchantAccess(IntegrationTestCase):
	def setUp(self):
		self.addCleanup(frappe.db.rollback)
		self.addCleanup(frappe.set_user, "Administrator")
		create_user(MERCHANT, COMMERA_ADMIN)

	def test_a_merchant_reads_the_analytics_reports(self):
		frappe.set_user(MERCHANT)

		self.assertIn("months", get_revenue_report())
		self.assertTrue(get_inventory_report())
		self.assertTrue(get_storefront_report())

	def test_a_merchant_opens_the_live_themes_settings_and_editor(self):
		activate_theme(SUMMER_THEME)
		frappe.set_user(MERCHANT)

		self.assertEqual(get_editor_data()["settings"]["doctype"], "Summer Theme Settings")
		self.assertTrue(get_editor(SUMMER_THEME, "index"))
		frappe.local.form_dict = frappe._dict(lang="en", theme=SUMMER_THEME)
		context = frappe._dict()
		theme_editor_preview.get_context(context)
		self.assertIn("theme-summer", context.rendered_html)
