from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from commera.www import commera as dashboard

SETTINGS_DOCTYPE = "Commera Settings"


class TestDashboardBoot(IntegrationTestCase):
	def get_boot(self) -> frappe._dict:
		with self.set_user("Administrator"), patch.object(frappe.db, "commit"):
			return dashboard.get_boot()

	def test_boot_carries_the_store_category(self):
		frappe.db.set_single_value(SETTINGS_DOCTYPE, "store_category", "Food")
		self.assertEqual(self.get_boot().store_category, "Food")

	def test_a_store_without_a_category_boots_with_an_empty_one(self):
		frappe.db.set_single_value(SETTINGS_DOCTYPE, "store_category", None)
		self.assertEqual(self.get_boot().store_category, "")

	def test_boot_names_the_signed_in_user(self):
		self.assertEqual(self.get_boot().user, "Administrator")
