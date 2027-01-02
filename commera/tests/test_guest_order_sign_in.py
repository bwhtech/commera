# Copyright (c) 2026, company@bwhstudios.com and Contributors
# See license.txt

from unittest.mock import MagicMock, patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, now_datetime

from commera.api.storefront import account, auth
from commera.checkout.addresses import create_guest_party
from commera.customers.one_time_codes import get_otp_attempts_key, get_otp_key
from commera.customers.party import create_party, get_party
from commera.customers.sign_in import CHECKOUT, LOGIN, MAX_OTP_ATTEMPTS
from commera.tests.test_admin_orders import make_test_sales_order

WRONG_CODE = "000000"


class TestGuestOrderSignIn(IntegrationTestCase):
	def setUp(self):
		self.addCleanup(frappe.db.rollback)
		self.addCleanup(frappe.set_user, "Administrator")
		self.login_manager = MagicMock()
		self.login_manager.login_as.side_effect = frappe.set_user
		login_manager_patch = patch.object(frappe.local, "login_manager", self.login_manager, create=True)
		login_manager_patch.start()
		self.addCleanup(login_manager_patch.stop)
		self.email = self.make_email()

	def make_email(self) -> str:
		email = f"zz-guest-{frappe.generate_hash(length=8)}@example.com"
		for purpose in (LOGIN, CHECKOUT):
			self.addCleanup(frappe.cache.delete_value, get_otp_key(email, purpose))
			self.addCleanup(frappe.cache.delete_value, get_otp_attempts_key(email, purpose))
		return email

	def make_guest_order(self, email: str, party: tuple[str, str] | None = None) -> str:
		customer, contact = party or create_guest_party(
			email, billing_address={"first_name": "Asha", "last_name": "Menon"}
		)
		sales_order = make_test_sales_order()
		cart = frappe.get_doc(
			{
				"doctype": "Quotation",
				"quotation_to": "Customer",
				"party_name": customer,
				"company": sales_order.company,
				"currency": sales_order.currency,
				"conversion_rate": 1,
				"order_type": "Shopping Cart",
				"custom_guest_cart_key": frappe.generate_hash(length=64),
				"items": [{"item_code": sales_order.items[0].item_code, "qty": 1, "rate": 10}],
			}
		).insert(ignore_permissions=True)
		sales_order.db_set({"customer": customer, "contact_person": contact, "contact_email": email})
		sales_order.items[0].db_set("prevdoc_docname", cart.name)
		return sales_order.name

	def make_user(self, email: str, **values) -> str:
		user = frappe.get_doc({"doctype": "User", "email": email, "first_name": "Zz", **values})
		return user.insert(ignore_permissions=True).name

	def request_login_code(self, email: str) -> str | None:
		with patch("frappe.enqueue") as enqueue:
			self.assertIsNone(auth.send_login_code(email))
		enqueue.assert_called_once()
		job_arguments = dict(enqueue.call_args.kwargs)
		job_arguments.pop("queue")
		with patch("frappe.sendmail") as sendmail:
			enqueue.call_args.args[0](**job_arguments)
		if not sendmail.called:
			self.assertIsNone(frappe.cache.get_value(get_otp_key(email, LOGIN)))
			return None
		self.assertEqual(sendmail.call_args.kwargs["recipients"], [email])
		return str(sendmail.call_args.kwargs["args"]["code"])

	def get_login_error(self, email: str, code: str) -> tuple[type, str]:
		with self.assertRaises(frappe.ValidationError) as failure:
			auth.log_in(email, code)
		return type(failure.exception), str(failure.exception)

	def assert_no_account(self, email: str):
		self.assertFalse(frappe.db.exists("User", {"email": email}))
		self.login_manager.login_as.assert_not_called()

	def list_order_names(self) -> set[str]:
		return {order["name"] for order in account.list_orders()["orders"]}

	def test_a_guest_signs_in_with_the_order_email_and_sees_only_their_orders(self):
		customer, contact = create_guest_party(
			self.email, billing_address={"first_name": "Asha", "last_name": "Menon"}
		)
		orders = {self.make_guest_order(self.email), self.make_guest_order(self.email)}
		self.make_guest_order(self.make_email())
		frappe.set_user("Guest")

		code = self.request_login_code(self.email)
		self.assert_no_account(self.email)
		profile = auth.log_in(self.email.upper(), code)

		self.assertEqual((profile["email"], profile["full_name"]), (self.email, "Asha Menon"))
		self.assertEqual(self.list_order_names(), orders)
		self.assertEqual(get_party().name, customer)
		self.assertTrue(frappe.db.exists("Portal User", {"parent": customer, "user": frappe.session.user}))
		self.assertEqual(
			frappe.db.get_value("Contact", contact, ["first_name", "last_name"]), ("Asha", "Menon")
		)
		self.assertEqual(
			frappe.db.get_value("User", frappe.session.user, ["enabled", "user_type"]), (1, "Website User")
		)

	def test_an_email_without_an_order_gets_no_code(self):
		create_guest_party(self.email)

		self.assertIsNone(self.request_login_code(self.email))
		self.assert_no_account(self.email)

	def test_wrong_expired_and_reused_codes_create_no_account(self):
		self.make_guest_order(self.email)

		self.request_login_code(self.email)
		for _attempt in range(MAX_OTP_ATTEMPTS):
			self.get_login_error(self.email, WRONG_CODE)
		self.assertIsNone(frappe.cache.get_value(get_otp_key(self.email, LOGIN)))
		self.assert_no_account(self.email)

		code = self.request_login_code(self.email)
		otp_key = frappe.cache.make_key(get_otp_key(self.email, LOGIN))
		self.assertGreater(frappe.cache.ttl(otp_key), 0)
		frappe.cache.pexpire(otp_key, 0)
		self.get_login_error(self.email, code)
		self.assert_no_account(self.email)

		code = self.request_login_code(self.email)
		auth.log_in(self.email, code)
		user = frappe.session.user
		frappe.set_user("Administrator")
		frappe.db.delete("User", {"name": user})
		self.login_manager.login_as.reset_mock()
		self.get_login_error(self.email, code)
		self.assert_no_account(self.email)

	def test_every_email_gets_the_same_answers(self):
		member, unknown = self.make_email(), self.make_email()
		self.make_user(member)
		self.make_guest_order(self.email)

		answers = {}
		for email in (self.email, member, unknown):
			self.request_login_code(email)
			answers[email] = [
				self.get_login_error(email, WRONG_CODE) for _attempt in range(MAX_OTP_ATTEMPTS + 1)
			]

		self.assertEqual(answers[self.email], answers[unknown])
		self.assertEqual(answers[member], answers[unknown])

	def test_a_staff_or_disabled_email_on_a_guest_order_gets_no_code_and_no_session(self):
		staff, disabled = self.make_email(), self.make_email()
		self.make_user(staff, roles=[{"role": "System Manager"}])
		self.make_user(disabled, enabled=0)

		for email in (staff, disabled):
			with self.subTest(email=email):
				self.make_guest_order(email)
				user = frappe.get_doc("User", {"email": email})
				before = (user.user_type, user.enabled, sorted(row.role for row in user.roles))

				self.assertIsNone(self.request_login_code(email))
				for purpose, sign_in in ((LOGIN, auth.log_in), (CHECKOUT, auth.sign_in_at_checkout)):
					frappe.cache.set_value(get_otp_key(email, purpose), "123456", expires_in_sec=60)
					with self.assertRaises(frappe.AuthenticationError):
						sign_in(email, "123456")

				user.reload()
				after = (user.user_type, user.enabled, sorted(row.role for row in user.roles))
				self.assertEqual(before, after)
		self.login_manager.login_as.assert_not_called()

	def test_an_existing_shopper_keeps_their_account(self):
		user = self.make_user(self.email)
		order = self.make_guest_order(self.email)

		auth.log_in(self.email, self.request_login_code(self.email))

		self.assertEqual(frappe.session.user, user)
		self.assertEqual(frappe.db.count("User", {"email": self.email}), 1)
		self.assertEqual(frappe.db.get_value("User", user, "first_name"), "Zz")
		self.assertEqual(self.list_order_names(), {order})

	def test_login_and_checkout_both_create_the_account_when_website_signup_is_off(self):
		frappe.db.set_single_value("Website Settings", "disable_signup", 1)
		self.addCleanup(frappe.clear_document_cache, "Website Settings", "Website Settings")
		checkout_email = self.make_email()
		for email in (self.email, checkout_email):
			self.make_guest_order(email)
		frappe.cache.set_value(get_otp_key(checkout_email, CHECKOUT), "123456", expires_in_sec=60)

		auth.log_in(self.email, self.request_login_code(self.email))
		auth.sign_in_at_checkout(checkout_email, "123456")

		for email in (self.email, checkout_email):
			self.assertTrue(frappe.db.exists("User", {"email": email, "enabled": 1}))

	def test_an_email_on_two_customers_signs_in_to_the_older_one(self):
		for purpose in (LOGIN, CHECKOUT):
			with self.subTest(purpose=purpose):
				frappe.set_user("Administrator")
				email = self.make_email()
				parties = []
				for name in ("Asha", "Ravi"):
					customer, contact = create_party(email, f"{name} {frappe.generate_hash(length=8)}")
					parties.append((customer.name, contact.name))
				frappe.db.set_value("Contact", parties[0][1], "creation", add_days(now_datetime(), -1))
				orders = {self.make_guest_order(email, party) for party in parties}

				if purpose == LOGIN:
					auth.log_in(email, self.request_login_code(email))
				else:
					frappe.cache.set_value(get_otp_key(email, CHECKOUT), "123456", expires_in_sec=60)
					auth.sign_in_at_checkout(email, "123456")

				self.assertEqual(self.list_order_names(), orders)
				self.assertEqual(get_party().name, parties[0][0])
