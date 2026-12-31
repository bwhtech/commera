from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from commera.patches.rename_plugin_user_email import OLD_PLUGINS_USER, execute
from commera.plugins.user import PLUGINS_USER, add_plugin_user


class TestRenamePluginUserEmail(IntegrationTestCase):
	def setUp(self):
		for user in (PLUGINS_USER, OLD_PLUGINS_USER):
			frappe.delete_doc("User", user, ignore_permissions=True, force=True, ignore_missing=True)

	def tearDown(self):
		frappe.db.rollback()

	def test_the_existing_user_is_renamed_and_not_duplicated(self):
		with patch("commera.plugins.user.PLUGINS_USER", OLD_PLUGINS_USER):
			add_plugin_user()
		roles = set(frappe.get_roles(OLD_PLUGINS_USER))

		execute()
		add_plugin_user()
		execute()

		self.assertFalse(frappe.db.exists("User", OLD_PLUGINS_USER))
		self.assertEqual(
			frappe.get_all("User", {"first_name": "Commera Plugins"}, ["name", "email", "enabled"]),
			[{"name": PLUGINS_USER, "email": PLUGINS_USER, "enabled": 1}],
		)
		self.assertIn("Accounts Manager", roles)
		self.assertEqual(set(frappe.get_roles(PLUGINS_USER)), roles)

	def test_a_store_without_the_user_is_left_alone(self):
		execute()

		self.assertFalse(frappe.db.exists("User", PLUGINS_USER))
