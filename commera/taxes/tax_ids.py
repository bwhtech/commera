"""Offline checks of a buyer's tax ID. They never call a tax authority, so checkout can run them on every save."""

import re

import frappe
from frappe import _
from frappe.utils import cstr

GSTIN_PATTERN = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
GSTIN_CHARACTERS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
TAX_ID_PATTERN = re.compile(r"^[A-Z0-9][A-Z0-9 ./-]{1,31}$")


def normalize_tax_id(value: str | None) -> str:
	return "".join(cstr(value).split()).upper()


def validate_tax_id(value: str | None, *, is_gstin: bool, state_code: str | None = None) -> str:
	"""Return the normalized ID, or raise. `state_code` is the two-digit GST code of the billing state."""
	tax_id = normalize_tax_id(value)
	if is_gstin:
		validate_gstin(tax_id, state_code)
	elif not TAX_ID_PATTERN.match(tax_id):
		frappe.throw(_("Enter a tax ID of 2 to 32 letters and digits."), title=_("Invalid Tax ID"))
	return tax_id


def validate_gstin(gstin: str, state_code: str | None = None):
	if not GSTIN_PATTERN.match(gstin) or get_gstin_check_character(gstin) != gstin[-1]:
		frappe.throw(_("Enter a valid 15-character GSTIN."), title=_("Invalid GSTIN"))
	if state_code and gstin[:2] != cstr(state_code).zfill(2):
		frappe.throw(
			_("GSTIN {0} is registered in another state than the billing address.").format(gstin),
			title=_("Invalid GSTIN"),
		)


def is_gstin(value: str | None) -> bool:
	gstin = normalize_tax_id(value)
	return bool(GSTIN_PATTERN.match(gstin)) and get_gstin_check_character(gstin) == gstin[-1]


def get_gstin_check_character(gstin: str) -> str:
	"""The GSTN check character: a Luhn mod 36 sum over the first 14 characters."""
	factor, total = 2, 0
	for character in reversed(gstin[:14]):
		product = factor * GSTIN_CHARACTERS.index(character)
		total += product // 36 + product % 36
		factor = 1 if factor == 2 else 2
	return GSTIN_CHARACTERS[(36 - total % 36) % 36]
