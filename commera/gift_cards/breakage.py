# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

"""Batch and single-card breakage preview and idempotent GL recognition."""

from __future__ import annotations

from collections import defaultdict

import frappe
from frappe import _
from frappe.utils.data import cstr, flt, getdate, now_datetime

from commera.gift_cards.accounting import SETTINGS_DOCTYPE, ensure_gift_card_accounting
from commera.gift_cards.gl import convert_amount_for_reporting, post_batch_breakage_journal_entry
from commera.gift_cards.ledger import (
	STATUS_DISABLED,
	STATUS_EXPIRED,
	append_transaction,
	lock_gift_card,
)
from commera.gift_cards.queries import (
	GIFT_CARD_DOCTYPE,
	SAFE_CARD_FIELDS,
	get_customer_names,
	serialize_gift_card,
)
from commera.store_config import get_store_company, get_store_currency

ELIGIBLE_BREAKAGE_STATUSES = (STATUS_EXPIRED, STATUS_DISABLED)


def preview_breakage(
	as_of_date: str | None = None,
	gift_cards: list[str] | str | None = None,
) -> dict:
	"""Return eligible expired or disabled cards and total breakage amount without writing."""
	cutoff = parse_as_of_date(as_of_date)
	requested_names = parse_card_names(gift_cards)
	rows = query_eligible_breakage_rows(cutoff=cutoff, card_names=requested_names)
	customer_names = get_customer_names([row.customer for row in rows if row.customer])
	serialized = [serialize_gift_card(row, customer_name=customer_names.get(row.customer)) for row in rows]

	company = get_store_company()
	default_currency = get_store_currency(company) if company else ""
	totals_map: dict[str, float] = defaultdict(float)
	for card in serialized:
		card_currency = cstr(card["currency"]).strip().upper() or default_currency
		totals_map[card_currency] = flt(totals_map[card_currency] + flt(card["balance"], 2), 2)
	totals_by_currency = [{"currency": curr, "amount": totals_map[curr]} for curr in sorted(totals_map)]
	if len(totals_by_currency) == 1:
		currency = totals_by_currency[0]["currency"]
		total_breakage = totals_by_currency[0]["amount"]
	else:
		currency = default_currency
		total_breakage = flt(
			sum(
				convert_amount_for_reporting(row["amount"], row["currency"], default_currency)
				for row in totals_by_currency
			),
			2,
		)
	settings = frappe.get_cached_doc(SETTINGS_DOCTYPE)

	return {
		"eligible_count": len(serialized),
		"total_breakage": total_breakage,
		"currency": currency,
		"totals_by_currency": totals_by_currency,
		"as_of_date": str(cutoff) if cutoff else None,
		"liability_account": settings.liability_account or "",
		"breakage_income_account": settings.breakage_income_account or "",
		"gift_cards": serialized,
	}


def recognize_breakage(
	gift_cards: list[str] | str | None = None,
	as_of_date: str | None = None,
	note: str | None = None,
) -> dict:
	"""Lock eligible cards in name ASC order, post batched breakage GL, and close idempotently."""
	cutoff = parse_as_of_date(as_of_date)
	requested_names = parse_card_names(gift_cards)
	clean_note = cstr(note).strip() or None

	candidate_names = [
		row.name for row in query_eligible_breakage_rows(cutoff=cutoff, card_names=requested_names)
	]
	company = get_store_company()
	default_currency = get_store_currency(company) if company else ""
	if not candidate_names:
		return empty_breakage_result(default_currency)

	locked_groups: dict[tuple[str, str], list] = defaultdict(list)
	for card_name in sorted(candidate_names):
		card = lock_gift_card(card_name)
		if is_card_eligible_for_breakage(card, cutoff):
			locked_groups[(card.company, cstr(card.currency).strip().upper())].append(card)

	if not locked_groups:
		return empty_breakage_result(default_currency)

	journal_entries: list[str] = []
	recognized_names: list[str] = []
	totals_map: dict[str, float] = defaultdict(float)

	for (card_company, card_currency), cards in sorted(locked_groups.items()):
		batch_total = flt(sum(flt(card.balance, 2) for card in cards), 2)
		if batch_total <= 0:
			continue
		ensure_gift_card_accounting(card_company)
		journal_entry = post_batch_breakage_journal_entry(
			card_company,
			batch_total,
			[card.name for card in cards],
			currency=card_currency,
			note=clean_note,
		)
		journal_entries.append(journal_entry)
		totals_map[card_currency] = flt(totals_map[card_currency] + batch_total, 2)
		close_recognized_cards(cards, journal_entry, clean_note)
		recognized_names.extend(card.name for card in cards)

	if not recognized_names:
		return empty_breakage_result(default_currency)

	totals_by_currency = [{"currency": curr, "amount": totals_map[curr]} for curr in sorted(totals_map)]
	if len(totals_by_currency) == 1:
		recognized_currency = totals_by_currency[0]["currency"]
		total_breakage = totals_by_currency[0]["amount"]
	else:
		recognized_currency = default_currency
		total_breakage = flt(
			sum(
				convert_amount_for_reporting(row["amount"], row["currency"], default_currency)
				for row in totals_by_currency
			),
			2,
		)

	rows = frappe.get_all(
		GIFT_CARD_DOCTYPE,
		filters={"name": ("in", recognized_names)},
		fields=list(SAFE_CARD_FIELDS),
		order_by="name asc",
	)
	customer_names = get_customer_names([row.customer for row in rows if row.customer])
	return {
		"recognized_count": len(recognized_names),
		"total_breakage": total_breakage,
		"currency": recognized_currency,
		"totals_by_currency": totals_by_currency,
		"journal_entry": journal_entries[0] if journal_entries else None,
		"journal_entries": journal_entries,
		"gift_cards": [
			serialize_gift_card(row, customer_name=customer_names.get(row.customer)) for row in rows
		],
	}


def close_recognized_cards(cards: list, journal_entry: str, note: str | None) -> None:
	transaction_note = note or _("Breakage recognized")
	close_reason = note or _("Closed via breakage recognition.")
	timestamp = now_datetime()

	for card in cards:
		remaining = flt(card.balance, 2)
		card.balance = 0.0
		card.breakage_journal_entry = journal_entry
		if card.status == STATUS_EXPIRED:
			card.status = STATUS_DISABLED
			card.disabled_at = card.disabled_at or timestamp
			card.status_reason = card.status_reason or close_reason
		card.save()
		append_transaction(
			card.name,
			card.currency,
			transaction_type="Breakage",
			amount=-remaining,
			balance_after=0.0,
			journal_entry=journal_entry,
			note=transaction_note,
		)


def query_eligible_breakage_rows(*, cutoff=None, card_names: list[str] | None = None) -> list:
	if card_names is not None and not card_names:
		return []

	card = frappe.qb.DocType(GIFT_CARD_DOCTYPE)
	condition = (
		card.status.isin(list(ELIGIBLE_BREAKAGE_STATUSES))
		& (card.balance > 0)
		& (card.reserved_amount == 0)
		& (card.breakage_journal_entry.isnull() | (card.breakage_journal_entry == ""))
	)
	if card_names is not None:
		condition = condition & card.name.isin(card_names)

	rows = (
		frappe.qb.from_(card)
		.select(*(card[field] for field in SAFE_CARD_FIELDS))
		.where(condition)
		.orderby(card.name, order=frappe.qb.asc)
		.run(as_dict=True)
	)
	if cutoff is None:
		return rows
	return [row for row in rows if matches_as_of_cutoff(row, cutoff)]


def is_card_eligible_for_breakage(card, cutoff=None) -> bool:
	if card.status not in ELIGIBLE_BREAKAGE_STATUSES:
		return False
	if flt(card.balance, 2) <= 0 or flt(card.reserved_amount, 2) > 0:
		return False
	if cstr(card.breakage_journal_entry).strip():
		return False
	if cutoff is not None and not matches_as_of_cutoff(card, cutoff):
		return False
	return True


def matches_as_of_cutoff(card, cutoff) -> bool:
	if card.get("status") == STATUS_EXPIRED:
		expires_on = card.get("expires_on")
		return bool(expires_on and getdate(expires_on) <= cutoff)
	reference_date = card.get("disabled_at") or card.get("creation")
	return bool(reference_date and getdate(reference_date) <= cutoff)


def parse_as_of_date(as_of_date: str | None):
	text = cstr(as_of_date).strip()
	if not text:
		return None
	try:
		return getdate(text)
	except Exception:
		frappe.throw(_("Invalid as-of date. Use YYYY-MM-DD."))


def parse_card_names(gift_cards: list[str] | str | None) -> list[str] | None:
	if gift_cards is None or gift_cards == "":
		return None
	raw = frappe.parse_json(gift_cards) if isinstance(gift_cards, str) else gift_cards
	if isinstance(raw, str):
		raw = [raw]
	if not isinstance(raw, list | tuple):
		frappe.throw(_("Gift cards filter must be a list of gift card IDs."))
	cleaned = [cstr(name).strip() for name in raw if cstr(name).strip()]
	return sorted(set(cleaned))


def empty_breakage_result(currency: str) -> dict:
	return {
		"recognized_count": 0,
		"total_breakage": 0.0,
		"currency": currency,
		"journal_entry": None,
		"journal_entries": [],
		"gift_cards": [],
	}
