# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

"""Shared locking, idempotency, and immutable ledger helpers for gift cards."""

from __future__ import annotations

import frappe
from frappe import _
from frappe.utils.data import cstr, flt, now_datetime

from commera.core import latest_committed_reads
from commera.gift_cards.queries import (
	GIFT_CARD_DOCTYPE,
	TRANSACTION_DOCTYPE,
	TRANSACTION_FIELDS,
	serialize_transaction,
)

STATUS_ACTIVE = "Active"
STATUS_SCHEDULED = "Scheduled"
STATUS_FROZEN = "Frozen"
STATUS_EXHAUSTED = "Exhausted"
STATUS_EXPIRED = "Expired"
STATUS_DISABLED = "Disabled"


def lock_gift_card(name: str):
	"""Acquire a row lock on the gift card before reading mutable balance or status."""
	with latest_committed_reads():
		exists = frappe.db.get_value(GIFT_CARD_DOCTYPE, name, "name", for_update=True)
	if not exists:
		frappe.throw(_("Gift card {0} not found.").format(name), frappe.DoesNotExistError)
	return frappe.get_doc(GIFT_CARD_DOCTYPE, name)


def find_idempotent_transaction(
	gift_card_name: str,
	idempotency_key: str | None,
	expected_type: str,
	expected_amount: float,
) -> dict | None:
	key = cstr(idempotency_key).strip()
	if not key:
		return None
	row = frappe.db.get_value(
		TRANSACTION_DOCTYPE,
		{"idempotency_key": key},
		TRANSACTION_FIELDS,
		as_dict=True,
	)
	if not row:
		return None
	if (
		row.gift_card != gift_card_name
		or row.transaction_type != expected_type
		or flt(row.amount, 2) != flt(expected_amount, 2)
	):
		frappe.throw(_("Idempotency key {0} was already used with different gift card details.").format(key))
	return serialize_transaction(row)


def find_idempotent_issue(
	idempotency_key: str | None,
	expected_amount: float,
	expected_currency: str,
) -> str | None:
	key = cstr(idempotency_key).strip()
	if not key:
		return None
	row = frappe.db.get_value(
		TRANSACTION_DOCTYPE,
		{"idempotency_key": key},
		["gift_card", "transaction_type", "amount", "currency"],
		as_dict=True,
	)
	if not row:
		return None
	if (
		row.transaction_type != "Issue"
		or flt(row.amount, 2) != flt(expected_amount, 2)
		or row.currency != expected_currency
	):
		frappe.throw(_("Idempotency key {0} was already used with different gift card details.").format(key))
	return row.gift_card


def append_transaction(
	card_name: str,
	currency: str,
	*,
	transaction_type: str,
	amount: float,
	balance_after: float,
	reference_doctype: str | None = None,
	reference_name: str | None = None,
	payment_entry: str | None = None,
	journal_entry: str | None = None,
	idempotency_key: str | None = None,
	note: str | None = None,
):
	transaction = frappe.get_doc(
		{
			"doctype": TRANSACTION_DOCTYPE,
			"gift_card": card_name,
			"transaction_type": transaction_type,
			"amount": flt(amount, 2),
			"balance_after": flt(balance_after, 2),
			"currency": currency,
			"reference_doctype": reference_doctype or None,
			"reference_name": reference_name or None,
			"payment_entry": payment_entry or None,
			"journal_entry": journal_entry or None,
			"idempotency_key": cstr(idempotency_key).strip() or None,
			"note": cstr(note).strip() or None,
			"processed_at": now_datetime(),
		}
	)
	# Ledger rows are read-only for Commera Admin; callers check Commera Gift Card write/create rights first.
	transaction.insert(ignore_permissions=True)
	return transaction
