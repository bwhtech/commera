from unittest.mock import MagicMock, patch

import frappe
from frappe.tests import IntegrationTestCase

from commera.api.storefront import auth
from commera.customers.one_time_codes import (
	MAX_CODES_PER_EMAIL,
	get_otp_attempts_key,
	get_otp_key,
)
from commera.customers.sign_in import MAX_OTP_ATTEMPTS

CODE = "123456"
WRONG_CODE = "654321"


class TestStorefrontAuth(IntegrationTestCase):
	def setUp(self):
		self.email = f"zz-auth-{frappe.generate_hash(length=8)}@example.com"
		for purpose in ("login", "signup"):
			self.addCleanup(frappe.cache.delete_value, get_otp_key(self.email, purpose))
			self.addCleanup(frappe.cache.delete_value, get_otp_attempts_key(self.email, purpose))
		self.addCleanup(frappe.set_user, "Administrator")
		self.login_manager = MagicMock()
		self.login_manager.login_as.side_effect = frappe.set_user
		self.login_manager.logout.side_effect = lambda arg="", user=None: user or frappe.set_user("Guest")
		login_manager_patch = patch.object(frappe.local, "login_manager", self.login_manager, create=True)
		login_manager_patch.start()
		self.addCleanup(login_manager_patch.stop)
		developer_mode_patch = patch.dict(frappe.conf, {"developer_mode": 1})
		developer_mode_patch.start()
		self.addCleanup(developer_mode_patch.stop)
		frappe.set_user("Guest")

	def create_user(self, enabled=1) -> str:
		return (
			frappe.get_doc(
				{
					"doctype": "User",
					"email": self.email,
					"first_name": "Zz",
					"last_name": "Existing",
					"enabled": enabled,
					"send_welcome_email": 0,
				}
			)
			.insert(ignore_permissions=True)
			.name
		)

	def get_code(self, purpose: str):
		return frappe.cache.get_value(get_otp_key(self.email, purpose))

	def cache_code(self, purpose: str):
		frappe.cache.set_value(get_otp_key(self.email, purpose), CODE, expires_in_sec=60)

	def capture_delivery_job(self, request, *args):
		with patch("frappe.enqueue") as enqueue:
			answer = request(*args)
		enqueue.assert_called_once()
		(job,) = enqueue.call_args.args
		job_arguments = dict(enqueue.call_args.kwargs)
		self.assertEqual(job_arguments.pop("queue"), "short")
		return answer, lambda: job(**job_arguments)

	def test_login_answers_alike_when_outgoing_email_is_unavailable(self):
		with patch("frappe.sendmail", side_effect=frappe.OutgoingEmailError) as sendmail:
			unknown_answer, unknown_job = self.capture_delivery_job(auth.send_login_code, self.email)
			unknown_job()
			self.assertIsNone(self.get_code("login"))

			self.create_user()
			known_answer, known_job = self.capture_delivery_job(
				auth.send_login_code, f"  {self.email.upper()} "
			)
			self.assertIsNone(unknown_answer)
			self.assertEqual(unknown_answer, known_answer)
			sendmail.assert_not_called()

			with self.assertRaisesRegex(RuntimeError, "Shopper OTP delivery failed"):
				known_job()
			sendmail.assert_called_once()

	def test_a_job_created_login_code_signs_in_once(self):
		user = self.create_user()
		_, job = self.capture_delivery_job(auth.send_login_code, self.email)
		with patch("frappe.sendmail") as sendmail:
			job()
		code = str(sendmail.call_args.kwargs["args"]["code"])
		self.assertRegex(code, r"^[0-9]{6}$")

		profile = auth.log_in(self.email.upper(), code)

		self.assertEqual(frappe.session.user, user)
		self.assertEqual(profile["email"], self.email)
		with self.assertRaisesRegex(frappe.ValidationError, "Invalid code"):
			auth.log_in(self.email, code)

	def test_a_code_only_works_for_its_own_purpose(self):
		self.create_user()
		self.cache_code("signup")

		with self.assertRaisesRegex(frappe.ValidationError, "Invalid code"):
			auth.log_in(self.email, CODE)
		self.login_manager.login_as.assert_not_called()

	def test_wrong_guesses_use_up_the_code(self):
		self.create_user()
		self.cache_code("login")

		for _attempt in range(MAX_OTP_ATTEMPTS):
			with self.assertRaisesRegex(frappe.ValidationError, "Invalid code"):
				auth.log_in(self.email, WRONG_CODE)

		self.assertIsNone(self.get_code("login"))
		with self.assertRaisesRegex(frappe.ValidationError, "Invalid code"):
			auth.log_in(self.email, CODE)

	def send_code(self, endpoint, *arguments) -> str | None:
		_, job = self.capture_delivery_job(endpoint, self.email, *arguments)
		with patch("frappe.sendmail") as sendmail:
			job()
		return str(sendmail.call_args.kwargs["args"]["code"])

	def test_asking_again_sends_the_code_still_in_use_and_keeps_the_wrong_guesses(self):
		self.create_user()
		code = self.send_code(auth.send_login_code)
		for _attempt in range(MAX_OTP_ATTEMPTS - 1):
			with self.assertRaises(frappe.ValidationError):
				auth.log_in(self.email, "000000")

		self.assertEqual(self.send_code(auth.send_login_code), code)
		with self.assertRaisesRegex(frappe.ValidationError, "Invalid code"):
			auth.log_in(self.email, "000000")

		self.assertIsNone(self.get_code("login"))
		self.assertTrue(self.send_code(auth.send_login_code))
		self.assertEqual(str(self.get_code("login")), self.send_code(auth.send_login_code))

	def test_an_email_gets_only_so_many_codes_across_every_flow(self):
		sends = (
			lambda: auth.send_login_code(self.email),
			lambda: auth.send_signup_code(self.email.upper(), "Asha"),
			lambda: auth.send_checkout_code(self.email),
		)
		with patch("frappe.enqueue"), patch("commera.sdk.auth.send_otp"):
			for number in range(MAX_CODES_PER_EMAIL):
				sends[number % len(sends)]()
			for send in sends:
				with self.assertRaisesRegex(frappe.RateLimitExceededError, "Too many codes"):
					send()
			auth.send_login_code(f"other-{self.email}")

	def test_a_disabled_account_cannot_sign_in(self):
		self.create_user(enabled=0)
		self.cache_code("login")

		with self.assertRaises(frappe.AuthenticationError):
			auth.log_in(self.email, CODE)
		self.login_manager.login_as.assert_not_called()

	def test_a_staff_account_cannot_sign_in_with_a_code(self):
		frappe.set_user("Administrator")
		frappe.get_doc("User", self.create_user()).add_roles("System Manager")
		frappe.set_user("Guest")

		_, job = self.capture_delivery_job(auth.send_login_code, self.email)
		with patch("frappe.sendmail") as sendmail:
			job()
		sendmail.assert_not_called()
		self.assertIsNone(self.get_code("login"))

		for purpose, sign_in in (
			("login", lambda: auth.log_in(self.email, CODE)),
			("signup", lambda: auth.sign_up(self.email, "Asha", CODE)),
		):
			self.cache_code(purpose)
			with self.assertRaisesRegex(frappe.AuthenticationError, "log in with your password"):
				sign_in()
		self.login_manager.login_as.assert_not_called()

	def test_signup_creates_the_account_and_signs_in(self):
		_, job = self.capture_delivery_job(auth.send_signup_code, self.email.upper(), "Asha", "Menon")
		with patch("frappe.sendmail") as sendmail:
			job()
		code = str(sendmail.call_args.kwargs["args"]["code"])

		profile = auth.sign_up(self.email, "Asha", code, "Menon")

		self.assertEqual(frappe.session.user, self.email)
		self.assertEqual((profile["email"], profile["full_name"]), (self.email, "Asha Menon"))

	def test_signup_for_an_existing_account_answers_alike_and_signs_in_to_it(self):
		new_email_answer, _ = self.capture_delivery_job(auth.send_signup_code, self.email, "Asha", "Menon")
		user = self.create_user()
		existing_email_answer, job = self.capture_delivery_job(
			auth.send_signup_code, self.email, "Asha", "Menon"
		)
		with patch("frappe.sendmail") as sendmail:
			job()
		code = str(sendmail.call_args.kwargs["args"]["code"])

		profile = auth.sign_up(self.email, "Asha", code, "Menon")

		self.assertEqual(new_email_answer, existing_email_answer)
		self.assertEqual(frappe.session.user, user)
		self.assertEqual(profile["full_name"], "Zz Existing")

	def test_an_account_created_meanwhile_is_a_clear_error(self):
		self.create_user()
		self.cache_code("signup")

		with (
			patch("commera.sdk.auth.get_account", return_value=None),
			self.assertRaisesRegex(frappe.ValidationError, "already registered"),
		):
			auth.sign_up(self.email, "Asha", CODE, "Menon")

	def test_signup_checks_the_names_and_the_email(self):
		with self.assertRaisesRegex(frappe.ValidationError, "first name"):
			auth.send_signup_code(self.email, " ", "Menon")
		with self.assertRaises(frappe.InvalidEmailAddressError):
			auth.send_signup_code(f"{self.email}, other@example.com", "Asha")
		self.assertIsNone(self.get_code("signup"))

	def test_log_out_returns_to_guest(self):
		frappe.set_user(self.create_user())

		auth.log_out()

		self.assertEqual(frappe.session.user, "Guest")
