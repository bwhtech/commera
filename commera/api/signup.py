# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit
from frappe.utils import cstr

from commera.customers.one_time_codes import send_otp
from commera.customers.party import get_user_by_email
from commera.customers.sign_in import (
	CHECKOUT,
	LOGIN,
	SIGNUP,
	can_receive_otp,
	create_shopper_user,
	enqueue_shopper_otp,
	get_placeholder_first_name,
	start_shopper_session,
	validate_single_email,
	validate_user_names,
	verify_otp,
)


# Guest signup queues delivery after validation; the worker handles existing accounts.
@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep: guest-whitelisted-method
@rate_limit(limit=30, seconds=60 * 60)
def send_signup_otp(email: str, first_name: str, last_name: str):
	email = cstr(email).strip().lower()
	validate_single_email(email)
	validate_user_names(first_name, last_name)
	enqueue_shopper_otp(email, signup=True, purpose=SIGNUP)


# Guest login queues delivery for every valid email; only enabled shoppers get a code.
@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep: guest-whitelisted-method
@rate_limit(limit=30, seconds=60 * 60)
def send_login_otp(email: str):
	email = cstr(email).strip().lower()
	validate_single_email(email)
	enqueue_shopper_otp(email, signup=False, purpose=LOGIN)


# Pre-login by definition; the OTP proves the caller owns the address.
@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep: guest-whitelisted-method
# Keyed on the caller IP plus the email, so each address gets its own attempt budget per caller.
@rate_limit(key="email", limit=5, seconds=60 * 5)
def verify_signup_otp(email: str, first_name: str, last_name: str, otp: str):
	email = cstr(email).strip().lower()
	validate_user_names(first_name, last_name)
	verify_otp(email, otp, SIGNUP)
	user_name = create_shopper_user(email, first_name, last_name)
	start_shopper_session(user_name)


# Pre-login by definition; the OTP proves the caller owns the address.
@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep: guest-whitelisted-method
@rate_limit(key="email", limit=5, seconds=60 * 5)
def verify_login_otp(email: str, otp: str):
	email = cstr(email).strip().lower()
	verify_otp(email, otp, LOGIN)
	user = get_user_by_email(email)
	if not user:
		frappe.throw(_("Invalid login ID"))
	start_shopper_session(user)


# Pre-login by definition; writes nothing but the cached OTP, and is rate limited. It answers the same for
# new, shopper, disabled, and staff emails, so checkout never tells a stranger who has an account here.
@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep: guest-whitelisted-method
@rate_limit(limit=30, seconds=60 * 60)
def send_checkout_otp(email: str):
	email = cstr(email).strip().lower()
	validate_single_email(email)
	if can_receive_otp(email):
		send_otp(email, CHECKOUT)


# Pre-login by definition; the OTP proves the caller owns the address.
@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep: guest-whitelisted-method
@rate_limit(key="email", limit=5, seconds=60 * 5)
def verify_checkout_otp(email: str, otp: str):
	email = cstr(email).strip().lower()
	verify_otp(email, otp, CHECKOUT)

	account = frappe.db.get_value("User", {"email": email}, ["name", "enabled"], as_dict=True)
	if account is None:
		user_name = create_shopper_user(email, get_placeholder_first_name(email))
	elif not account.enabled:
		frappe.throw(_("This account is disabled."), frappe.AuthenticationError)
	else:
		user_name = account.name

	start_shopper_session(user_name)
