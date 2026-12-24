# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

"""Scheduled background jobs for Commera Gift Cards."""

from __future__ import annotations

import frappe
from frappe.utils.data import get_datetime, now_datetime

from commera.gift_cards.emails import (
	EMAIL_RECEIVED,
	get_received_email_message_id,
	mark_notification_queued,
	send_gift_card_email,
	sync_gift_card_delivery_outcomes,
)
from commera.gift_cards.events import fire_gift_card_event
from commera.gift_cards.holds import expire_overdue_holds
from commera.gift_cards.ledger import STATUS_ACTIVE, STATUS_SCHEDULED, lock_gift_card
from commera.gift_cards.queries import GIFT_CARD_DOCTYPE
from commera.gift_cards.recipient import now_utc


def expire_gift_card_holds(as_of=None) -> list[str]:
	"""5-minute cron job: expire overdue Active checkout holds and free reserved balances."""
	return expire_overdue_holds(as_of=as_of)


def send_scheduled_gift_cards(as_of=None) -> list[str]:
	"""15-minute cron job: sync delivery outcomes, activate due Scheduled cards, and email recipients."""
	sync_gift_card_delivery_outcomes()
	cutoff = get_datetime(as_of) if as_of is not None else now_utc()
	due_names = frappe.get_all(
		GIFT_CARD_DOCTYPE,
		filters={
			"status": STATUS_SCHEDULED,
			"scheduled_send_at": ("<=", cutoff),
		},
		pluck="name",
		order_by="scheduled_send_at asc, name asc",
	)
	activated: list[str] = []
	for card_name in due_names:
		if activate_scheduled_gift_card(card_name, cutoff):
			activated.append(card_name)
	return activated


def activate_scheduled_gift_card(card_name: str, cutoff) -> bool:
	savepoint = f"gc_sched_{frappe.generate_hash(length=8)}"
	frappe.db.savepoint(savepoint)
	try:
		card = lock_gift_card(card_name)
		if card.status != STATUS_SCHEDULED:
			return False
		if not card.scheduled_send_at or get_datetime(card.scheduled_send_at) > cutoff:
			return False

		card.status = STATUS_ACTIVE
		sent = False
		if card.recipient_email:
			message_id = get_received_email_message_id(card.name)
			sent = send_gift_card_email(
				EMAIL_RECEIVED,
				card,
				card.recipient_email,
				include_secret_code=True,
				message_id=message_id,
			)
		if sent:
			mark_notification_queued(card, persist=False)
		card.save(ignore_permissions=True)
		fire_gift_card_event("gift_card_issued", card, note=card.note or None)
		return True
	except Exception:
		frappe.db.rollback(save_point=savepoint)
		frappe.log_error(
			title="Scheduled gift card delivery failed",
			reference_doctype=GIFT_CARD_DOCTYPE,
			reference_name=card_name,
		)
		return False
