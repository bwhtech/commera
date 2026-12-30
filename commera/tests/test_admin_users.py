# Copyright (c) 2026, company@bwhstudios.com and Contributors
# See license.txt

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import get_url
from frappe.utils.jinja import get_email_from_template

from commera.api.admin import users as users_api
from commera.doc_events.user_invitation import get_invite_brand
from commera.events.plugin_events import PLUGINS_USER
from commera.platform.roles import COMMERA_ADMIN, COMMERA_USER, add_commera_roles
from commera.storefront.branding import BUNDLED_EMAIL_LOGO


class TestAdminUsers(IntegrationTestCase):
	def setUp(self):
		self.addCleanup(frappe.db.rollback)
		add_commera_roles()
		self.admin = self.create_user(COMMERA_ADMIN)
		email_account = patch.object(users_api.EmailAccount, "find_outgoing", return_value={"default": 1})
		self.find_outgoing = email_account.start()
		self.addCleanup(email_account.stop)
		send_mail = patch("frappe.sendmail")
		self.send_mail = send_mail.start()
		self.addCleanup(send_mail.stop)

	def create_user(self, *roles, **values) -> str:
		return (
			frappe.get_doc(
				{
					"doctype": "User",
					"email": f"team-{frappe.generate_hash(length=8)}@example.com",
					"first_name": "Team",
					"send_welcome_email": 0,
					"roles": [{"role": role} for role in roles],
					**values,
				}
			)
			.insert(ignore_permissions=True)
			.name
		)

	def has_access(self, user: str) -> bool:
		return user in {member["name"] for member in users_api.get_members()}

	def test_lists_dashboard_people_only(self):
		manager = self.create_user("System Manager", COMMERA_ADMIN)
		customer = self.create_user()
		disabled = self.create_user(COMMERA_USER, enabled=0)
		with self.set_user(self.admin):
			members = {row["name"]: row["is_system_manager"] for row in users_api.get_users()["members"]}
		self.assertTrue(members[manager])
		self.assertFalse(members[self.admin])
		for hidden in (customer, disabled, "Administrator", PLUGINS_USER):
			self.assertNotIn(hidden, members)

	def test_commera_user_is_refused(self):
		with self.set_user(self.create_user(COMMERA_USER)):
			for method, arguments in (
				(users_api.get_users, {}),
				(users_api.add_users, {"emails": []}),
				(users_api.remove_users, {"users": [self.admin]}),
				(users_api.resend_invite, {"name": "x"}),
				(users_api.retract_invite, {"name": "x"}),
			):
				self.assertRaises(frappe.PermissionError, method, **arguments)

	def test_existing_account_joins_and_stranger_is_invited(self):
		customer = self.create_user()
		stranger = f"new-{frappe.generate_hash(length=8)}@example.com"
		with self.set_user(self.admin):
			outcomes = users_api.add_users([stranger, customer])
			invites = users_api.get_users()["invites"]
		self.assertEqual(
			{outcome["email"]: outcome["status"] for outcome in outcomes},
			{customer: "added", stranger: "invited"},
		)
		self.assertIn(COMMERA_ADMIN, frappe.get_roles(customer))
		self.assertIn(stranger, {row["email"] for row in invites})
		self.assertEqual(self.send_mail.call_args.kwargs["recipients"], stranger)

	def test_removed_person_can_be_added_again(self):
		email = f"back-{frappe.generate_hash(length=8)}@example.com"
		with self.set_user(self.admin):
			users_api.add_users([email])
		invitation = frappe.get_doc("User Invitation", {"email": email})
		invitation.accept(ignore_permissions=True)
		self.assertIn(COMMERA_ADMIN, frappe.get_roles(invitation.user))
		with self.set_user(self.admin):
			users_api.remove_users([invitation.user])
			self.assertFalse(self.has_access(invitation.user))
			outcomes = users_api.add_users([email])
		self.assertEqual(outcomes[0]["status"], "added")
		self.assertTrue(self.has_access(invitation.user))

	def test_no_email_account_refuses_before_adding_anyone(self):
		self.find_outgoing.return_value = None
		customer = self.create_user()
		with self.set_user(self.admin):
			self.assertRaisesRegex(
				frappe.ValidationError,
				"outgoing email account",
				users_api.add_users,
				[customer, "x@example.com"],
			)
		self.assertFalse(self.has_access(customer))

	def test_adding_a_limited_user_gives_full_access(self):
		member = self.create_user(COMMERA_USER, "Accounts User")
		with self.set_user(self.admin):
			email = frappe.db.get_value("User", member, "email")
			self.assertEqual(users_api.add_users([email])[0]["status"], "added")
			self.assertEqual(users_api.add_users([email])[0]["status"], "already_added")
		roles = {row.role for row in frappe.get_doc("User", member).roles}
		self.assertTrue({COMMERA_ADMIN, "Accounts User"} <= roles)
		self.assertNotIn(COMMERA_USER, roles)

	def test_self_and_system_manager_are_protected(self):
		member = self.create_user(COMMERA_USER)
		manager = self.create_user("System Manager")
		outsider = self.create_user("Accounts User")
		with self.set_user(self.admin):
			for protected in (self.admin, manager, outsider):
				self.assertRaises(frappe.PermissionError, users_api.remove_users, [member, protected])
		self.assertTrue(self.has_access(member))

	def test_retracted_invite_leaves_the_list(self):
		email = f"gone-{frappe.generate_hash(length=8)}@example.com"
		with self.set_user(self.admin):
			users_api.add_users([email])
			invite = next(row for row in users_api.get_users()["invites"] if row["email"] == email)
			users_api.resend_invite(invite["name"])
			users_api.retract_invite(invite["name"])
			self.assertNotIn(email, {row["email"] for row in users_api.get_users()["invites"]})

	def test_invite_email_is_the_stores_own(self):
		email = f"mail-{frappe.generate_hash(length=8)}@example.com"
		with self.set_user(self.admin):
			users_api.add_users([email])
			sent = self.send_mail.call_args.kwargs
			self.assertEqual(sent["template"], "commera_user_invite")
			html = get_email_from_template(sent["template"], sent["args"])[0]
			self.assertIn(sent["args"]["invite_url"], html)

			invitation = frappe.get_doc("User Invitation", {"email": email})
			users_api.retract_invite(invitation.name)
		self.assertEqual(self.send_mail.call_args.kwargs["template"], "commera_user_invite_closed")
		self.assertEqual(invitation.reload().status, "Cancelled")

	def test_invite_email_logo_is_the_stores_or_commeras(self):
		for store_logo, expected in (
			("/files/store-logo.png", "/files/store-logo.png"),
			("", BUNDLED_EMAIL_LOGO),
		):
			with (
				self.subTest(store_logo=store_logo),
				patch(
					"commera.emails.notifications.get_configured_brand_assets",
					return_value={"logo": store_logo},
				),
			):
				self.assertEqual(get_invite_brand()["logo"], get_url(expected))

	def test_other_apps_keep_their_invite_email(self):
		invitation = frappe.new_doc("User Invitation", app_name="frappe", email="x@example.com")
		invitation.db_set = lambda *args: None
		invitation.send_invitation_mail()
		self.assertEqual(self.send_mail.call_args.kwargs["template"], "user_invitation")
