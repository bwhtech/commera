# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

"""Gift card recipient attribute validation and buyer-timezone delivery scheduling."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import frappe
from frappe import _
from frappe.utils import validate_email_address
from frappe.utils.data import add_days, cint, cstr, getdate, today

from commera.gift_cards.checkout import get_gift_card_item_codes

MAX_RECIPIENT_NAME_LENGTH = 140
MAX_RECIPIENT_MESSAGE_LENGTH = 250
MAX_SCHEDULE_DAYS = 365
MIN_TIMEZONE_OFFSET = -840
MAX_TIMEZONE_OFFSET = 840
SCHEDULED_LOCAL_HOUR = 7

TRUTHY_STRINGS = frozenset({"1", "true", "yes", "on"})


def now_utc() -> datetime:
	"""Return current naive UTC datetime for comparing against stored UTC scheduled_send_at."""
	return datetime.now(UTC).replace(tzinfo=None)


def is_truthy_flag(value) -> bool:
	if isinstance(value, bool):
		return value
	if isinstance(value, int | float):
		return value != 0
	return cstr(value).strip().lower() in TRUTHY_STRINGS


def parse_timezone_offset(raw_offset) -> tuple[int, bool]:
	text = cstr(raw_offset).strip()
	if raw_offset is None or text == "":
		return 0, False
	try:
		offset = int(text)
	except (TypeError, ValueError):
		frappe.throw(_("Timezone offset must be a whole number of minutes."))
	if offset < MIN_TIMEZONE_OFFSET or offset > MAX_TIMEZONE_OFFSET:
		frappe.throw(
			_("Timezone offset must be between {0} and {1} minutes.").format(
				MIN_TIMEZONE_OFFSET, MAX_TIMEZONE_OFFSET
			)
		)
	return offset, True


def compute_scheduled_send_at_utc(send_on: date | str, timezone_offset: int = 0) -> datetime:
	"""Convert 07:00 local morning on `send_on` to naive UTC using JS getTimezoneOffset() minutes."""
	target_date = getdate(send_on)
	local_morning = datetime(target_date.year, target_date.month, target_date.day, SCHEDULED_LOCAL_HOUR, 0, 0)
	return local_morning + timedelta(minutes=int(timezone_offset))


def validate_recipient_attributes(
	raw_attributes: dict | str | None,
	*,
	require_future_window: bool = True,
) -> dict:
	"""Validate optional gift card recipient attributes and return normalized fields."""
	attributes = (
		frappe.parse_json(raw_attributes) if isinstance(raw_attributes, str) else (raw_attributes or {})
	)
	if not isinstance(attributes, dict):
		frappe.throw(_("Line attributes must be a JSON object."))

	send_to_recipient = 1 if is_truthy_flag(attributes.get("send_to_recipient")) else 0
	recipient_email = cstr(attributes.get("recipient_email")).strip()
	recipient_name = cstr(attributes.get("recipient_name")).strip()
	recipient_message = cstr(attributes.get("recipient_message")).strip()
	raw_send_on = cstr(attributes.get("send_on")).strip()
	offset, has_offset = parse_timezone_offset(attributes.get("timezone_offset"))

	if send_to_recipient and not recipient_email:
		frappe.throw(_("Enter a recipient email address to send this gift card as a gift."))

	if recipient_email:
		recipient_email = validate_email_address(recipient_email, throw=False)
		if not recipient_email:
			frappe.throw(_("Enter a valid recipient email address."))

	if len(recipient_name) > MAX_RECIPIENT_NAME_LENGTH:
		frappe.throw(_("Recipient name cannot exceed {0} characters.").format(MAX_RECIPIENT_NAME_LENGTH))

	if len(recipient_message) > MAX_RECIPIENT_MESSAGE_LENGTH:
		frappe.throw(_("Personal message cannot exceed {0} characters.").format(MAX_RECIPIENT_MESSAGE_LENGTH))

	reference_today = (now_utc() - timedelta(minutes=offset)).date() if has_offset else getdate(today())
	send_on_date = None
	if raw_send_on:
		try:
			send_on_date = getdate(raw_send_on)
		except Exception:
			frappe.throw(_("Enter a valid send date in YYYY-MM-DD format."))
		if require_future_window:
			max_date = getdate(add_days(reference_today, MAX_SCHEDULE_DAYS))
			if send_on_date < reference_today:
				frappe.throw(_("Send date cannot be in the past."))
			if send_on_date > max_date:
				frappe.throw(
					_("Send date cannot be more than {0} days in the future.").format(MAX_SCHEDULE_DAYS)
				)

	scheduled_send_at = None
	if send_to_recipient and send_on_date and send_on_date > reference_today:
		scheduled_send_at = compute_scheduled_send_at_utc(send_on_date, offset)

	return {
		"send_to_recipient": send_to_recipient,
		"recipient_email": recipient_email or None,
		"recipient_name": recipient_name or None,
		"recipient_message": recipient_message or None,
		"send_on": send_on_date if send_to_recipient else None,
		"recipient_timezone_offset": offset if (send_to_recipient and has_offset) else 0,
		"scheduled_send_at": scheduled_send_at,
	}


def validate_gift_card_line_attributes(
	lines: list, attribute_field: str = "attributes", *, require_future_window: bool = True
) -> None:
	"""Validate recipient attributes on any gift card line in a cart, quotation, or order."""
	if not lines:
		return
	gift_card_codes = get_gift_card_item_codes(
		[row.get("item_code") for row in lines if row.get("item_code")]
	)
	if not gift_card_codes:
		return
	for row in lines:
		if cint(row.get("commera_is_gift_card")) or cstr(row.get("item_code")) in gift_card_codes:
			raw = row.get(attribute_field)
			if raw:
				validate_recipient_attributes(raw, require_future_window=require_future_window)


def validate_doc_gift_card_recipients(doc, method=None) -> None:
	"""Validate recipient attributes on draft quotations and orders before saving.
	A send date can pass before the payment settles, so only the cart and checkout start check it."""
	if cint(doc.get("docstatus")) != 0:
		return
	validate_gift_card_line_attributes(
		doc.get("items") or [], attribute_field="custom_line_attributes", require_future_window=False
	)
