# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit
from frappe.utils import cstr

from commera.core import get_user_by_email, send_otp
from commera.shopper_auth import (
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
	validate_single_email(email)
	validate_user_names(first_name, last_name)
	enqueue_shopper_otp(email, signup=True)


# Guest login queues delivery for every valid email; only enabled shoppers get a code.
@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep: guest-whitelisted-method
@rate_limit(limit=30, seconds=60 * 60)
def send_login_otp(email: str):
	validate_single_email(email)
	enqueue_shopper_otp(email, signup=False)


# Pre-login by definition; the OTP proves the caller owns the address.
@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep: guest-whitelisted-method
# Keyed on the caller IP plus the email, so each address gets its own attempt budget per caller.
@rate_limit(key="email", limit=5, seconds=60 * 5)
def verify_signup_otp(email: str, first_name: str, last_name: str, otp: str):
	validate_user_names(first_name, last_name)
	verify_otp(email, otp)
	user_name = create_shopper_user(email, first_name, last_name)
	start_shopper_session(user_name)


# Pre-login by definition; the OTP proves the caller owns the address.
@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep: guest-whitelisted-method
@rate_limit(key="email", limit=5, seconds=60 * 5)
def verify_login_otp(email: str, otp: str):
	verify_otp(email, otp)
	user = get_user_by_email(email)
	if not user:
		frappe.throw(_("Invalid login ID"))
	start_shopper_session(user)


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
