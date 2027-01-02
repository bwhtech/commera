from unittest.mock import patch

import frappe
from frappe.core.doctype.user_permission.test_user_permission import create_user
from frappe.tests import IntegrationTestCase

from commera.platform.roles import COMMERA_ADMIN
from commera.www import commera as dashboard

SETTINGS_DOCTYPE = "Commera Settings"
ADMIN_WITHOUT_FLOW = "dashboard-boot-no-flow@example.com"
ADMIN_WITHOUT_PUBLISH = "dashboard-boot-no-publish@example.com"


class TestDashboardBoot(IntegrationTestCase):
	def get_boot(self, user: str = "Administrator") -> frappe._dict:
		with self.set_user(user), patch.object(frappe.db, "commit"):
			return dashboard.get_boot()

	def test_boot_carries_the_store_category(self):
		frappe.db.set_single_value(SETTINGS_DOCTYPE, "store_category", "Food")
		self.assertEqual(self.get_boot().store_category, "Food")

	def test_a_store_without_a_category_boots_with_an_empty_one(self):
		frappe.db.set_single_value(SETTINGS_DOCTYPE, "store_category", None)
		self.assertEqual(self.get_boot().store_category, "")

	def test_boot_carries_the_store_name_for_the_sidebar(self):
		frappe.db.set_single_value(SETTINGS_DOCTYPE, "store_name", "Boot Test Store")
		self.assertEqual(self.get_boot().store_name, "Boot Test Store")

	def test_a_store_without_a_name_boots_with_an_empty_one(self):
		frappe.db.set_single_value(SETTINGS_DOCTYPE, "store_name", None)
		self.assertEqual(self.get_boot().store_name, "")

	def test_a_system_manager_boots_able_to_publish(self):
		self.assertTrue(self.get_boot().can_publish)

	def test_a_commera_admin_who_is_not_a_system_manager_boots_unable_to_publish(self):
		create_user(ADMIN_WITHOUT_PUBLISH, COMMERA_ADMIN)
		self.assertFalse(self.get_boot(ADMIN_WITHOUT_PUBLISH).can_publish)

	def test_boot_names_the_signed_in_user(self):
		self.assertEqual(self.get_boot().user, "Administrator")

	def test_a_user_who_may_read_flow_sessions_can_use_flow(self):
		self.assertTrue(self.get_boot().can_use_flow)

	def test_a_user_who_may_not_read_flow_sessions_cannot_use_flow(self):
		create_user(ADMIN_WITHOUT_FLOW, COMMERA_ADMIN)
		self.assertFalse(self.get_boot(ADMIN_WITHOUT_FLOW).can_use_flow)

	def test_a_site_without_flow_cannot_use_flow(self):
		exists = frappe.db.exists

		def flow_not_installed(doctype, name=None, *args, **kwargs):
			if (doctype, name) == ("DocType", "Flow Session"):
				return None
			return exists(doctype, name, *args, **kwargs)

		with patch.object(frappe.db, "exists", side_effect=flow_not_installed):
			self.assertFalse(self.get_boot().can_use_flow)
