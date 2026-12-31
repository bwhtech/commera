# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

"""Batch breakage preview and delegation to ledger.close_breakage."""

from __future__ import annotations

from collections import defaultdict

import frappe
from frappe import _
from frappe.utils.data import cstr, flt, getdate

from commera.gift_cards.accounting import SETTINGS_DOCTYPE
from commera.gift_cards.gl import summarize_reporting_amounts
from commera.gift_cards.ledger import STATUS_DISABLED, STATUS_EXPIRED, close_breakage
from commera.gift_cards.queries import (
	GIFT_CARD_DOCTYPE,
	SAFE_CARD_FIELDS,
	get_currency_precision,
	get_customer_names,
	serialize_gift_card,
)
from commera.platform.store_config import get_store_company, get_store_currency

ELIGIBLE_BREAKAGE_STATUSES = (STATUS_EXPIRED, STATUS_DISABLED)


def preview_breakage(
	as_of_date: str | None = None,
	gift_cards: list[str] | str | None = None,
) -> dict:
	"""Return eligible expired or disabled cards and total breakage amount without writing."""
	cutoff = _parse_as_of_date(as_of_date)
	requested_names = _parse_card_names(gift_cards)
	rows = _query_eligible_breakage_rows(cutoff=cutoff, card_names=requested_names)
	customer_names = get_customer_names([row.customer for row in rows if row.customer])
	serialized = [serialize_gift_card(row, customer_name=customer_names.get(row.customer)) for row in rows]

	company = get_store_company()
	default_currency = get_store_currency(company) if company else ""
	totals_map: dict[str, float] = defaultdict(float)
	for card in serialized:
		card_currency = cstr(card["currency"]).strip().upper() or default_currency
		totals_map[card_currency] = flt(
			totals_map[card_currency] + flt(card["balance"]), get_currency_precision(card_currency)
		)
	totals_by_currency = [{"currency": curr, "amount": totals_map[curr]} for curr in sorted(totals_map)]
	summary = _summarize_totals(totals_by_currency, default_currency)
	settings = frappe.get_cached_doc(SETTINGS_DOCTYPE)

	return {
		"eligible_count": len(serialized),
		"total_breakage": summary["amount"],
		"currency": summary["currency"],
		"unconverted_currencies": summary["unconverted_currencies"],
		"unconverted_totals": summary["unconverted_totals"],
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
	"""Delegate sorted locking, batched GL, zeroing, and Expired->Disabled closure to ledger."""
	cutoff = _parse_as_of_date(as_of_date)
	requested_names = _parse_card_names(gift_cards)
	candidate_names = [
		row.name for row in _query_eligible_breakage_rows(cutoff=cutoff, card_names=requested_names)
	]
	company = get_store_company()
	default_currency = get_store_currency(company) if company else ""
	if not candidate_names:
		return _empty_breakage_result(default_currency)

	batch = close_breakage(candidate_names, as_of_date=cutoff, note=note)
	recognized_names = batch["closed_names"]
	if not recognized_names:
		return _empty_breakage_result(default_currency)

	totals_by_currency = batch["totals_by_currency"]
	summary = _summarize_totals(totals_by_currency, default_currency)
	rows = frappe.get_all(
		GIFT_CARD_DOCTYPE,
		filters={"name": ("in", recognized_names)},
		fields=list(SAFE_CARD_FIELDS),
		order_by="name asc",
	)
	customer_names = get_customer_names([row.customer for row in rows if row.customer])
	return {
		"recognized_count": len(recognized_names),
		"total_breakage": summary["amount"],
		"currency": summary["currency"],
		"unconverted_currencies": summary["unconverted_currencies"],
		"unconverted_totals": summary["unconverted_totals"],
		"totals_by_currency": totals_by_currency,
		"journal_entry": batch["journal_entry"],
		"journal_entries": batch["journal_entries"],
		"gift_cards": [
			serialize_gift_card(row, customer_name=customer_names.get(row.customer)) for row in rows
		],
	}


def _summarize_totals(totals_by_currency: list[dict], default_currency: str) -> dict:
	# One currency needs no conversion, so it is shown as it is.
	currency = totals_by_currency[0]["currency"] if len(totals_by_currency) == 1 else default_currency
	return summarize_reporting_amounts(totals_by_currency, currency)


def _query_eligible_breakage_rows(*, cutoff=None, card_names: list[str] | None = None) -> list:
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
	return [row for row in rows if _matches_as_of_cutoff(row, cutoff)]


def _matches_as_of_cutoff(card, cutoff) -> bool:
	if card.get("status") == STATUS_EXPIRED:
		expires_on = card.get("expires_on")
		return bool(expires_on and getdate(expires_on) <= cutoff)
	reference_date = card.get("disabled_at") or card.get("creation")
	return bool(reference_date and getdate(reference_date) <= cutoff)


def _parse_as_of_date(as_of_date: str | None):
	text = cstr(as_of_date).strip()
	if not text:
		return None
	try:
		return getdate(text)
	except Exception:
		frappe.throw(_("Invalid as-of date. Use YYYY-MM-DD."))


def _parse_card_names(gift_cards: list[str] | str | None) -> list[str] | None:
	if gift_cards is None or gift_cards == "":
		return None
	raw = frappe.parse_json(gift_cards) if isinstance(gift_cards, str) else gift_cards
	if isinstance(raw, str):
		raw = [raw]
	if not isinstance(raw, list | tuple):
		frappe.throw(_("Gift cards filter must be a list of gift card IDs."))
	cleaned = [cstr(name).strip() for name in raw if cstr(name).strip()]
	return sorted(set(cleaned))


def _empty_breakage_result(currency: str) -> dict:
	return {
		"recognized_count": 0,
		"total_breakage": 0.0,
		"currency": currency,
		"unconverted_currencies": [],
		"unconverted_totals": {},
		"totals_by_currency": [],
		"journal_entry": None,
		"journal_entries": [],
		"gift_cards": [],
	}
