# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import hmac
import pickle

import frappe
from frappe import _
from frappe.translate import print_language
from frappe.utils import cint, cstr, validate_email_address
from redis.exceptions import WatchError

from commera.customers.one_time_codes import get_otp_attempts_key, get_otp_key, send_otp
from commera.customers.party import get_user_by_email
from commera.orders.access import get_order_email_origin, has_guest_order

MAX_OTP_ATTEMPTS = 5
SHOPPER_ROLE = "Customer"
# Each flow keeps its own code, so a code sent for one flow cannot be replayed in another.
LOGIN = "login"
SIGNUP = "signup"
CHECKOUT = "checkout"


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

				matches = hmac.compare_digest(
					cstr(otp).strip().encode(), cstr(pickle.loads(stored_otp)).strip().encode()
				)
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
			if exhausted and purpose != LOGIN:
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


def enqueue_shopper_otp(email: str, *, signup: bool, purpose: str):
	frappe.enqueue(
		deliver_shopper_otp,
		queue="short",
		email=email,
		signup=signup,
		language=frappe.local.lang,
		origin=get_order_email_origin(),
		purpose=purpose,
	)


def deliver_shopper_otp(email: str, signup: bool, language: str, origin: str, purpose: str):
	# Signup also signs in a shopper who has an account, so it always sends a code.
	if not signup and not can_receive_login_code(email):
		return
	with print_language(language):
		try:
			send_otp(email, purpose, send_in_developer_mode=True, origin=origin)
			return
		except Exception as error:
			error_type = type(error).__name__

		# Frappe can log traceback locals in developer mode, including the code.
		raise RuntimeError(f"Shopper OTP delivery failed ({error_type})")


def is_active_shopper(email: str) -> bool:
	user = get_user_by_email(email)
	return bool(user and frappe.db.get_value("User", user, "enabled") and is_shopper_account(user))


def validate_email_change(user, method=None):
	"""Orders, gift cards, and the customer are matched by email, so a shopper cannot set an unproven one."""
	previous = user.get_doc_before_save()
	if (
		previous
		and cstr(user.email).strip().lower() != cstr(previous.email).strip().lower()
		and is_shopper_account(frappe.session.user)
	):
		frappe.throw(
			_("You cannot change your email here. Please contact the store."), frappe.PermissionError
		)


def create_shopper_user(email: str, first_name: str, last_name: str | None = None) -> str:
	user = frappe.get_doc(
		{
			"doctype": "User",
			"email": email,
			"first_name": first_name,
			"last_name": last_name,
			"enabled": 1,
			"send_welcome_email": 0,
			"roles": [{"role": SHOPPER_ROLE}],
		}
	).insert(ignore_permissions=True)
	return user.name


def can_receive_otp(email: str) -> bool:
	"""False for a disabled account or a staff account: OTP sign-in is for shoppers only."""
	return not get_user_by_email(email) or is_active_shopper(email)


def can_receive_login_code(email: str) -> bool:
	return is_active_shopper(email) or (can_receive_otp(email) and has_guest_order(email))


def create_shopper_user_from_contact(email: str) -> str:
	# The oldest contact, as in get_party: a guest may have typed this email with any name since.
	contact_emails = frappe.get_all(
		"Contact Email",
		filters={"email_id": email, "parenttype": "Contact"},
		pluck="parent",
		order_by="creation asc",
		limit=1,
	)
	contact = contact_emails and frappe.db.get_value(
		"Contact", contact_emails[0], ["first_name", "last_name"], as_dict=True
	)
	if contact and contact.first_name:
		return create_shopper_user(email, contact.first_name, contact.last_name)
	return create_shopper_user(email, get_placeholder_first_name(email))


def get_placeholder_first_name(email: str) -> str:
	return email.split("@", 1)[0]
