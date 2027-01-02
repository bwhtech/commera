# Copyright (c) 2026, company@bwhstudios.com and Contributors
# See license.txt

from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

import frappe
from frappe.core.api.user_invitation import _accept_invitation
from frappe.core.doctype.user.user import User
from frappe.tests import IntegrationTestCase
from frappe.utils import add_to_date, get_user_by_email, now_datetime
from frappe.utils.password import check_password

from commera.api import store_invite
from commera.api.admin import users as users_api
from commera.platform.roles import COMMERA_ADMIN, add_commera_roles
from commera.www import commera_join

PASSWORD = "Terracotta-Lamp-47"


class TestStoreInvite(IntegrationTestCase):
	def setUp(self):
		self.addCleanup(frappe.db.rollback)
		add_commera_roles()
		self.enterContext(patch.object(users_api.EmailAccount, "find_outgoing", return_value={"default": 1}))
		self.send_mail = self.enterContext(patch("frappe.sendmail"))
		self.login_as = self.enterContext(patch.object(frappe.local, "login_manager", create=True)).login_as
		self.email = f"join-{frappe.generate_hash(length=8)}@example.com"
		users_api.add_users([self.email])
		self.invitation = frappe.get_doc("User Invitation", {"email": self.email})
		self.key = self.get_mailed_key()
		self.enterContext(self.set_user("Guest"))

	def get_mailed_key(self) -> str:
		link = urlparse(self.send_mail.call_args.kwargs["args"]["invite_url"])
		self.assertEqual(link.path, "/commera/join")
		return parse_qs(link.query)["key"][0]

	def open_page(self, key: str) -> frappe._dict:
		context = frappe._dict()
		with patch.dict(frappe.form_dict, {"key": key}):
			commera_join.get_context(context)
		return context

	def create_account(self) -> str:
		user = frappe.get_doc(
			{"doctype": "User", "email": self.email, "first_name": "Join", "send_welcome_email": 0}
		)
		return user.insert(ignore_permissions=True).name

	def test_opening_the_page_never_uses_the_invite_up(self):
		for _ in range(3):
			context = self.open_page(self.key)
		self.assertEqual(context.invite["email"], self.email)
		self.assertTrue(context.needs_name)
		self.assertTrue(context.needs_password)
		self.assertEqual(self.invitation.reload().status, "Pending")
		self.assertIsNone(get_user_by_email(self.email))
		self.assertCountEqual(
			frappe.allowed_http_methods_for_whitelisted_func[store_invite.join_store], ["POST"]
		)

	def test_joining_sets_the_password_and_logs_in(self):
		result = store_invite.join_store(self.key, PASSWORD, " Meera  Nair ")

		self.assertEqual(result["redirect_to"], "/commera")
		user = get_user_by_email(self.email)
		self.assertEqual(
			frappe.db.get_value("User", user, ["first_name", "last_name"], as_dict=True),
			{"first_name": "Meera", "last_name": "Nair"},
		)
		self.assertEqual(check_password(user, PASSWORD), user)
		self.login_as.assert_called_once_with(user)
		self.assertIn(COMMERA_ADMIN, frappe.get_roles(user))
		self.assertIsNone(self.open_page(self.key).invite)
		with self.assertRaisesRegex(frappe.ValidationError, "no longer works"):
			store_invite.join_store(self.key, PASSWORD, "Meera Nair")

	def test_a_new_person_must_give_a_name_and_a_password(self):
		with self.assertRaisesRegex(frappe.ValidationError, "Choose a password"):
			store_invite.join_store(self.key, full_name="Meera")
		with self.assertRaisesRegex(frappe.ValidationError, "Enter your name"):
			store_invite.join_store(self.key, PASSWORD, " ")
		self.assertEqual(self.invitation.reload().status, "Pending")

	def test_an_existing_account_must_log_in_first(self):
		user = self.create_account()

		self.assertTrue(self.open_page(self.key).needs_login)
		with self.assertRaises(frappe.PermissionError):
			store_invite.join_store(self.key, PASSWORD)
		self.login_as.assert_not_called()

		with self.set_user(user), patch.object(User, "_reset_password") as reset_password:
			page = self.open_page(self.key)
			self.assertFalse(page.needs_login)
			self.assertFalse(page.needs_name)
			store_invite.join_store(self.key, PASSWORD)
		reset_password.assert_not_called()
		self.login_as.assert_called_once_with(user)
		self.assertIn(COMMERA_ADMIN, frappe.get_roles(user))

	def test_cancelled_and_unknown_links_are_explained(self):
		self.invitation.db_set("status", "Cancelled")
		for key in (self.key, "unknown", ""):
			self.assertIsNone(self.open_page(key).invite)

	def test_other_apps_invites_are_not_accepted_here(self):
		self.invitation.db_set("app_name", "frappe")
		self.assertIsNone(store_invite.get_pending_invitation(self.key))

	def assert_link_is_closed(self):
		self.assertIsNone(self.open_page(self.key).invite)
		with self.assertRaisesRegex(frappe.ValidationError, "no longer works"):
			store_invite.join_store(self.key, PASSWORD, "Meera Nair")
		with self.assertRaisesRegex(frappe.ValidationError, "no longer works"):
			_accept_invitation(self.key, in_test=True)
		self.assertIsNone(get_user_by_email(self.email))

	def test_a_link_closes_when_its_days_run_out(self):
		self.invitation.db_set("creation", add_to_date(now_datetime(), days=-3, minutes=5))
		self.assertEqual(self.open_page(self.key).invite["email"], self.email)

		self.invitation.db_set("creation", add_to_date(now_datetime(), days=-3, minutes=-5))

		self.assert_link_is_closed()

	def test_a_link_closes_when_the_person_who_sent_it_is_no_longer_an_admin(self):
		sender = frappe.get_doc(
			{
				"doctype": "User",
				"email": f"sender-{frappe.generate_hash(length=8)}@example.com",
				"first_name": "Sender",
				"send_welcome_email": 0,
				"roles": [{"role": COMMERA_ADMIN}],
			}
		).insert(ignore_permissions=True)
		self.invitation.db_set("invited_by", sender.name)
		self.assertEqual(self.open_page(self.key).invite["email"], self.email)

		frappe.db.set_value("User", sender.name, "enabled", 0)

		self.assert_link_is_closed()

	def test_joining_waits_for_the_second_factor(self):
		frappe.db.set_single_value("System Settings", "enable_two_factor_auth", 1)
		frappe.db.set_value("Role", COMMERA_ADMIN, "two_factor_auth", 1)
		self.addCleanup(frappe.clear_cache)
		frappe.clear_cache()

		result = store_invite.join_store(self.key, PASSWORD, "Meera Nair")

		self.assertEqual(result["redirect_to"], store_invite.LOGIN_PATH)
		self.login_as.assert_not_called()
