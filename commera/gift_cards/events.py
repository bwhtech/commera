# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

"""Strictly masked lifecycle event payloads and bus dispatch for Commera Gift Cards."""

from __future__ import annotations

import frappe
from frappe.utils.data import cstr, flt

from commera.gift_cards.codes import mask_gift_card_code
from commera.gift_cards.queries import GIFT_CARD_DOCTYPE, get_currency_precision

EVENT_CARD_FIELDS = (
	"name",
	"last_characters",
	"status",
	"source",
	"initial_value",
	"balance",
	"currency",
	"customer",
	"sales_order",
	"expires_on",
	"recipient_email",
)
FORBIDDEN_PAYLOAD_KEYS = frozenset({"code", "code_secret", "code_hash", "public_token"})


def fire_gift_card_event(
	event: str,
	card,
	*,
	key: str | None = None,
	repeatable: bool = False,
	**extra,
) -> None:
	"""Emit a strictly masked gift card lifecycle event onto Commera's event bus."""
	from commera.automation.events import COMMERA_EVENT_BRIDGE
	from commera.events.plugin_events import fire_event, get_handlers

	if event not in COMMERA_EVENT_BRIDGE and not get_handlers("commera_events", event):
		return

	card_row = resolve_card_row(card)
	if not card_row:
		return

	payload = build_gift_card_event_payload(card_row, **extra)
	fire_event(
		event,
		GIFT_CARD_DOCTYPE,
		card_row.name,
		data=payload,
		key=key,
		repeatable=repeatable,
	)


def build_gift_card_event_payload(card_row, **extra) -> dict:
	"""Build a non-secret event payload from allowlisted gift card fields only."""
	precision = get_currency_precision(card_row.get("currency"))
	payload = {
		"gift_card": cstr(card_row.get("name")),
		"masked_code": mask_gift_card_code(card_row.get("last_characters")),
		"last_characters": cstr(card_row.get("last_characters")),
		"status": cstr(card_row.get("status")),
		"source": cstr(card_row.get("source")),
		"initial_value": flt(card_row.get("initial_value"), precision),
		"balance": flt(card_row.get("balance"), precision),
		"currency": cstr(card_row.get("currency")),
		"customer": card_row.get("customer") or None,
		"sales_order": card_row.get("sales_order") or None,
		"expires_on": cstr(card_row.get("expires_on")) if card_row.get("expires_on") else None,
		"recipient_email": card_row.get("recipient_email") or None,
	}
	for field, value in extra.items():
		if field in FORBIDDEN_PAYLOAD_KEYS:
			continue
		payload[field] = value
	return payload


def resolve_card_row(card) -> frappe._dict | None:
	if isinstance(card, str):
		return frappe.db.get_value(GIFT_CARD_DOCTYPE, card, EVENT_CARD_FIELDS, as_dict=True)
	if card is None:
		return None
	if hasattr(card, "doctype") or all(field in card for field in EVENT_CARD_FIELDS):
		return frappe._dict({field: card.get(field) for field in EVENT_CARD_FIELDS})
	card_name = cstr(card.get("name")).strip()
	if not card_name:
		return None
	return frappe.db.get_value(GIFT_CARD_DOCTYPE, card_name, EVENT_CARD_FIELDS, as_dict=True)
