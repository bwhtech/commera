import frappe
from frappe import _
from frappe.utils.data import cstr

from commera.customers.one_time_codes import send_otp
from commera.customers.sign_in import (
	CHECKOUT,
	LOGIN,
	SIGNUP,
	can_receive_otp,
	create_shopper_user,
	create_shopper_user_from_contact,
	enqueue_shopper_otp,
	start_shopper_session,
	validate_single_email,
	validate_user_names,
	verify_otp,
)
from commera.sdk.account import get_profile
from commera.sdk.types import CustomerProfile

__all__ = [
	"log_in",
	"log_out",
	"send_checkout_code",
	"send_login_code",
	"send_signup_code",
	"sign_in_at_checkout",
	"sign_up",
]


def send_login_code(email: str) -> None:
	email = get_clean_email(email)
	enqueue_shopper_otp(email, signup=False, purpose=LOGIN)


def log_in(email: str, code: str) -> CustomerProfile:
	return sign_in_with_code(email, code, LOGIN)


def send_signup_code(email: str, first_name: str, last_name: str | None = None) -> None:
	email = get_clean_email(email)
	validate_user_names(first_name, last_name)
	enqueue_shopper_otp(email, signup=True, purpose=SIGNUP)


def sign_up(email: str, first_name: str, code: str, last_name: str | None = None) -> CustomerProfile:
	email = get_clean_email(email)
	validate_user_names(first_name, last_name)
	verify_otp(email, code, SIGNUP)
	account = get_account(email)
	if not account:
		savepoint = "create_shopper_user"
		frappe.db.savepoint(savepoint)
		try:
			user_name = create_shopper_user(email, cstr(first_name).strip(), cstr(last_name).strip())
		except frappe.DuplicateEntryError:
			frappe.db.rollback(save_point=savepoint)
			frappe.throw(_("This email is already registered. Please log in."))
		else:
			frappe.db.release_savepoint(savepoint)
		account = frappe._dict(name=user_name, enabled=1)
	return start_session(account)


def send_checkout_code(email: str) -> None:
	email = get_clean_email(email)
	if can_receive_otp(email):
		send_otp(email, CHECKOUT)


def sign_in_at_checkout(email: str, code: str) -> CustomerProfile:
	"""Sign the shopper in, creating their account when the email is new."""
	return sign_in_with_code(email, code, CHECKOUT)


def sign_in_with_code(email: str, code: str, purpose: str) -> CustomerProfile:
	email = get_clean_email(email)
	verify_otp(email, code, purpose)
	account = get_account(email)
	if not account:
		savepoint = "create_checkout_shopper_user"
		frappe.db.savepoint(savepoint)
		try:
			account = frappe._dict(name=create_shopper_user_from_contact(email), enabled=1)
		except frappe.DuplicateEntryError:
			frappe.db.rollback(save_point=savepoint)
			account = get_account(email)
			if not account:
				raise
		else:
			frappe.db.release_savepoint(savepoint)
	return start_session(account)


def log_out() -> None:
	frappe.local.login_manager.logout()


def get_clean_email(email: str) -> str:
	email = cstr(email).strip().lower()
	validate_single_email(email)
	return email


def get_account(email: str) -> frappe._dict | None:
	return frappe.db.get_value("User", {"email": email}, ["name", "enabled"], as_dict=True)


def start_session(account: frappe._dict) -> CustomerProfile:
	if not account.enabled:
		frappe.throw(_("This account is disabled."), frappe.AuthenticationError)
	start_shopper_session(account.name)
	return get_profile()
