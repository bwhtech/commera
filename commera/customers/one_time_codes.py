import os
import pickle

import frappe

from commera.emails.notifications import get_brand_context, send_customer_email

OTP_EXPIRY_SECONDS = 5 * 60


def generate_otp():
	"""Generates a cryptographically secure random OTP"""

	return int.from_bytes(os.urandom(5), byteorder="big") % 900000 + 100000


def get_otp_key(email: str, purpose: str | None = None) -> str:
	return f"otp:{purpose}:{email}" if purpose else f"otp:{email}"


def get_otp_attempts_key(email: str, purpose: str | None = None) -> str:
	return f"otp_attempts:{purpose}:{email}" if purpose else f"otp_attempts:{email}"


def send_otp(
	email, purpose: str | None = None, *, send_in_developer_mode: bool = False, origin: str | None = None
):
	"""Generate OTP and store it temporarily in Redis"""

	otp = generate_otp()
	cache_key = frappe.cache.make_key(get_otp_key(email, purpose))
	attempts_key = frappe.cache.make_key(get_otp_attempts_key(email, purpose))
	with frappe.cache.pipeline() as transaction:
		transaction.set(cache_key, pickle.dumps(otp, protocol=pickle.HIGHEST_PROTOCOL), ex=OTP_EXPIRY_SECONDS)
		transaction.delete(attempts_key)
		transaction.execute()
	frappe.local.cache.pop(cache_key, None)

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
