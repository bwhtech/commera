import pickle
from urllib.parse import urljoin

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit
from frappe.translate import print_language
from frappe.utils import cint, cstr, validate_email_address
from redis.exceptions import WatchError

from commera.core import (
	get_otp_attempts_key,
	get_otp_key,
	get_user_by_email,
	send_otp,
)
from commera.order_access import get_order_email_origin

MAX_OTP_ATTEMPTS = 5


def verify_otp(email: str, otp: str, purpose: str | None = None):
	cache_key = frappe.cache.make_key(get_otp_key(email, purpose))
	attempts_key = frappe.cache.make_key(get_otp_attempts_key(email, purpose))
	with frappe.cache.pipeline() as transaction:
		while True:
			try:
				transaction.watch(cache_key, attempts_key)
				stored_otp = transaction.get(cache_key)
				if stored_otp is None:
					break

				matches = cint(otp) == cint(pickle.loads(stored_otp))
				attempts = int(transaction.get(attempts_key) or 0) + 1
				exhausted = attempts >= MAX_OTP_ATTEMPTS
				ttl_ms = transaction.pttl(cache_key)
				if ttl_ms <= 0:
					break

				transaction.multi()
				if matches or exhausted:
					transaction.delete(cache_key, attempts_key)
				else:
					transaction.set(attempts_key, attempts, px=ttl_ms)
				transaction.execute()
			except WatchError:
				continue

			if matches or exhausted:
				frappe.local.cache.pop(cache_key, None)
			if matches:
				return
			if exhausted:
				frappe.throw(_("Too many wrong codes. Please ask for a new one."))
			break
	frappe.throw(_("Invalid code") if purpose else _("Invalid OTP"))


def is_shopper_account(user: str) -> bool:
	# OTP login skips the password and 2FA, so staff accounts must use the normal login.
	return frappe.db.get_value("User", user, "user_type") == "Website User"


def check_shopper_account(user: str):
	if not is_shopper_account(user):
		frappe.throw(_("Please log in with your password."), frappe.AuthenticationError)


def start_shopper_session(user: str):
	check_shopper_account(user)
	frappe.local.login_manager.login_as(user)


def validate_user_names(first_name: str, last_name: str):
	if not cstr(first_name).strip():
		frappe.throw(_("Please enter your first name."))

	meta = frappe.get_meta("User")
	full_name = " ".join(name for name in (first_name, last_name) if name)
	for fieldname, value in (("first_name", first_name), ("last_name", last_name), ("full_name", full_name)):
		field = meta.get_field(fieldname)
		max_length = cint(field.length) or cint(frappe.db.type_map[field.fieldtype][1])
		if len(cstr(value)) > max_length:
			frappe.throw(_("{0} cannot be longer than {1} characters.").format(_(field.label), max_length))


def validate_single_email(email: str):
	# validate_email_address accepts "a@x.com, b@y.com" and "Name <a@x.com>" and returns the list unchanged;
	# either would mail the OTP to more than the one address typed.
	normalized_email = validate_email_address(email, throw=True)
	if "," in normalized_email or normalized_email != cstr(email).strip():
		frappe.throw(_("Please enter a single valid email address."), frappe.InvalidEmailAddressError)


# Guest signup queues delivery after validation; the worker handles existing accounts.
@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep: guest-whitelisted-method
@rate_limit(limit=30, seconds=60 * 60)
def send_signup_otp(email: str, first_name: str, last_name: str):
	validate_single_email(email)
	validate_user_names(first_name, last_name)
	enqueue_shopper_otp(email, signup=True)


# Guest login queues delivery for every valid email; only enabled shoppers get a code.
@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep: guest-whitelisted-method
@rate_limit(limit=30, seconds=60 * 60)
def send_login_otp(email: str):
	validate_single_email(email)
	enqueue_shopper_otp(email, signup=False)


def enqueue_shopper_otp(email: str, *, signup: bool, purpose: str | None = None):
	frappe.enqueue(
		deliver_shopper_otp,
		email=email,
		signup=signup,
		language=frappe.local.lang,
		origin=get_order_email_origin(),
		purpose=purpose,
	)


def deliver_shopper_otp(email: str, signup: bool, language: str, origin: str, purpose: str | None = None):
	# SDK signup can also sign in an existing shopper using its purpose-specific code.
	user = get_user_by_email(email) if not signup or purpose is None else None
	with print_language(language):
		if signup and user:
			from commera.notifications import send_account_exists_email

			login_url = urljoin(origin, "/storefront-login" if is_shopper_account(user) else "/login")
			send_account_exists_email(email, login_url, origin=origin)
		elif signup or (user and frappe.db.get_value("User", user, "enabled") and is_shopper_account(user)):
			try:
				send_otp(email, purpose, send_in_developer_mode=True, origin=origin)
				return
			except Exception as error:
				error_type = type(error).__name__

			# Frappe can log traceback locals in developer mode, including the code.
			raise RuntimeError(f"Shopper OTP delivery failed ({error_type})")


# Pre-login by definition; the OTP proves the caller owns the address.
@frappe.whitelist(allow_guest=True)  # nosemgrep: guest-whitelisted-method
# Keyed on the caller IP plus the email, so each address gets its own attempt budget per caller.
@rate_limit(key="email", limit=5, seconds=60 * 5)
def verify_signup_otp(email: str, first_name: str, last_name: str, otp: str):
	validate_user_names(first_name, last_name)
	verify_otp(email, otp)
	user_name = create_shopper_user(email, first_name, last_name)
	start_shopper_session(user_name)


# Pre-login by definition; the OTP proves the caller owns the address.
@frappe.whitelist(allow_guest=True)  # nosemgrep: guest-whitelisted-method
@rate_limit(key="email", limit=5, seconds=60 * 5)
def verify_login_otp(email: str, otp: str):
	verify_otp(email, otp)
	user = get_user_by_email(email)
	if not user:
		frappe.throw(_("Invalid login ID"))
	start_shopper_session(user)


def create_shopper_user(email: str, first_name: str, last_name: str | None = None) -> str:
	user = frappe.get_doc(
		{
			"doctype": "User",
			"email": email,
			"first_name": first_name,
			"last_name": last_name,
			"enabled": 1,
		}
	).insert(ignore_permissions=True)
	return user.name


def get_placeholder_first_name(email: str) -> str:
	return email.split("@", 1)[0]


# Pre-login by definition; writes nothing but the cached OTP, and is rate limited. It answers the same
# whether or not the email has an account, so checkout never tells a stranger who shops here.
@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep: guest-whitelisted-method
@rate_limit(limit=30, seconds=60 * 60)
def send_checkout_otp(email: str):
	email = cstr(email).strip().lower()
	validate_single_email(email)
	send_otp(email)


# Pre-login by definition; the OTP proves the caller owns the address.
@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep: guest-whitelisted-method
@rate_limit(key="email", limit=5, seconds=60 * 5)
def verify_checkout_otp(email: str, otp: str):
	email = cstr(email).strip().lower()
	verify_otp(email, otp)

	account = frappe.db.get_value("User", {"email": email}, ["name", "enabled"], as_dict=True)
	if account is None:
		user_name = create_shopper_user(email, get_placeholder_first_name(email))
	elif not account.enabled:
		frappe.throw(_("This account is disabled."), frappe.AuthenticationError)
	else:
		user_name = account.name

	start_shopper_session(user_name)
