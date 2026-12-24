# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

"""Gift card lifecycle state transitions: freeze, unfreeze, permanent disable, and daily expiry."""

from __future__ import annotations

import frappe
from frappe import _
from frappe.utils.data import cint, cstr, flt, getdate, now_datetime, today

from commera.core import latest_committed_reads
from commera.gift_cards.accounting import ensure_gift_card_accounting, post_breakage_journal_entry
from commera.gift_cards.events import fire_gift_card_event
from commera.gift_cards.ledger import (
	STATUS_ACTIVE,
	STATUS_DISABLED,
	STATUS_EXHAUSTED,
	STATUS_EXPIRED,
	STATUS_FROZEN,
	append_transaction,
	lock_gift_card,
)
from commera.gift_cards.queries import GIFT_CARD_DOCTYPE, get_gift_card_detail


def freeze_gift_card(name: str, reason: str | None = None) -> dict:
	card = lock_gift_card(name)
	if card.status != STATUS_ACTIVE:
		frappe.throw(_("Only active gift cards can be frozen."))
	card.status = STATUS_FROZEN
	card.frozen_at = now_datetime()
	card.status_reason = cstr(reason).strip() or None
	card.save()
	fire_gift_card_event(
		"gift_card_updated",
		card,
		repeatable=True,
		reason=card.status_reason,
		note=card.note or None,
	)
	return get_gift_card_detail(card.name)


def unfreeze_gift_card(name: str) -> dict:
	card = lock_gift_card(name)
	if card.status != STATUS_FROZEN:
		frappe.throw(_("Only frozen gift cards can be unfrozen."))
	card.frozen_at = None
	card.status_reason = None
	if card.expires_on and getdate(card.expires_on) < getdate(today()):
		card.status = STATUS_EXPIRED
	elif flt(card.balance, 2) <= 0:
		card.status = STATUS_EXHAUSTED
	else:
		card.status = STATUS_ACTIVE
	card.save()
	fire_gift_card_event("gift_card_updated", card, repeatable=True, reason=None, note=card.note or None)
	return get_gift_card_detail(card.name)


def disable_gift_card(
	name: str,
	reason: str | None = None,
	*,
	recognize_breakage: int | bool = 0,
) -> dict:
	card = lock_gift_card(name)
	if card.status == STATUS_DISABLED:
		frappe.throw(_("This gift card is already disabled."))
	if flt(card.reserved_amount, 2) > 0:
		frappe.throw(_("Cannot disable a gift card with active checkout holds."))

	clean_reason = cstr(reason).strip() or None
	remaining_balance = flt(card.balance, 2)
	card.status = STATUS_DISABLED
	card.disabled_at = now_datetime()
	card.frozen_at = None
	card.status_reason = clean_reason
	card.save()

	disable_transaction = append_transaction(
		card.name,
		card.currency,
		transaction_type="Disable",
		amount=0.0,
		balance_after=remaining_balance,
		note=clean_reason,
	)

	if cint(recognize_breakage) and remaining_balance > 0:
		ensure_gift_card_accounting(card.company)
		journal_entry = post_breakage_journal_entry(card, remaining_balance, note=clean_reason)
		card.balance = 0.0
		card.breakage_journal_entry = journal_entry
		card.save()
		append_transaction(
			card.name,
			card.currency,
			transaction_type="Breakage",
			amount=-remaining_balance,
			balance_after=0.0,
			journal_entry=journal_entry,
			note=clean_reason,
		)

	fire_gift_card_event(
		"gift_card_disabled",
		card,
		remaining_balance=remaining_balance,
		reason=clean_reason,
		transaction=disable_transaction.name,
		note=clean_reason,
	)
	return get_gift_card_detail(card.name)


def expire_overdue_gift_cards(as_of_date=None) -> list[str]:
	"""Daily job: mark overdue active and frozen gift cards as Expired and append ledger rows."""
	cutoff = getdate(as_of_date or today())
	overdue_names = frappe.get_all(
		GIFT_CARD_DOCTYPE,
		filters={
			"status": ("in", [STATUS_ACTIVE, STATUS_FROZEN]),
			"expires_on": ("<", cutoff),
		},
		pluck="name",
		order_by="expires_on asc, name asc",
	)
	expired = []
	for card_name in overdue_names:
		if expire_single_overdue_card(card_name, cutoff):
			expired.append(card_name)
	return expired


def expire_single_overdue_card(card_name: str, cutoff) -> bool:
	with latest_committed_reads():
		row = frappe.db.get_value(
			GIFT_CARD_DOCTYPE,
			card_name,
			["name", "status", "expires_on", "balance", "currency"],
			as_dict=True,
			for_update=True,
		)
	if not row or row.status not in (STATUS_ACTIVE, STATUS_FROZEN):
		return False
	if not row.expires_on or getdate(row.expires_on) >= cutoff:
		return False

	status_reason = _("Expired automatically.")
	frappe.db.set_value(
		GIFT_CARD_DOCTYPE,
		row.name,
		{"status": STATUS_EXPIRED, "status_reason": status_reason},
	)
	transaction = append_transaction(
		row.name,
		row.currency,
		transaction_type="Expire",
		amount=0.0,
		balance_after=flt(row.balance, 2),
		note=_("Expired on {0}.").format(row.expires_on),
	)
	fire_gift_card_event(
		"gift_card_expired",
		row.name,
		key=transaction.name,
		remaining_balance=flt(row.balance, 2),
		transaction=transaction.name,
		reason=status_reason,
		note=transaction.note or None,
	)
	return True
