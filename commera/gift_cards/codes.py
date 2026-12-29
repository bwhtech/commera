# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

"""Gift card code generation, normalization, HMAC-SHA256 hashing, masking, and secret lookup."""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets

import frappe
from frappe import _
from frappe.utils.data import cstr
from frappe.utils.password import get_decrypted_password, get_encryption_key

CODE_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"
CODE_LENGTH = 16
CODE_GROUP_SIZE = 4
MIN_CUSTOM_CODE_LENGTH = 8
MAX_CUSTOM_CODE_LENGTH = 32
MAX_CODE_PREFIX_LENGTH = 8
PUBLIC_TOKEN_BYTES = 32

SEPARATOR_PATTERN = re.compile(r"[\s-]+")
CUSTOM_CODE_PATTERN = re.compile(r"^[A-Z0-9]+$")


def generate_gift_card_code(prefix: str | None = None) -> str:
	clean_prefix = validate_code_prefix(prefix)
	random_length = max(CODE_LENGTH - len(clean_prefix), MIN_CUSTOM_CODE_LENGTH)
	suffix = "".join(secrets.choice(CODE_ALPHABET) for _index in range(random_length))
	return format_gift_card_code(clean_prefix + suffix)


def validate_code_prefix(prefix: str | None) -> str:
	normalized = normalize_gift_card_code(prefix)
	if not normalized:
		return ""
	if len(normalized) > MAX_CODE_PREFIX_LENGTH:
		frappe.throw(
			_("Code prefix cannot exceed {0} alphanumeric characters.").format(MAX_CODE_PREFIX_LENGTH)
		)
	if not CUSTOM_CODE_PATTERN.match(normalized):
		frappe.throw(_("Code prefix may contain only letters and numbers."))
	return normalized


def generate_public_token() -> str:
	return secrets.token_urlsafe(PUBLIC_TOKEN_BYTES)


def normalize_gift_card_code(code: str | None) -> str:
	return SEPARATOR_PATTERN.sub("", cstr(code)).upper()


def validate_custom_code_error(code: str | None) -> tuple[str | None, str | None]:
	normalized = normalize_gift_card_code(code)
	if not normalized:
		return None, _("Gift card code is required.")
	if len(normalized) < MIN_CUSTOM_CODE_LENGTH or len(normalized) > MAX_CUSTOM_CODE_LENGTH:
		return None, _("Gift card code must be between {0} and {1} alphanumeric characters.").format(
			MIN_CUSTOM_CODE_LENGTH, MAX_CUSTOM_CODE_LENGTH
		)
	if not CUSTOM_CODE_PATTERN.match(normalized):
		return None, _("Gift card code may contain only letters and numbers.")
	return normalized, None


def validate_custom_code(code: str | None) -> str:
	normalized, error = validate_custom_code_error(code)
	if error:
		frappe.throw(error)
	return normalized or ""


def format_gift_card_code(code: str | None) -> str:
	normalized = normalize_gift_card_code(code)
	if not normalized:
		return ""
	if len(normalized) == CODE_LENGTH or len(normalized) % CODE_GROUP_SIZE == 0:
		return "-".join(
			normalized[index : index + CODE_GROUP_SIZE]
			for index in range(0, len(normalized), CODE_GROUP_SIZE)
		)
	return normalized


def hash_gift_card_code(code: str | None) -> str:
	normalized = normalize_gift_card_code(code)
	if not normalized:
		frappe.throw(_("Enter a gift card code."))
	secret_key = get_hmac_secret().encode("utf-8")
	return hmac.new(secret_key, normalized.encode("utf-8"), hashlib.sha256).hexdigest()


def get_last_characters(code: str | None) -> str:
	normalized = normalize_gift_card_code(code)
	return normalized[-4:] if normalized else ""


def mask_gift_card_code(last_characters: str | None) -> str:
	suffix = cstr(last_characters).strip()[-4:]
	return f"•••• •••• •••• {suffix}" if suffix else "•••• •••• •••• ••••"


def get_gift_card_secret_code(gift_card_name: str) -> str:
	"""Internal-only reader for tokenized card views and transactional emails; never expose in Admin reads."""
	secret = get_decrypted_password("Commera Gift Card", gift_card_name, "code_secret", raise_exception=True)
	return format_gift_card_code(secret)


def find_gift_card_by_code(code: str | None) -> str | None:
	normalized = normalize_gift_card_code(code)
	if not normalized:
		return None
	return frappe.db.get_value("Commera Gift Card", {"code_hash": hash_gift_card_code(normalized)}, "name")


def get_hmac_secret() -> str:
	secret = getattr(frappe.local.conf, "encryption_key", None) or getattr(
		frappe.local.conf, "secret_key", None
	)
	return cstr(secret or get_encryption_key())
