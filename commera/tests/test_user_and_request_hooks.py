# Copyright (c) 2026, company@bwhstudios.com and Contributors
# See license.txt

import frappe
from frappe.tests import IntegrationTestCase

from commera.customers.sign_in import SHOPPER_ROLE, create_shopper_user


class TestRequestHooks(IntegrationTestCase):
	def test_every_after_request_hook_is_registered(self):
		hooks = frappe.get_hooks("after_request", app_name="commera")

		self.assertIn("commera.search.engine_cache.close_search_engine", hooks)
		self.assertIn("commera.discovery.markdown_pages.negotiation.add_alternate_link", hooks)


class TestNewUsers(IntegrationTestCase):
	def setUp(self):
		self.email = f"zz-new-user-{frappe.generate_hash(length=8)}@example.com"
		self.addCleanup(frappe.db.rollback)

	def get_roles(self, user: str) -> set[str]:
		return set(frappe.get_all("Has Role", filters={"parent": user, "parenttype": "User"}, pluck="role"))

	def test_a_desk_user_keeps_the_welcome_email_and_gets_no_shopper_role(self):
		user = frappe.get_doc(
			{
				"doctype": "User",
				"email": self.email,
				"first_name": "Zz Staff",
				"user_type": "System User",
				"roles": [{"role": "Stock User"}],
			}
		)
		user.flags.no_welcome_mail = True
		user.insert(ignore_permissions=True)

		self.assertEqual(frappe.db.get_value("User", user.name, "send_welcome_email"), 1)
		self.assertNotIn(SHOPPER_ROLE, self.get_roles(user.name))

	def test_a_shopper_gets_the_shopper_role_and_no_welcome_email(self):
		user = create_shopper_user(self.email, "Zz Shopper")

		self.assertEqual(frappe.db.get_value("User", user, "send_welcome_email"), 0)
		self.assertIn(SHOPPER_ROLE, self.get_roles(user))
		self.assertEqual(frappe.db.get_value("User", user, "user_type"), "Website User")
