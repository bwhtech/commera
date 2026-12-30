# Copyright (c) 2026, company@bwhstudios.com and Contributors
# See license.txt

from unittest.mock import MagicMock, patch

import frappe
from frappe.tests import IntegrationTestCase
from werkzeug.wrappers import Request

from commera.api.signup import (
	send_checkout_otp,
	send_login_otp,
	send_signup_otp,
	verify_login_otp,
	verify_signup_otp,
)
from commera.customers.one_time_codes import get_otp_attempts_key, get_otp_key
from commera.customers.sign_in import CHECKOUT, LOGIN, MAX_OTP_ATTEMPTS, SIGNUP, verify_otp
from commera.emails.notifications import get_brand_context

OTP = "123456"


class TestSignup(IntegrationTestCase):
	def setUp(self):
		self.email = f"zz-signup-{frappe.generate_hash(length=8)}@example.com"
		for purpose in (None, LOGIN, SIGNUP, CHECKOUT):
			self.addCleanup(frappe.cache.delete_value, get_otp_key(self.email, purpose))
			self.addCleanup(frappe.cache.delete_value, get_otp_attempts_key(self.email, purpose))
		self.addCleanup(frappe.db.rollback)
		self.first_name_length = (
			frappe.get_meta("User").get_field("first_name").length or frappe.db.VARCHAR_LEN
		)

	def get_cached_otp(self, purpose=LOGIN):
		return frappe.cache.get_value(get_otp_key(self.email, purpose))

	def cache_otp(self, purpose=LOGIN):
		frappe.cache.set_value(get_otp_key(self.email, purpose), OTP, expires_in_sec=60)

	def run_delivery_job(self, request, *args):
		with patch("frappe.enqueue") as enqueue:
			request(*args)

		enqueue.assert_called_once()
		(job,) = enqueue.call_args.args
		job_arguments = dict(enqueue.call_args.kwargs)
		self.assertEqual(job_arguments.pop("queue"), "short")
		job(**job_arguments)

	def test_send_signup_otp_caches_a_code_for_a_valid_signup(self):
		with patch("frappe.sendmail"):
			self.run_delivery_job(send_signup_otp, self.email, "Zz", "Shopper")

		self.assertTrue(self.get_cached_otp(SIGNUP))
		self.assertIsNone(self.get_cached_otp(None))

	def test_send_signup_otp_rejects_a_first_name_the_user_cannot_hold(self):
		too_long = "A" * (self.first_name_length + 1)

		with self.assertRaisesRegex(
			frappe.ValidationError, f"First Name cannot be longer than {self.first_name_length}"
		):
			send_signup_otp(self.email, too_long, "Shopper")

		self.assertIsNone(self.get_cached_otp(SIGNUP))

	def test_send_signup_otp_rejects_names_whose_full_name_is_too_long(self):
		half = "A" * self.first_name_length

		with self.assertRaisesRegex(frappe.ValidationError, "Full Name cannot be longer than"):
			send_signup_otp(self.email, half, half)

		self.assertIsNone(self.get_cached_otp(SIGNUP))

	def test_send_signup_otp_rejects_a_blank_first_name(self):
		with self.assertRaisesRegex(frappe.ValidationError, "first name"):
			send_signup_otp(self.email, "   ", "Shopper")

		self.assertIsNone(self.get_cached_otp(SIGNUP))

	def test_send_signup_otp_rejects_an_invalid_email(self):
		for email in ("not-an-email", "a@example.com, b@example.com", "Name <a@example.com>"):
			with self.subTest(email=email):
				with self.assertRaises(frappe.InvalidEmailAddressError):
					send_signup_otp(email, "Zz", "Shopper")

				self.assertIsNone(frappe.cache.get_value(get_otp_key(email.lower(), SIGNUP)))

	def test_send_login_otp_answers_alike_when_outgoing_email_is_unavailable(self):
		self.create_user()
		unknown_email = f"unknown-{self.email}"
		for purpose in (LOGIN, SIGNUP):
			self.addCleanup(frappe.cache.delete_value, get_otp_key(unknown_email, purpose))

		for request, args in ((send_login_otp, ()), (send_signup_otp, ("Zz", "Shopper"))):
			with (
				self.subTest(request=request.__name__),
				patch("frappe.enqueue") as enqueue,
				patch("frappe.sendmail", side_effect=frappe.OutgoingEmailError) as sendmail,
				patch.dict(frappe.conf, {"developer_mode": 0}),
			):
				self.assertIsNone(request(self.email, *args))
				self.assertIsNone(request(unknown_email, *args))
				sendmail.assert_not_called()
				known, unknown = enqueue.call_args_list
				self.assertEqual(known.args, unknown.args)
				self.assertEqual({**known.kwargs, "email": unknown_email}, unknown.kwargs)
				(job,) = known.args
				for delivery in (known, unknown):
					self.assertEqual(delivery.kwargs.pop("queue"), "short")
				if request is send_login_otp:
					with self.assertRaisesRegex(RuntimeError, "Shopper OTP delivery failed") as failure:
						job(**known.kwargs)
					self.assertIsNone(failure.exception.__context__)
					job(**unknown.kwargs)
					sendmail.assert_called_once()
				else:
					with self.assertRaises(frappe.OutgoingEmailError):
						job(**known.kwargs)
					with self.assertRaisesRegex(RuntimeError, "Shopper OTP delivery failed"):
						job(**unknown.kwargs)

	def test_send_signup_otp_emails_an_existing_account_a_log_in_link_and_no_code(self):
		self.create_user()

		request = Request.from_values(
			base_url="https://unrecognized.example",
			method="POST",
			headers={"X-Forwarded-Host": "unrecognized.example", "X-Forwarded-Proto": "https"},
		)
		with (
			patch("frappe.sendmail") as sendmail,
			patch.object(frappe.local, "request", request, create=True),
			patch.object(frappe.local, "request_ip", "192.0.2.1", create=True),
			patch.dict(
				frappe.conf, {"host_name": None, "hostname": None, "domains": ["https://store.example"]}
			),
		):
			self.run_delivery_job(send_signup_otp, self.email, "Zz", "Shopper")

		self.assertIsNone(self.get_cached_otp(SIGNUP))
		sendmail.assert_called_once()
		self.assertEqual(sendmail.call_args.kwargs["recipients"], [self.email])
		self.assertEqual(sendmail.call_args.kwargs["template"], "commera_account_exists")
		self.assertEqual(
			sendmail.call_args.kwargs["subject"],
			f"You already have an account at {get_brand_context()['name']}",
		)
		message = frappe.render_template(
			"commera/templates/emails/commera_account_exists.html", sendmail.call_args.kwargs["args"]
		)
		self.assertIn('href="https://store.example/storefront-login"', message)
		self.assertNotIn("unrecognized.example", message)

	def test_send_login_otp_rejects_an_invalid_email(self):
		for email in ("a@example.com, b@example.com", "Name <a@example.com>"):
			with self.subTest(email=email):
				with self.assertRaises(frappe.InvalidEmailAddressError):
					send_login_otp(email)

				self.assertIsNone(frappe.cache.get_value(get_otp_key(email.lower(), LOGIN)))

	def test_verify_signup_otp_keeps_the_code_when_the_name_is_too_long(self):
		self.cache_otp(SIGNUP)
		too_long = "A" * (self.first_name_length + 1)

		with self.assertRaisesRegex(frappe.ValidationError, "First Name cannot be longer than"):
			verify_signup_otp(self.email, too_long, "Shopper", OTP)

		self.assertEqual(str(self.get_cached_otp(SIGNUP)), OTP)
		self.assertFalse(frappe.db.exists("User", self.email))

	def create_user(self, *roles):
		user = frappe.get_doc({"doctype": "User", "email": self.email, "first_name": "Zz"})
		user.extend("roles", [{"role": role} for role in roles])
		return user.insert(ignore_permissions=True).name

	def test_otp_login_refuses_a_staff_account(self):
		self.create_user("System Manager")
		login_manager = MagicMock()

		self.run_delivery_job(send_login_otp, self.email)
		self.assertIsNone(self.get_cached_otp())

		self.cache_otp()
		with (
			patch.object(frappe.local, "login_manager", login_manager, create=True),
			self.assertRaisesRegex(frappe.AuthenticationError, "log in with your password"),
		):
			verify_login_otp(self.email, OTP)
		login_manager.login_as.assert_not_called()

	def test_otp_login_signs_a_shopper_in_with_the_code_created_by_the_job(self):
		user = self.create_user()
		with patch("frappe.sendmail") as sendmail:
			self.run_delivery_job(send_login_otp, self.email)
		code = sendmail.call_args.kwargs["args"]["code"]
		self.assertEqual(self.get_cached_otp(), code)
		login_manager = MagicMock()

		with patch.object(frappe.local, "login_manager", login_manager, create=True):
			verify_login_otp(self.email, str(code))

		login_manager.login_as.assert_called_once_with(user)

	def test_wrong_login_codes_use_up_the_code(self):
		self.create_user()
		self.cache_otp()

		for _attempt in range(MAX_OTP_ATTEMPTS - 1):
			with self.assertRaisesRegex(frappe.ValidationError, "Invalid code"):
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

	def test_a_code_for_one_flow_cannot_sign_in_through_another(self):
		user = self.create_user()
		login_manager = MagicMock()
		with patch.dict(frappe.conf, {"developer_mode": 1}):
			send_checkout_otp(self.email)
		checkout_code = str(self.get_cached_otp(CHECKOUT))

		with patch.object(frappe.local, "login_manager", login_manager, create=True):
			for purpose, sign_in in (
				(CHECKOUT, lambda code: verify_login_otp(self.email, code)),
				(SIGNUP, lambda code: verify_login_otp(self.email, code)),
				(LOGIN, lambda code: verify_signup_otp(self.email, "Zz", "Shopper", code)),
			):
				with self.subTest(purpose=purpose):
					code = checkout_code if purpose == CHECKOUT else OTP
					if purpose != CHECKOUT:
						self.cache_otp(purpose)
					with self.assertRaisesRegex(frappe.ValidationError, "Invalid code"):
						sign_in(code)
					self.assertEqual(str(self.get_cached_otp(purpose)), code)
					frappe.cache.delete_value(get_otp_key(self.email, purpose))
			login_manager.login_as.assert_not_called()

			self.cache_otp(LOGIN)
			verify_login_otp(self.email, OTP)
		login_manager.login_as.assert_called_once_with(user)

	def test_login_and_signup_use_the_lowercased_email(self):
		user = self.create_user()
		mixed_case = f"  {self.email.upper()} "
		with patch("frappe.sendmail") as sendmail:
			self.run_delivery_job(send_login_otp, mixed_case)
		code = str(sendmail.call_args.kwargs["args"]["code"])
		login_manager = MagicMock()

		with patch.object(frappe.local, "login_manager", login_manager, create=True):
			verify_login_otp(mixed_case, code)

		login_manager.login_as.assert_called_once_with(user)
