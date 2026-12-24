# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

"""Core gift card ledger service: issuance, metadata updates, and public entry-point re-exports."""

from __future__ import annotations

from datetime import timedelta

import frappe
from frappe import _
from frappe.utils.data import (
	add_days,
	add_months,
	add_years,
	cint,
	cstr,
	flt,
	get_datetime,
	getdate,
	now_datetime,
	today,
)

from commera.gift_cards.accounting import (
	SETTINGS_DOCTYPE,
	ensure_gift_card_accounting,
	post_manual_issue_journal_entry,
)
from commera.gift_cards.adjustments import credit_gift_card, debit_gift_card
from commera.gift_cards.codes import (
	format_gift_card_code,
	generate_gift_card_code,
	generate_public_token,
	get_last_characters,
	hash_gift_card_code,
	validate_custom_code,
)
from commera.gift_cards.events import fire_gift_card_event
from commera.gift_cards.ledger import (
	STATUS_ACTIVE,
	STATUS_DISABLED,
	STATUS_EXPIRED,
	STATUS_SCHEDULED,
	append_transaction,
	find_idempotent_issue,
	lock_gift_card,
)
from commera.gift_cards.lifecycle import (
	disable_gift_card,
	expire_overdue_gift_cards,
	freeze_gift_card,
	unfreeze_gift_card,
)
from commera.gift_cards.queries import GIFT_CARD_DOCTYPE, get_gift_card_detail
from commera.gift_cards.recipient import (
	compute_scheduled_send_at_utc,
	now_utc,
	parse_timezone_offset,
)
from commera.store_config import get_store_company, get_store_currency

MAX_CODE_GENERATION_ATTEMPTS = 5
RECIPIENT_EDITABLE_FIELDS = (
	"send_to_recipient",
	"recipient_name",
	"recipient_email",
	"recipient_message",
	"send_on",
	"recipient_timezone_offset",
	"scheduled_send_at",
)

__all__ = [
	"credit_gift_card",
	"debit_gift_card",
	"disable_gift_card",
	"expire_overdue_gift_cards",
	"freeze_gift_card",
	"issue_gift_card",
	"unfreeze_gift_card",
	"update_gift_card",
]


def issue_gift_card(
	initial_value: float,
	*,
	currency: str | None = None,
	company: str | None = None,
	source: str = "Manual",
	code: str | None = None,
	customer: str | None = None,
	purchaser_email: str | None = None,
	expires_on: str | None = None,
	note: str | None = None,
	send_to_recipient: int | bool = 0,
	recipient_name: str | None = None,
	recipient_email: str | None = None,
	recipient_message: str | None = None,
	send_on: str | None = None,
	recipient_timezone_offset: int | None = None,
	scheduled_send_at: str | None = None,
	template_suffix: str | None = None,
	sales_order: str | None = None,
	sales_order_item: str | None = None,
	item_code: str | None = None,
	unit_index: int = 0,
	post_gl: int | bool | None = None,
	offset_account: str | None = None,
	idempotency_key: str | None = None,
) -> dict:
	settings = frappe.get_cached_doc(SETTINGS_DOCTYPE)
	resolved_company = company or get_store_company()
	if not resolved_company:
		frappe.throw(_("Set a company in store settings before issuing gift cards."))
	resolved_currency = currency or get_store_currency(resolved_company)
	amount = flt(initial_value, 2)
	if amount <= 0:
		frappe.throw(_("Initial value must be greater than zero."))
	if existing_card := find_idempotent_issue(idempotency_key, amount, resolved_currency):
		return {"gift_card": get_gift_card_detail(existing_card), "code": None}
	if source == "Manual" and flt(settings.max_issue_amount) > 0 and amount > flt(settings.max_issue_amount):
		frappe.throw(
			_("Gift card amount cannot exceed the maximum issue limit of {0}.").format(
				flt(settings.max_issue_amount, 2)
			)
		)

	formatted_code, code_hash, last_characters = prepare_gift_card_code(code)
	resolved_expiry = resolve_expiry_date(expires_on, settings)
	is_recipient = cint(send_to_recipient)
	resolved_send_on, resolved_offset, resolved_scheduled_at, is_scheduled = resolve_delivery_schedule(
		is_recipient,
		send_on,
		recipient_timezone_offset,
		scheduled_send_at,
	)
	status = STATUS_SCHEDULED if is_scheduled else STATUS_ACTIVE

	card = frappe.get_doc(
		{
			"doctype": GIFT_CARD_DOCTYPE,
			"code_hash": code_hash,
			"code_secret": formatted_code,
			"last_characters": last_characters,
			"public_token": generate_public_token(),
			"status": status,
			"source": source,
			"company": resolved_company,
			"currency": resolved_currency,
			"initial_value": amount,
			"balance": amount,
			"reserved_amount": 0.0,
			"expires_on": resolved_expiry,
			"customer": customer or None,
			"purchaser_email": cstr(purchaser_email).strip() or None,
			"send_to_recipient": is_recipient,
			"recipient_name": cstr(recipient_name).strip() or None,
			"recipient_email": cstr(recipient_email).strip() or None,
			"recipient_message": cstr(recipient_message).strip() or None,
			"send_on": resolved_send_on,
			"recipient_timezone_offset": resolved_offset,
			"scheduled_send_at": resolved_scheduled_at,
			"template_suffix": cstr(template_suffix).strip() or None,
			"sales_order": sales_order or None,
			"sales_order_item": sales_order_item or None,
			"item_code": item_code or None,
			"unit_index": cint(unit_index),
			"note": cstr(note).strip() or None,
		}
	)
	card.insert()

	journal_entry = None
	if should_post_issue_gl(source, post_gl, settings):
		ensure_gift_card_accounting(resolved_company)
		journal_entry = post_manual_issue_journal_entry(
			card, amount, expense_account=offset_account, note=note
		)
		card.db_set("issue_journal_entry", journal_entry, update_modified=False)

	transaction = append_transaction(
		card.name,
		card.currency,
		transaction_type="Issue",
		amount=amount,
		balance_after=amount,
		reference_doctype="Sales Order" if sales_order else None,
		reference_name=sales_order or None,
		journal_entry=journal_entry,
		idempotency_key=idempotency_key,
		note=note,
	)
	if card.status == STATUS_ACTIVE:
		fire_gift_card_event("gift_card_issued", card, transaction=transaction.name, note=card.note or None)
	return {"gift_card": get_gift_card_detail(card.name), "code": formatted_code}


def update_gift_card(name: str, values: dict) -> dict:
	card = lock_gift_card(name)
	if card.status == STATUS_DISABLED:
		frappe.throw(_("Disabled gift cards cannot be updated."))

	retrying_failed_delivery = False
	if any(field in values for field in RECIPIENT_EDITABLE_FIELDS):
		from commera.gift_cards.emails import can_edit_gift_card_recipient

		if not can_edit_gift_card_recipient(card):
			frappe.throw(_("Recipient details cannot be changed after the notification has been sent."))
		retrying_failed_delivery = bool(card.notification_sent_at)

	was_scheduled = card.status == STATUS_SCHEDULED
	if "expires_on" in values:
		new_expiry = getdate(values["expires_on"]) if cstr(values["expires_on"]).strip() else None
		if new_expiry and new_expiry < getdate(today()):
			frappe.throw(_("Expiry date cannot be in the past."))
		card.expires_on = new_expiry
		if card.status == STATUS_EXPIRED and not card.breakage_journal_entry and flt(card.balance, 2) > 0:
			card.status = STATUS_ACTIVE
	if "customer" in values:
		card.customer = cstr(values["customer"]).strip() or None
	if "note" in values:
		card.note = cstr(values["note"]).strip() or None
	if "template_suffix" in values:
		card.template_suffix = cstr(values["template_suffix"]).strip() or None

	apply_recipient_updates(card, values)
	if retrying_failed_delivery and card.status == STATUS_SCHEDULED:
		card.notification_sent_at = None
		card.notification_delivery_state = None
	card.save()

	if was_scheduled and card.status == STATUS_ACTIVE:
		if cint(card.send_to_recipient) and card.recipient_email and not card.notification_sent_at:
			from commera.gift_cards.emails import (
				EMAIL_RECEIVED,
				get_received_email_message_id,
				mark_notification_queued,
				send_gift_card_email,
			)

			message_id = get_received_email_message_id(card.name)
			if send_gift_card_email(
				EMAIL_RECEIVED,
				card,
				card.recipient_email,
				include_secret_code=True,
				message_id=message_id,
			):
				mark_notification_queued(card)
		fire_gift_card_event("gift_card_issued", card, note=card.note or None)

	fire_gift_card_event("gift_card_updated", card, repeatable=True, note=card.note or None)
	return get_gift_card_detail(card.name)


def apply_recipient_updates(card, values: dict) -> None:
	if "send_to_recipient" in values:
		card.send_to_recipient = cint(values["send_to_recipient"])
	for field in ("recipient_name", "recipient_email", "recipient_message"):
		if field in values:
			card.set(field, cstr(values[field]).strip() or None)
	if "send_on" in values:
		card.send_on = getdate(values["send_on"]) if cstr(values["send_on"]).strip() else None
	if "recipient_timezone_offset" in values:
		offset, _has_offset = parse_timezone_offset(values["recipient_timezone_offset"])
		card.recipient_timezone_offset = offset

	schedule_fields_touched = any(
		field in values
		for field in ("send_to_recipient", "send_on", "recipient_timezone_offset", "scheduled_send_at")
	)
	if not schedule_fields_touched:
		return

	if "scheduled_send_at" in values:
		explicit_scheduled = (
			get_datetime(values["scheduled_send_at"]) if cstr(values["scheduled_send_at"]).strip() else None
		)
		card.scheduled_send_at = explicit_scheduled
		is_scheduled = bool(
			cint(card.send_to_recipient) and explicit_scheduled and explicit_scheduled > now_utc()
		)
	else:
		raw_offset = (
			values["recipient_timezone_offset"]
			if "recipient_timezone_offset" in values
			else (card.recipient_timezone_offset if cint(card.recipient_timezone_offset) != 0 else None)
		)
		send_on_date, offset, scheduled_at, is_scheduled = resolve_delivery_schedule(
			cint(card.send_to_recipient),
			card.send_on,
			raw_offset,
			None,
		)
		card.send_on = send_on_date
		card.recipient_timezone_offset = offset
		card.scheduled_send_at = scheduled_at

	if is_scheduled and card.status == STATUS_ACTIVE:
		card.status = STATUS_SCHEDULED
	elif not is_scheduled and card.status == STATUS_SCHEDULED:
		card.status = STATUS_ACTIVE


def prepare_gift_card_code(custom_code: str | None) -> tuple[str, str, str]:
	if cstr(custom_code).strip():
		normalized = validate_custom_code(custom_code)
		code_hash = hash_gift_card_code(normalized)
		if frappe.db.exists(GIFT_CARD_DOCTYPE, {"code_hash": code_hash}):
			frappe.throw(_("A gift card with this code already exists."))
		return format_gift_card_code(normalized), code_hash, get_last_characters(normalized)

	for _attempt in range(MAX_CODE_GENERATION_ATTEMPTS):
		generated = generate_gift_card_code()
		code_hash = hash_gift_card_code(generated)
		if not frappe.db.exists(GIFT_CARD_DOCTYPE, {"code_hash": code_hash}):
			return generated, code_hash, get_last_characters(generated)
	frappe.throw(_("Could not generate a unique gift card code. Please try again."))


def resolve_expiry_date(expires_on: str | None, settings):
	today_date = getdate(today())
	if expires_on:
		parsed = getdate(expires_on)
		if parsed < today_date:
			frappe.throw(_("Expiry date cannot be in the past."))
		return parsed
	if settings.default_expiry_policy != "After Duration":
		return None
	value = cint(settings.default_expiry_value)
	if value <= 0:
		return None
	if settings.default_expiry_unit == "Days":
		return add_days(today_date, value)
	if settings.default_expiry_unit == "Months":
		return add_months(today_date, value)
	if settings.default_expiry_unit == "Years":
		return add_years(today_date, value)
	return None


def resolve_delivery_schedule(
	send_to_recipient: int,
	send_on: str | None,
	recipient_timezone_offset: int | None,
	explicit_scheduled_send_at: str | None,
):
	if not send_to_recipient:
		return None, 0, None, False

	offset, has_offset = parse_timezone_offset(recipient_timezone_offset)
	send_on_date = getdate(send_on) if cstr(send_on).strip() else None

	if explicit_scheduled_send_at:
		scheduled_at = get_datetime(explicit_scheduled_send_at)
		return send_on_date, offset, scheduled_at, scheduled_at > now_utc()

	if not send_on_date:
		return None, offset, None, False

	reference_today = (now_utc() - timedelta(minutes=offset)).date() if has_offset else getdate(today())
	if send_on_date > reference_today:
		scheduled_at = compute_scheduled_send_at_utc(send_on_date, offset)
		return send_on_date, offset, scheduled_at, True

	return send_on_date, offset, None, False


def should_post_issue_gl(source: str, post_gl: int | bool | None, settings) -> bool:
	if post_gl is not None:
		return bool(cint(post_gl))
	return source in ("Manual", "Automation") and bool(cint(settings.post_gl_on_manual_issue))
