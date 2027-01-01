import os
import pickle

import frappe
from frappe import _

from commera.emails.notifications import get_brand_context, send_customer_email

OTP_EXPIRY_SECONDS = 5 * 60
MAX_CODES_PER_EMAIL = 5
CODE_LIMIT_SECONDS = 10 * 60


def generate_otp():
	"""Generates a cryptographically secure random OTP"""

	return int.from_bytes(os.urandom(5), byteorder="big") % 900000 + 100000


def get_otp_key(email: str, purpose: str | None = None) -> str:
	return f"otp:{purpose}:{email}" if purpose else f"otp:{email}"


def get_otp_attempts_key(email: str, purpose: str | None = None) -> str:
	return f"otp_attempts:{purpose}:{email}" if purpose else f"otp_attempts:{email}"


def limit_codes_per_email(email: str):
	"""Count each code asked for an email, from any address and in any flow, whether or not it has an account."""
	key = frappe.cache.make_key(f"otp_sends:{email}")
	with frappe.cache.pipeline() as transaction:
		transaction.set(key, 0, ex=CODE_LIMIT_SECONDS, nx=True)
		transaction.incr(key)
		sends = transaction.execute()[-1]
	if sends > MAX_CODES_PER_EMAIL:
		frappe.throw(
			_("Too many codes were sent to this email. Try again in a few minutes."),
			frappe.RateLimitExceededError,
		)


def get_or_create_otp(email: str, purpose: str | None) -> int:
	"""A code still in use is sent again, so a stranger who asks for one cannot break the code being typed."""
	cache_key = frappe.cache.make_key(get_otp_key(email, purpose))
	attempts_key = frappe.cache.make_key(get_otp_attempts_key(email, purpose))
	frappe.local.cache.pop(cache_key, None)
	while True:
		otp = generate_otp()
		pickled_otp = pickle.dumps(otp, protocol=pickle.HIGHEST_PROTOCOL)
		# nosemgrep: frappe-cache-breaks-multitenancy  # make_key adds the site; set_value has no nx
		if frappe.cache.set(cache_key, pickled_otp, ex=OTP_EXPIRY_SECONDS, nx=True):
			frappe.cache.delete_value(get_otp_attempts_key(email, purpose))
			return otp
		with frappe.cache.pipeline() as transaction:
			transaction.get(cache_key)
			transaction.expire(cache_key, OTP_EXPIRY_SECONDS)
			transaction.expire(attempts_key, OTP_EXPIRY_SECONDS)
			stored_otp = transaction.execute()[0]
		if stored_otp:
			return pickle.loads(stored_otp)


def send_otp(
	email, purpose: str | None = None, *, send_in_developer_mode: bool = False, origin: str | None = None
):
	otp = get_or_create_otp(email, purpose)
	if frappe.conf.developer_mode and not send_in_developer_mode:
		print(f"OTP for {email}: {otp}")
		return

	brand = get_brand_context(origin=origin)
	send_customer_email(
		"sign_in_code",
		[email],
		{
			"brand": brand,
			"store_name": brand["name"],
			"code": otp,
			"expires_in_minutes": OTP_EXPIRY_SECONDS // 60,
		},
		now=True,
	)
