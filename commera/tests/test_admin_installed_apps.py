import erpnext
import frappe
from frappe.core.doctype.user_permission.test_user_permission import create_user
from frappe.tests import IntegrationTestCase

from commera.api.admin.settings import get_installed_apps

SHOPPER = "installed-apps-shopper@example.com"


class TestAdminInstalledApps(IntegrationTestCase):
	def test_lists_every_other_app_on_the_site(self):
		apps = {app["name"]: app for app in get_installed_apps()}

		self.assertEqual({*apps, "commera"}, set(frappe.get_installed_apps(_ensure_on_bench=True)))
		self.assertEqual(apps["frappe"]["title"], "Frappe Framework")
		self.assertEqual(apps["erpnext"]["version"], erpnext.__version__)
		self.assertTrue(apps["erpnext"]["logo"])

	def test_apps_are_sorted_by_name(self):
		titles = [app["title"].casefold() for app in get_installed_apps()]
		self.assertEqual(titles, sorted(titles))

	def test_a_shopper_cannot_read_the_list(self):
		create_user(SHOPPER, "Customer")
		with self.set_user(SHOPPER), self.assertRaises(frappe.PermissionError):
			get_installed_apps()
