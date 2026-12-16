# Copyright (c) 2026, company@bwhstudios.com and Contributors
# See license.txt

from email import message_from_string
from email.header import decode_header, make_header
from unittest.mock import MagicMock, patch

import frappe
from frappe.tests import IntegrationTestCase

from commera.api.signup import (
	MAX_OTP_ATTEMPTS,
	send_login_otp,
	send_signup_otp,
	verify_login_otp,
	verify_otp,
	verify_signup_otp,
)
from commera.core import get_otp_attempts_key
from commera.notifications import get_brand_context

OTP = "123456"


class TestSignup(IntegrationTestCase):
	def setUp(self):
		self.email = f"zz-signup-{frappe.generate_hash(length=8)}@example.com"
		self.addCleanup(frappe.cache.delete_value, f"otp:{self.email}")
		self.addCleanup(frappe.cache.delete_value, get_otp_attempts_key(self.email))
		self.addCleanup(frappe.db.rollback)
		self.first_name_length = (
			frappe.get_meta("User").get_field("first_name").length or frappe.db.VARCHAR_LEN
		)

	def get_cached_otp(self):
		return frappe.cache.get_value(f"otp:{self.email}")

	def test_send_signup_otp_caches_a_code_for_a_valid_signup(self):
		with patch.dict(frappe.conf, {"developer_mode": 1}):
			send_signup_otp(self.email, "Zz", "Shopper")

		self.assertTrue(self.get_cached_otp())

	def test_send_signup_otp_rejects_a_first_name_the_user_cannot_hold(self):
		too_long = "A" * (self.first_name_length + 1)

		with self.assertRaisesRegex(
			frappe.ValidationError, f"First Name cannot be longer than {self.first_name_length}"
		):
			send_signup_otp(self.email, too_long, "Shopper")

		self.assertIsNone(self.get_cached_otp())

	def test_send_signup_otp_rejects_names_whose_full_name_is_too_long(self):
		half = "A" * self.first_name_length

		with self.assertRaisesRegex(frappe.ValidationError, "Full Name cannot be longer than"):
			send_signup_otp(self.email, half, half)

		self.assertIsNone(self.get_cached_otp())

	def test_send_signup_otp_rejects_a_blank_first_name(self):
		with self.assertRaisesRegex(frappe.ValidationError, "first name"):
			send_signup_otp(self.email, "   ", "Shopper")

		self.assertIsNone(self.get_cached_otp())

	def test_send_signup_otp_rejects_an_invalid_email(self):
		for email in ("not-an-email", "a@example.com, b@example.com", "Name <a@example.com>"):
			with self.subTest(email=email):
				with self.assertRaises(frappe.InvalidEmailAddressError):
					send_signup_otp(email, "Zz", "Shopper")

				self.assertIsNone(frappe.cache.get_value(f"otp:{email}"))

	def test_send_login_otp_caches_a_code_for_an_existing_user(self):
		frappe.get_doc({"doctype": "User", "email": self.email, "first_name": "Zz"}).insert(
			ignore_permissions=True
		)

		with patch.dict(frappe.conf, {"developer_mode": 1}):
			send_login_otp(self.email)

		self.assertTrue(self.get_cached_otp())

	def test_send_login_otp_answers_an_unknown_email_like_a_known_one(self):
		send_login_otp(self.email)

		self.assertIsNone(self.get_cached_otp())
		self.assertFalse(self.get_queued_subjects())

	def test_send_signup_otp_emails_an_existing_account_a_log_in_link_and_no_code(self):
		self.create_user()

		with patch.dict(frappe.conf, {"developer_mode": 0}):
			send_signup_otp(self.email, "Zz", "Shopper")

		self.assertIsNone(self.get_cached_otp())
		self.assertEqual(
			self.get_queued_subjects(), [f"You already have an account at {get_brand_context()['name']}"]
		)

	def get_queued_subjects(self):
		parents = frappe.get_all("Email Queue Recipient", filters={"recipient": self.email}, pluck="parent")
		messages = frappe.get_all("Email Queue", filters={"name": ["in", parents]}, pluck="message")
		return [
			str(make_header(decode_header(message_from_string(message)["Subject"]))) for message in messages
		]

	def test_send_login_otp_rejects_an_invalid_email(self):
		for email in ("a@example.com, b@example.com", "Name <a@example.com>"):
			with self.subTest(email=email):
				with self.assertRaises(frappe.InvalidEmailAddressError):
					send_login_otp(email)

				self.assertIsNone(frappe.cache.get_value(f"otp:{email}"))

	def test_verify_signup_otp_keeps_the_code_when_the_name_is_too_long(self):
		frappe.cache.set_value(f"otp:{self.email}", OTP, expires_in_sec=60)
		too_long = "A" * (self.first_name_length + 1)

		with self.assertRaisesRegex(frappe.ValidationError, "First Name cannot be longer than"):
			verify_signup_otp(self.email, too_long, "Shopper", OTP)

		self.assertEqual(str(self.get_cached_otp()), OTP)
		self.assertFalse(frappe.db.exists("User", self.email))

	def create_user(self, *roles):
		user = frappe.get_doc({"doctype": "User", "email": self.email, "first_name": "Zz"})
		user.extend("roles", [{"role": role} for role in roles])
		return user.insert(ignore_permissions=True).name

	def test_otp_login_refuses_a_staff_account(self):
		self.create_user("System Manager")
		login_manager = MagicMock()

		send_login_otp(self.email)
		self.assertIsNone(self.get_cached_otp())

		frappe.cache.set_value(f"otp:{self.email}", OTP, expires_in_sec=60)
		with (
			patch.object(frappe.local, "login_manager", login_manager, create=True),
			self.assertRaisesRegex(frappe.AuthenticationError, "log in with your password"),
		):
			verify_login_otp(self.email, OTP)
		login_manager.login_as.assert_not_called()

	def test_otp_login_signs_a_shopper_in(self):
		user = self.create_user()
		frappe.cache.set_value(f"otp:{self.email}", OTP, expires_in_sec=60)
		login_manager = MagicMock()

		with patch.object(frappe.local, "login_manager", login_manager, create=True):
			verify_login_otp(self.email, OTP)

		login_manager.login_as.assert_called_once_with(user)

	def test_wrong_login_codes_use_up_the_code(self):
		self.create_user()
		frappe.cache.set_value(f"otp:{self.email}", OTP, expires_in_sec=60)

		for _attempt in range(MAX_OTP_ATTEMPTS - 1):
			with self.assertRaisesRegex(frappe.ValidationError, "Invalid OTP"):
				verify_login_otp(self.email, "000000")
		with self.assertRaisesRegex(frappe.ValidationError, "Too many wrong codes"):
			verify_login_otp(self.email, "000000")

		self.assertIsNone(self.get_cached_otp())

	def test_a_worker_cannot_reuse_a_code_consumed_by_another_worker(self):
		key = f"otp:{self.email}"
		frappe.cache.set_value(key, OTP, expires_in_sec=60)
		cache_key = frappe.cache.make_key(key)
		with frappe.cache.client() as other_worker, frappe.cache.pipeline() as transaction:
			execute = transaction.execute

			def consume_before_commit():
				self.assertEqual(other_worker.delete(cache_key), 1)
				return execute()

			with (
				patch.object(frappe.cache, "pipeline", return_value=transaction),
				patch.object(transaction, "execute", side_effect=consume_before_commit) as commit,
				self.assertRaisesRegex(frappe.ValidationError, "Invalid OTP"),
			):
				verify_otp(self.email, OTP)

			commit.assert_called_once()
