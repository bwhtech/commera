# Copyright (c) 2026, company@bwhstudios.com and Contributors
# See license.txt

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils.password import check_password, update_password

from commera.api.admin import settings
from commera.platform.roles import COMMERA_USER, add_commera_roles

PASSWORD = "Terracotta-Lamp-47"
NEW_PASSWORD = "Copper-Kettle-Moon-81"


class TestAdminProfile(IntegrationTestCase):
	def setUp(self):
		self.addCleanup(frappe.db.rollback)
		add_commera_roles()
		self.user = self.make_user([COMMERA_USER])
		update_password(self.user, PASSWORD)
		self.enterContext(self.set_user(self.user))

	def make_user(self, roles: list[str]) -> str:
		user = frappe.get_doc(
			{
				"doctype": "User",
				"email": f"profile-{frappe.generate_hash(length=8)}@example.com",
				"first_name": "Meera",
				"send_welcome_email": 0,
				"roles": [{"role": role} for role in roles],
			}
		)
		return user.insert(ignore_permissions=True).name

	def test_limited_staff_edit_only_the_field_they_send(self):
		settings.save_profile(last_name=" Nair ")
		profile = settings.save_profile(user_image="/files/meera.png")

		self.assertEqual(
			(profile["first_name"], profile["last_name"], profile["user_image"]),
			("Meera", "Nair", "/files/meera.png"),
		)
		self.assertEqual(settings.save_profile(user_image="")["user_image"], "")

	def test_changing_the_password_keeps_only_this_session(self):
		self.assertEqual(settings.get_profile()["password_action"], "change")
		with patch("frappe.sessions.clear_sessions") as clear_sessions:
			settings.change_password(NEW_PASSWORD, PASSWORD)

		self.assertEqual(check_password(self.user, NEW_PASSWORD), self.user)
		clear_sessions.assert_called_once_with(user=self.user, keep_current=True, force=True)

	def test_a_wrong_or_missing_current_password_changes_nothing(self):
		for current_password in ("not-it", "", None):
			with self.assertRaisesRegex(frappe.ValidationError, "current password is not right"):
				settings.change_password(NEW_PASSWORD, current_password)
		self.assertEqual(check_password(self.user, PASSWORD), self.user)

	def test_the_same_password_is_refused(self):
		with self.assertRaisesRegex(frappe.ValidationError, "not using now"):
			settings.change_password(PASSWORD, PASSWORD)

	def test_the_password_policy_of_the_site_applies(self):
		policy = {"enable_password_policy": 1, "minimum_password_score": 2}
		with self.change_settings("System Settings", policy), patch.object(frappe, "in_test", False):
			with self.assertRaises(frappe.ValidationError):
				settings.change_password("password", PASSWORD)

	def test_someone_without_a_password_sets_a_first_one(self):
		frappe.db.delete("__Auth", {"doctype": "User", "name": self.user, "fieldname": "password"})
		self.assertEqual(settings.get_profile()["password_action"], "set")

		settings.change_password(NEW_PASSWORD)

		self.assertEqual(settings.get_profile()["password_action"], "change")

	def test_people_outside_the_dashboard_are_refused(self):
		with self.set_user(self.make_user([])), self.assertRaises(frappe.PermissionError):
			settings.change_password(NEW_PASSWORD, PASSWORD)
