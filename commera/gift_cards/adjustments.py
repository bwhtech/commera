# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

"""Idempotent gift card balance credit and debit adjustments."""

from __future__ import annotations

import frappe
from frappe import _
from frappe.utils.data import cint, flt, getdate, nowdate

from commera.gift_cards.accounting import (
	SETTINGS_DOCTYPE,
	ensure_gift_card_accounting,
	post_adjustment_journal_entry,
)
from commera.gift_cards.events import fire_gift_card_event
from commera.gift_cards.ledger import (
	STATUS_ACTIVE,
	STATUS_DISABLED,
	STATUS_EXHAUSTED,
	STATUS_EXPIRED,
	append_transaction,
	find_idempotent_transaction,
	lock_gift_card,
)
from commera.gift_cards.queries import get_gift_card_detail, serialize_transaction


def credit_gift_card(
	name: str,
	amount: float,
	*,
	note: str | None = None,
	idempotency_key: str | None = None,
	transaction_type: str = "Credit",
	reference_doctype: str | None = None,
	reference_name: str | None = None,
	payment_entry: str | None = None,
	post_gl: int | bool | None = None,
	offset_account: str | None = None,
) -> dict:
	credit_amount = flt(amount, 2)
	if credit_amount <= 0:
		frappe.throw(_("Credit amount must be greater than zero."))

	card = lock_gift_card(name)
	if existing := find_idempotent_transaction(card.name, idempotency_key, transaction_type, credit_amount):
		return {"gift_card": get_gift_card_detail(card.name), "transaction": existing}

	if card.status == STATUS_DISABLED:
		frappe.throw(_("Cannot credit a disabled gift card."))
	is_expired = card.status == STATUS_EXPIRED or bool(
		card.expires_on and getdate(card.expires_on) < getdate(nowdate())
	)
	if is_expired and transaction_type != "Refund":
		frappe.throw(_("Expired gift cards cannot be credited."))

	card.balance = flt(flt(card.balance) + credit_amount, 2)
	if card.status == STATUS_EXHAUSTED:
		card.status = STATUS_ACTIVE
	card.save()

	settings = frappe.get_cached_doc(SETTINGS_DOCTYPE)
	journal_entry = None
	if should_post_adjustment_gl(transaction_type, post_gl, settings):
		ensure_gift_card_accounting(card.company)
		journal_entry = post_adjustment_journal_entry(
			card, credit_amount, offset_account=offset_account, note=note
		)

	transaction = append_transaction(
		card.name,
		card.currency,
		transaction_type=transaction_type,
		amount=credit_amount,
		balance_after=card.balance,
		reference_doctype=reference_doctype,
		reference_name=reference_name,
		payment_entry=payment_entry,
		journal_entry=journal_entry,
		idempotency_key=idempotency_key,
		note=note,
	)
	fire_gift_card_event(
		"gift_card_credited",
		card,
		key=transaction.name,
		amount=credit_amount,
		balance_after=flt(card.balance, 2),
		transaction=transaction.name,
		reason=transaction_type,
		sales_order=reference_name if reference_doctype == "Sales Order" else (card.sales_order or None),
		note=transaction.note or None,
	)
	return {"gift_card": get_gift_card_detail(card.name), "transaction": serialize_transaction(transaction)}


def debit_gift_card(
	name: str,
	amount: float,
	*,
	note: str | None = None,
	idempotency_key: str | None = None,
	transaction_type: str = "Debit",
	reference_doctype: str | None = None,
	reference_name: str | None = None,
	payment_entry: str | None = None,
	post_gl: int | bool | None = None,
	offset_account: str | None = None,
) -> dict:
	debit_amount = flt(amount, 2)
	if debit_amount <= 0:
		frappe.throw(_("Debit amount must be greater than zero."))

	card = lock_gift_card(name)
	if existing := find_idempotent_transaction(card.name, idempotency_key, transaction_type, -debit_amount):
		return {"gift_card": get_gift_card_detail(card.name), "transaction": existing}

	if card.status != STATUS_ACTIVE:
		frappe.throw(_("Only active gift cards can be debited."))
	if card.expires_on and getdate(card.expires_on) < getdate(nowdate()):
		frappe.throw(_("Expired gift cards cannot be debited."))

	available = max(flt(flt(card.balance) - flt(card.reserved_amount), 2), 0.0)
	if debit_amount > available:
		frappe.throw(_("Debit amount exceeds the available balance of {0}.").format(available))

	card.balance = flt(flt(card.balance) - debit_amount, 2)
	if card.balance == 0:
		card.status = STATUS_EXHAUSTED
	card.save()

	settings = frappe.get_cached_doc(SETTINGS_DOCTYPE)
	journal_entry = None
	if should_post_adjustment_gl(transaction_type, post_gl, settings):
		ensure_gift_card_accounting(card.company)
		journal_entry = post_adjustment_journal_entry(
			card, -debit_amount, offset_account=offset_account, note=note
		)

	transaction = append_transaction(
		card.name,
		card.currency,
		transaction_type=transaction_type,
		amount=-debit_amount,
		balance_after=card.balance,
		reference_doctype=reference_doctype,
		reference_name=reference_name,
		payment_entry=payment_entry,
		journal_entry=journal_entry,
		idempotency_key=idempotency_key,
		note=note,
	)
	event_name = "gift_card_redeemed" if transaction_type == "Redeem" else "gift_card_debited"
	fire_gift_card_event(
		event_name,
		card,
		key=transaction.name,
		amount=debit_amount,
		balance_after=flt(card.balance, 2),
		transaction=transaction.name,
		sales_order=reference_name if reference_doctype == "Sales Order" else (card.sales_order or None),
		note=transaction.note or None,
	)
	return {"gift_card": get_gift_card_detail(card.name), "transaction": serialize_transaction(transaction)}


def should_post_adjustment_gl(transaction_type: str, post_gl: int | bool | None, settings) -> bool:
	if post_gl is not None:
		return bool(cint(post_gl))
	return transaction_type in ("Credit", "Debit") and bool(cint(settings.post_gl_on_manual_issue))
