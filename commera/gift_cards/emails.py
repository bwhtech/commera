# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

"""Transactional email delivery state machine and merchant resend actions for Gift Cards."""

from __future__ import annotations

import operator
import re
from functools import reduce
from urllib.parse import quote, urljoin

import frappe
from frappe import _
from frappe.email.doctype.email_account.email_account import EmailAccount
from frappe.query_builder import Order
from frappe.translate import print_language
from frappe.utils import add_days, cint, cstr, flt, formatdate, now_datetime, today

from commera.emails.notifications import (
	deliver_customer_email,
	get_brand_context,
	get_portal_user_email,
	is_customer_email_enabled,
	send_customer_email,
)
from commera.gift_cards.codes import get_gift_card_secret_code, mask_gift_card_code
from commera.gift_cards.ledger import get_currency_precision
from commera.gift_cards.queries import GIFT_CARD_DOCTYPE
from commera.localization import Language, StorefrontLanguages
from commera.localization.formatter import NO_BREAK_SPACE, Formatter, email_money
from commera.orders.access import get_order_email_origin, get_order_link, set_order_access_key
from commera.platform.store_config import CURRENCY_SIGNS, get_store_company, get_store_currency
from commera.shop_themes.doctype.shop_theme.shop_theme import get_theme_context, resolve_active_theme
from commera.storefront.access import get_store_name

HEX_COLOR = re.compile(r"#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})")

EMAIL_ISSUED = "gift_card_issued"
EMAIL_RECEIVED = "gift_card_received"
EMAIL_BUYER_RECEIPT = "gift_card_buyer_receipt"
RESEND_TARGETS = ("recipient", "customer")
DELIVERY_STATUS_SCHEDULED = "scheduled"
DELIVERY_STATUS_QUEUED = "queued"
DELIVERY_STATUS_SENT = "sent"
DELIVERY_STATUS_FAILED = "failed"
DELIVERY_STATUS_RESEND_FAILED = "resend_failed"
DELIVERY_STATUS_CREATED = "created"
PENDING_EMAIL_QUEUE_STATUSES = ("Not Sent", "Sending")
FAILED_EMAIL_QUEUE_STATUSES = ("Error", "Expired", "Partially Errored")

# Canonical RFC-5322-safe prefixes owned solely by this module.
CODE_DELIVERY_PREFIX = "gc-code-"
RECIPIENT_DELIVERY_PREFIX = "gc-code-received-"
ISSUED_DELIVERY_PREFIX = "gc-code-issued-"
BUYER_RECEIPT_PREFIX = "gc-receipt-"


def deliver_card_code(
	card,
	*,
	recipient: str | None = None,
	email_key: str | None = None,
	language: str | None = None,
	force: bool = False,
	persist: bool = True,
	is_resend: bool = False,
) -> bool:
	"""Queue a code-bearing gift card email using canonical IDs and record queued state atomically."""
	resolved_key, resolved_recipient = resolve_code_delivery_target(
		card, email_key=email_key, recipient=recipient
	)
	if not resolved_recipient:
		return False
	if is_resend:
		sync_card_delivery_outcome(card)
	message_id = build_canonical_message_id(resolved_key, card.name, is_resend=is_resend)
	sent = _send_gift_card_email(
		resolved_key,
		card,
		resolved_recipient,
		include_secret_code=True,
		language=language,
		force=force,
		message_id=message_id,
	)
	if sent:
		_mark_notification_queued(card, persist=persist)
	return sent


def deliver_issue_email_safe(
	card,
	*,
	language: str | None = None,
	require_target: bool = False,
) -> str | None:
	"""Attempt immediate code delivery inside a savepoint; return a non-fatal warning on failure."""
	if card.status == "Scheduled":
		return None
	email_key, recipient = resolve_code_delivery_target(card)
	if not recipient:
		if not require_target:
			return None
		reason = (
			_("This gift card does not have a recipient email address.")
			if cint(card.send_to_recipient)
			else _("This gift card does not have a customer email address.")
		)
		return _("Gift card was issued, but the email could not be sent: {0}").format(reason)
	if not is_customer_email_enabled(email_key):
		return None
	if not has_outgoing_email_ready():
		reason = _(
			"Outgoing email is not configured. Configure an outgoing email account to send gift card emails."
		)
		return _("Gift card was issued, but the email could not be sent: {0}").format(reason)

	savepoint = f"gc_issue_mail_{frappe.generate_hash(length=8)}"
	frappe.db.savepoint(savepoint)
	try:
		deliver_card_code(
			card,
			recipient=recipient,
			email_key=email_key,
			language=language,
			force=False,
			persist=True,
		)
		return None
	except Exception as exc:
		frappe.db.rollback(save_point=savepoint)
		frappe.log_error(
			title="Gift card issuance email failed",
			reference_doctype=GIFT_CARD_DOCTYPE,
			reference_name=card.name,
		)
		return _("Gift card was issued, but the email could not be sent: {0}").format(cstr(exc))


def send_purchase_emails_for_card(card_name: str) -> None:
	card = frappe.get_doc(GIFT_CARD_DOCTYPE, card_name)
	if card.status == "Disabled":
		return
	language = get_card_language(card)
	customer_email = get_customer_email_for_card(card)

	if cint(card.send_to_recipient):
		received_queued = False
		if card.status != "Scheduled" and card.recipient_email and not card.notification_sent_at:
			received_queued = deliver_card_code(
				card,
				recipient=card.recipient_email,
				email_key=EMAIL_RECEIVED,
				language=language,
				persist=True,
			)
		delivery_status = DELIVERY_STATUS_QUEUED if received_queued else get_card_delivery_status(card)
		if customer_email:
			_send_gift_card_email(
				EMAIL_BUYER_RECEIPT,
				card,
				customer_email,
				include_secret_code=False,
				language=language,
				message_id=build_canonical_message_id(EMAIL_BUYER_RECEIPT, card.name),
				delivery_status=delivery_status,
			)
		return

	if customer_email and not card.notification_sent_at:
		deliver_card_code(
			card,
			recipient=customer_email,
			email_key=EMAIL_ISSUED,
			language=language,
			persist=True,
		)


def send_gift_card_purchase_emails(gift_card_names: list[str]) -> None:
	"""Post-commit job entry point delivering initial purchase and buyer receipt emails."""
	for card_name in gift_card_names or []:
		savepoint = f"gc_email_{frappe.generate_hash(length=8)}"
		frappe.db.savepoint(savepoint)
		try:
			send_purchase_emails_for_card(card_name)
		except Exception:
			frappe.db.rollback(save_point=savepoint)
			frappe.log_error(
				title="Gift card purchase email failed",
				reference_doctype=GIFT_CARD_DOCTYPE,
				reference_name=card_name,
			)


def resend_gift_card_notification(name: str, target: str = "recipient") -> dict:
	"""Resend a gift card notification email to the recipient or purchasing customer."""
	normalized_target = cstr(target).strip().lower()
	if normalized_target not in RESEND_TARGETS:
		frappe.throw(_("Notification target must be recipient or customer."))
	if not frappe.db.exists(GIFT_CARD_DOCTYPE, name):
		frappe.throw(_("Gift card {0} not found.").format(name), frappe.DoesNotExistError)

	card = frappe.get_doc(GIFT_CARD_DOCTYPE, name)
	if card.status == "Disabled":
		frappe.throw(_("Cannot send notification for a disabled gift card."))

	language = get_card_language(card)
	if normalized_target == "recipient":
		if card.status == "Scheduled":
			frappe.throw(
				_("This gift card is scheduled for future delivery and cannot be sent to the recipient yet.")
			)
		if not cstr(card.recipient_email).strip():
			frappe.throw(_("This gift card does not have a recipient email address."))
		sent = deliver_card_code(
			card,
			recipient=card.recipient_email,
			email_key=EMAIL_RECEIVED,
			language=language,
			force=True,
			persist=True,
			is_resend=True,
		)
		_require_email_sent(sent)
		return {
			"gift_card": card.name,
			"target": normalized_target,
			"email": EMAIL_RECEIVED,
			"recipient": card.recipient_email,
		}

	customer_email = get_customer_email_for_card(card)
	if not customer_email:
		frappe.throw(_("This gift card does not have a customer email address."))

	if cint(card.send_to_recipient) and cstr(card.recipient_email).strip():
		sent = _send_gift_card_email(
			EMAIL_BUYER_RECEIPT,
			card,
			customer_email,
			include_secret_code=False,
			language=language,
			force=True,
			message_id=build_canonical_message_id(EMAIL_BUYER_RECEIPT, card.name, is_resend=True),
			delivery_status=get_card_delivery_status(card),
		)
		_require_email_sent(sent)
		return {
			"gift_card": card.name,
			"target": normalized_target,
			"email": EMAIL_BUYER_RECEIPT,
			"recipient": customer_email,
		}

	sent = deliver_card_code(
		card,
		recipient=customer_email,
		email_key=EMAIL_ISSUED,
		language=language,
		force=True,
		persist=True,
		is_resend=True,
	)
	_require_email_sent(sent)
	return {
		"gift_card": card.name,
		"target": normalized_target,
		"email": EMAIL_ISSUED,
		"recipient": customer_email,
	}


def sync_card_delivery_outcome(card) -> bool:
	"""Persist Sent and Failed Email Queue outcomes onto Commera Gift Card ahead of queue retention."""
	card_name = _card_field(card, "name")
	if not card_name:
		return False
	delivered_at = _card_field(card, "notification_delivered_at")
	sent_at = _card_field(card, "notification_sent_at")
	persisted_state = cstr(_card_field(card, "notification_delivery_state")).strip().lower()
	updates: dict = {}

	if not delivered_at and has_code_delivery_with_statuses(card, ("Sent",)):
		delivered_at = sent_at or now_datetime()
		updates["notification_delivered_at"] = delivered_at

	queue_status = get_latest_notification_queue_status(card)
	if queue_status in FAILED_EMAIL_QUEUE_STATUSES:
		if persisted_state != DELIVERY_STATUS_FAILED:
			updates["notification_delivery_state"] = DELIVERY_STATUS_FAILED
	elif queue_status == "Sent":
		if persisted_state != DELIVERY_STATUS_SENT:
			updates["notification_delivery_state"] = DELIVERY_STATUS_SENT
	elif queue_status == "Cancelled":
		if persisted_state:
			updates["notification_delivery_state"] = ""
	elif queue_status in PENDING_EMAIL_QUEUE_STATUSES:
		if persisted_state != DELIVERY_STATUS_QUEUED:
			updates["notification_delivery_state"] = DELIVERY_STATUS_QUEUED
	elif (
		not delivered_at
		and sent_at
		and persisted_state not in (DELIVERY_STATUS_FAILED, DELIVERY_STATUS_QUEUED)
	):
		# Keep delivered lock for cards with notification_sent_at after queue rows age out.
		delivered_at = sent_at
		updates["notification_delivered_at"] = delivered_at
		updates["notification_delivery_state"] = DELIVERY_STATUS_SENT

	if not updates:
		return False
	frappe.db.set_value(GIFT_CARD_DOCTYPE, card_name, updates, update_modified=False)
	for key, value in updates.items():
		if isinstance(card, dict):
			card[key] = value
		else:
			setattr(card, key, value)
	return True


def sync_gift_card_delivery_outcomes() -> int:
	"""Batch-persist terminal Sent and Failed Email Queue outcomes before Frappe's 30-day queue purge."""
	card_table = frappe.qb.DocType(GIFT_CARD_DOCTYPE)
	email_queue = frappe.qb.DocType("Email Queue")
	message_match = _build_prefix_match(email_queue, CODE_DELIVERY_PREFIX)
	terminal_statuses = ("Sent", *FAILED_EMAIL_QUEUE_STATUSES, "Cancelled")
	rows = (
		frappe.qb.from_(card_table)
		.inner_join(email_queue)
		.on(
			(email_queue.reference_doctype == GIFT_CARD_DOCTYPE)
			& (email_queue.reference_name == card_table.name)
		)
		.select(
			card_table.name,
			card_table.status,
			card_table.send_to_recipient,
			card_table.notification_sent_at,
			card_table.notification_delivered_at,
			card_table.notification_delivery_state,
		)
		.where(
			message_match
			& email_queue.status.isin(terminal_statuses)
			& (
				(card_table.notification_delivered_at.isnull() & (email_queue.status == "Sent"))
				| card_table.notification_delivery_state.isnull()
				| (card_table.notification_delivery_state == "")
				| (card_table.notification_delivery_state == DELIVERY_STATUS_QUEUED)
				| (
					(card_table.notification_delivery_state == DELIVERY_STATUS_SENT)
					& email_queue.status.isin(FAILED_EMAIL_QUEUE_STATUSES)
				)
				| (
					(card_table.notification_delivery_state == DELIVERY_STATUS_FAILED)
					& (email_queue.status == "Sent")
				)
			)
		)
		.distinct()
		.run(as_dict=True)
	)
	return sum(1 for row in rows if sync_card_delivery_outcome(row))


def can_edit_gift_card_recipient(card, *, delivery_status: str | None = None) -> bool:
	if _card_field(card, "status") == "Disabled":
		return False
	if _card_field(card, "notification_delivered_at"):
		return False
	if has_code_delivery_with_statuses(card, ("Sent", *PENDING_EMAIL_QUEUE_STATUSES)):
		return False
	if not _card_field(card, "notification_sent_at"):
		return True
	resolved = delivery_status or get_card_delivery_status(card)
	return resolved == DELIVERY_STATUS_FAILED


def get_card_delivery_status(card) -> str:
	if _card_field(card, "status") == "Scheduled":
		return DELIVERY_STATUS_SCHEDULED
	delivered_at = _card_field(card, "notification_delivered_at")
	queue_status = get_latest_notification_queue_status(card)
	if queue_status in PENDING_EMAIL_QUEUE_STATUSES:
		return DELIVERY_STATUS_QUEUED
	if queue_status in FAILED_EMAIL_QUEUE_STATUSES:
		was_delivered = bool(delivered_at) or has_code_delivery_with_statuses(card, ("Sent",))
		return DELIVERY_STATUS_RESEND_FAILED if was_delivered else DELIVERY_STATUS_FAILED
	if queue_status == "Cancelled":
		return DELIVERY_STATUS_SENT if delivered_at else DELIVERY_STATUS_CREATED
	if queue_status == "Sent":
		return DELIVERY_STATUS_SENT
	persisted_state = cstr(_card_field(card, "notification_delivery_state")).strip().lower()
	if persisted_state == DELIVERY_STATUS_FAILED:
		return DELIVERY_STATUS_RESEND_FAILED if delivered_at else DELIVERY_STATUS_FAILED
	if delivered_at or persisted_state == DELIVERY_STATUS_SENT:
		return DELIVERY_STATUS_SENT
	if persisted_state == DELIVERY_STATUS_QUEUED:
		return DELIVERY_STATUS_QUEUED
	if _card_field(card, "notification_sent_at"):
		return DELIVERY_STATUS_SENT
	return DELIVERY_STATUS_CREATED


def build_buyer_receipt_presentation(
	*,
	recipient_display: str,
	brand_name: str,
	delivery_status: str,
	is_scheduled: bool,
	recipient_email_enabled: bool,
	send_on_display: str,
	support_email: str,
) -> dict:
	"""Pre-compute buyer-receipt intro, delivery row, and CTA priority in Python."""
	support_is_primary = False
	if delivery_status == DELIVERY_STATUS_SCHEDULED and send_on_display:
		if recipient_email_enabled:
			intro = _("Your gift card for {0} is scheduled for {1}.").format(
				recipient_display, send_on_display
			)
			delivery_label = _("Sends on")
		else:
			intro = _("Your gift card for {0} activates on {1}.").format(recipient_display, send_on_display)
			delivery_label = _("Activates on")
		delivery_value = send_on_display
	elif delivery_status == DELIVERY_STATUS_QUEUED:
		intro = _("Your gift card for {0} is on its way.").format(recipient_display)
		delivery_label = _("Delivery")
		delivery_value = _("Sending shortly")
	elif delivery_status == DELIVERY_STATUS_SENT:
		intro = _("Your gift card has been sent to {0}.").format(recipient_display)
		delivery_label = _("Delivery")
		delivery_value = _("Sent")
	elif delivery_status == DELIVERY_STATUS_RESEND_FAILED:
		support_is_primary = bool(support_email)
		if support_email:
			intro = _(
				"Your gift card was already sent to {0}, but the latest resend couldn't be delivered. "
				"Please contact {1} at {2} for help."
			).format(recipient_display, brand_name, support_email)
		else:
			intro = _(
				"Your gift card was already sent to {0}, but the latest resend couldn't be delivered. "
				"Please contact {1} for help."
			).format(recipient_display, brand_name)
		delivery_label = _("Delivery")
		delivery_value = _("Resend failed")
	elif delivery_status == DELIVERY_STATUS_FAILED:
		support_is_primary = bool(support_email)
		if support_email:
			intro = _(
				"We couldn't deliver your gift card to {0} yet. Please contact {1} at {2} for help."
			).format(recipient_display, brand_name, support_email)
		else:
			intro = _("We couldn't deliver your gift card to {0} yet. Please contact {1} for help.").format(
				recipient_display, brand_name
			)
		delivery_label = _("Delivery")
		delivery_value = _("Delivery failed")
	else:
		intro = _("Your gift card for {0} is ready.").format(recipient_display)
		delivery_label = _("Delivery")
		delivery_value = _("Ready")

	return {
		"intro": intro,
		"delivery_label": delivery_label,
		"delivery_value": delivery_value,
		"support_is_primary": support_is_primary,
		"support_mailto": f"mailto:{support_email}" if support_email else "",
	}


def build_gift_card_email_context(
	card,
	*,
	include_secret_code: bool = True,
	include_card_url: bool | None = None,
	language: str | None = None,
	delivery_status: str | None = None,
) -> dict:
	resolved_language = language or get_card_language(card)
	resolved_delivery_status = delivery_status or get_card_delivery_status(card)
	allow_card_url = include_secret_code if include_card_url is None else include_card_url
	brand = get_gift_card_brand(card.company, origin=get_order_email_origin())
	store_name = brand["name"] or get_store_name()
	sender_name = get_card_sender_name(card, store_name)
	first_name = sender_name.split(" ")[0] if sender_name and sender_name != store_name else ""
	secret_code = get_gift_card_secret_code(card.name) if include_secret_code else None
	last_characters = cstr(card.last_characters).strip()[-4:]
	masked_code = mask_gift_card_code(last_characters)
	expires_display = format_email_date(card.expires_on, resolved_language) if card.expires_on else ""
	send_on_display = format_email_date(card.send_on, resolved_language) if card.send_on else ""
	recipient_label = (
		f"{card.recipient_name} ({card.recipient_email})"
		if card.recipient_name and card.recipient_email
		else (card.recipient_name or card.recipient_email or "")
	)
	order_url = get_card_order_url(card, resolved_language) if not allow_card_url else None
	support_email = get_store_support_email(card.company)
	recipient_email_enabled = bool(is_customer_email_enabled(EMAIL_RECEIVED))
	is_scheduled = card.status == "Scheduled"
	precision = get_currency_precision(card.currency)

	gift_card_context = {
		"name": card.name,
		"code": secret_code,
		"last_characters": last_characters,
		"masked_code": masked_code,
		"initial_value": flt(card.initial_value, precision),
		"initial_value_display": format_email_money(card.initial_value, card.currency, resolved_language),
		"balance": flt(card.balance, precision),
		"currency": card.currency,
		"status": card.status,
		"is_scheduled": is_scheduled,
		"delivery_status": resolved_delivery_status,
		"recipient_email_enabled": recipient_email_enabled,
		"expires_on": cstr(card.expires_on) if card.expires_on else None,
		"expires_on_display": expires_display,
		"send_on": cstr(card.send_on) if card.send_on else None,
		"send_on_display": send_on_display,
		"recipient_name": card.recipient_name or "",
		"recipient_email": card.recipient_email or "",
		"recipient_label": recipient_label,
		"recipient_message": card.recipient_message or "",
		"sales_order": card.sales_order or "",
		"order_url": order_url,
	}
	if allow_card_url:
		gift_card_context["url"] = get_gift_card_url(card.public_token, resolved_language)
	return {
		"brand": brand,
		"store_name": store_name,
		"support_email": support_email,
		"first_name": first_name,
		"sender_name": sender_name,
		"recipient_name": card.recipient_name or "",
		"order_url": order_url,
		"gift_card": gift_card_context,
		"buyer_receipt": build_buyer_receipt_presentation(
			recipient_display=card.recipient_name or card.recipient_email or "",
			brand_name=brand["name"] or store_name,
			delivery_status=resolved_delivery_status,
			is_scheduled=is_scheduled,
			recipient_email_enabled=recipient_email_enabled,
			send_on_display=send_on_display,
			support_email=support_email,
		),
	}


def get_gift_card_brand(company: str | None = None, *, origin: str | None = None) -> dict:
	brand = get_brand_context(company, origin=origin)
	settings_doctype = get_theme_context(resolve_active_theme()).get("settings_doctype")
	settings = frappe.get_cached_doc(settings_doctype) if settings_doctype else frappe._dict()

	def read_color(fieldname: str) -> str | None:
		color = cstr(settings.get(fieldname)).strip()
		return color if HEX_COLOR.fullmatch(color) else None

	card_color = read_color("gift_card_color")
	background = card_color or read_color("brand_color")
	text_color = read_color("gift_card_text_color") or (
		None if card_color else read_color("brand_text_color")
	)
	logo = settings.get("gift_card_logo")
	return {
		**brand,
		"gift_card_color": background,
		"gift_card_text_color": text_color or (get_readable_text_color(background) if background else None),
		"gift_card_logo": urljoin(brand["url"], logo) if logo else brand["logo"],
	}


def get_readable_text_color(background: str) -> str:
	digits = background.lstrip("#")
	if len(digits) == 3:
		digits = "".join(digit * 2 for digit in digits)
	red, green, blue = (int(digits[index : index + 2], 16) for index in (0, 2, 4))
	return "#000000" if (red * 299 + green * 587 + blue * 114) / 1000 > 150 else "#ffffff"


def get_sample_gift_card_email_args(
	email_key: str, *, delivery_status: str | None = None, support_email: str | None = None
) -> dict:
	"""Sample preview context for Settings > Emails preview and test send."""
	brand = get_gift_card_brand()
	store_name = brand["name"] or get_store_name()
	company = get_store_company()
	currency = get_store_currency(company) if company else "USD"
	expires_on = add_days(today(), 365)
	send_on = add_days(today(), 7)
	is_buyer_receipt = email_key == EMAIL_BUYER_RECEIPT
	resolved_delivery_status = delivery_status or (
		DELIVERY_STATUS_SCHEDULED if is_buyer_receipt else DELIVERY_STATUS_SENT
	)
	is_scheduled_sample = resolved_delivery_status == DELIVERY_STATUS_SCHEDULED
	order_url = get_sample_order_url(frappe.local.lang) if is_buyer_receipt else None
	if support_email is None:
		support_email = get_store_support_email(company)
	recipient_email_enabled = bool(is_customer_email_enabled(EMAIL_RECEIVED))
	send_on_display = format_email_date(send_on, frappe.local.lang)
	sample_recipient = _("Sam")

	gift_card_context = {
		"name": "GC-2026-00001",
		"code": None if is_buyer_receipt else "7K9P-M4XQ-R8WT-3V2N",
		"last_characters": "3V2N",
		"masked_code": "•••• •••• •••• 3V2N",
		"initial_value": 100.0,
		"initial_value_display": format_email_money(100.0, currency, frappe.local.lang),
		"balance": 100.0,
		"currency": currency,
		"status": "Scheduled" if is_scheduled_sample else "Active",
		"is_scheduled": is_scheduled_sample,
		"delivery_status": resolved_delivery_status,
		"recipient_email_enabled": recipient_email_enabled,
		"expires_on": cstr(expires_on),
		"expires_on_display": format_email_date(expires_on, frappe.local.lang),
		"send_on": cstr(send_on),
		"send_on_display": send_on_display,
		"recipient_name": sample_recipient,
		"recipient_email": "sam@example.com",
		"recipient_label": f"{sample_recipient} (sam@example.com)",
		"recipient_message": _("Wishing you a wonderful birthday!"),
		"sales_order": "ORD-00001",
		"order_url": order_url,
	}
	if not is_buyer_receipt:
		gift_card_context["url"] = get_gift_card_url("sample-gift-card-token", frappe.local.lang)
	return {
		"brand": brand,
		"store_name": store_name,
		"support_email": support_email,
		"first_name": _("Alex"),
		"sender_name": _("Alex"),
		"recipient_name": sample_recipient,
		"order_url": order_url,
		"gift_card": gift_card_context,
		"buyer_receipt": build_buyer_receipt_presentation(
			recipient_display=sample_recipient,
			brand_name=brand["name"] or store_name,
			delivery_status=resolved_delivery_status,
			is_scheduled=is_scheduled_sample,
			recipient_email_enabled=recipient_email_enabled,
			send_on_display=send_on_display,
			support_email=support_email,
		),
	}


def get_gift_card_url(public_token: str, language: str | None = None) -> str:
	languages = StorefrontLanguages.load()
	resolved = languages.find(language) or languages.default
	path = f"/{resolved.code.lower()}/gift-cards/{quote(cstr(public_token))}"
	return urljoin(get_order_email_origin(), path)


def get_card_order_url(card, language: str | None = None) -> str | None:
	if not card.sales_order or not frappe.db.exists("Sales Order", card.sales_order):
		return None
	sales_order = frappe.get_doc("Sales Order", card.sales_order)
	set_order_access_key(sales_order)
	with print_language(language or get_card_language(card)):
		return get_order_link(sales_order)


def get_sample_order_url(language: str | None = None) -> str:
	languages = StorefrontLanguages.load()
	resolved = languages.find(language) or languages.default
	path = f"/{resolved.code.lower()}/account/orders/detail?order_id=ORD-00001"
	return urljoin(get_order_email_origin(), path)


def get_card_language(card) -> str | None:
	if card.sales_order:
		order_lang = frappe.db.get_value("Sales Order", card.sales_order, "language")
		if order_lang:
			return order_lang
	return StorefrontLanguages.load().default.code


def get_card_sender_name(card, store_name: str) -> str:
	if card.sales_order:
		customer_name = frappe.db.get_value("Sales Order", card.sales_order, "customer_name")
		if cstr(customer_name).strip():
			return cstr(customer_name).strip()
	if card.customer:
		customer_name = frappe.db.get_value("Customer", card.customer, "customer_name")
		if cstr(customer_name).strip():
			return cstr(customer_name).strip()
	return store_name


def get_customer_email_for_card(card) -> str | None:
	if cstr(card.purchaser_email).strip():
		return cstr(card.purchaser_email).strip()
	if card.sales_order:
		order_email = frappe.db.get_value("Sales Order", card.sales_order, "contact_email")
		if cstr(order_email).strip():
			return cstr(order_email).strip()
	if card.customer:
		if portal_email := get_portal_user_email(card.customer):
			return portal_email
		contact_email = frappe.db.get_value("Customer", card.customer, "email_id")
		if cstr(contact_email).strip():
			return cstr(contact_email).strip()
	return None


def get_store_support_email(company: str | None = None) -> str:
	contact_email = cstr(frappe.db.get_single_value("Commera Settings", "contact_email")).strip()
	if contact_email:
		return contact_email
	if company:
		company_email = cstr(frappe.db.get_value("Company", company, "email")).strip()
		if company_email:
			return company_email
	return ""


def format_email_date(value, language: str | None) -> str:
	if not value:
		return ""
	formatter = Formatter(Language.from_code(language or frappe.local.lang))
	formatted = formatter.date(value, "long") or formatdate(value)
	return formatted.replace(" ", NO_BREAK_SPACE)


def format_email_money(amount: float | None, currency: str | None, language: str | None) -> str:
	resolved_currency = currency or get_store_currency()
	if resolved_currency in CURRENCY_SIGNS:
		return email_money(amount, resolved_currency)
	formatter = Formatter(Language.from_code(language or frappe.local.lang))
	return formatter.money_text(amount, resolved_currency)


def resolve_code_delivery_target(
	card, *, email_key: str | None = None, recipient: str | None = None
) -> tuple[str, str | None]:
	resolved_key = email_key
	if not resolved_key:
		resolved_key = (
			EMAIL_RECEIVED
			if cint(card.send_to_recipient) and cstr(card.recipient_email).strip()
			else EMAIL_ISSUED
		)
	resolved_recipient = cstr(recipient).strip() if recipient else ""
	if not resolved_recipient:
		resolved_recipient = (
			cstr(card.recipient_email).strip()
			if resolved_key == EMAIL_RECEIVED
			else cstr(get_customer_email_for_card(card)).strip()
		)
	return resolved_key, resolved_recipient or None


def build_canonical_message_id(email_key: str, card_name: str, *, is_resend: bool = False) -> str:
	if email_key == EMAIL_RECEIVED:
		prefix = RECIPIENT_DELIVERY_PREFIX
	elif email_key == EMAIL_BUYER_RECEIPT:
		prefix = BUYER_RECEIPT_PREFIX
	else:
		prefix = ISSUED_DELIVERY_PREFIX
	suffix = f"resend-{card_name}-{frappe.generate_hash(length=6)}" if is_resend else card_name
	# RFC 5322 forbids colons in Message-Id; normalize defensively.
	return f"{prefix}{suffix}@{frappe.local.site}".replace(":", "-")


def has_outgoing_email_ready() -> bool:
	return bool(frappe.flags.mute_emails or EmailAccount.find_outgoing())


def has_code_delivery_with_statuses(card, statuses: tuple[str, ...]) -> bool:
	card_name = _card_field(card, "name")
	if not card_name:
		return False
	email_queue = frappe.qb.DocType("Email Queue")
	message_match = _build_prefix_match(email_queue, CODE_DELIVERY_PREFIX)
	rows = (
		frappe.qb.from_(email_queue)
		.select(email_queue.name)
		.where(
			(email_queue.reference_doctype == GIFT_CARD_DOCTYPE)
			& (email_queue.reference_name == card_name)
			& message_match
			& email_queue.status.isin(statuses)
		)
		.limit(1)
		.run()
	)
	return bool(rows)


def get_latest_notification_queue_status(card) -> str | None:
	card_name = _card_field(card, "name")
	if not card_name:
		return None
	prefix = (
		RECIPIENT_DELIVERY_PREFIX if cint(_card_field(card, "send_to_recipient")) else ISSUED_DELIVERY_PREFIX
	)
	email_queue = frappe.qb.DocType("Email Queue")
	message_match = _build_prefix_match(email_queue, prefix)
	rows = (
		frappe.qb.from_(email_queue)
		.select(email_queue.status)
		.where(
			(email_queue.reference_doctype == GIFT_CARD_DOCTYPE)
			& (email_queue.reference_name == card_name)
			& message_match
		)
		.orderby(email_queue.creation, order=Order.desc)
		.orderby(email_queue.modified, order=Order.desc)
		.limit(1)
		.run(as_dict=True)
	)
	return cstr(rows[0].status) if rows else None


def _send_gift_card_email(
	email_key: str,
	card,
	recipient: str,
	*,
	include_secret_code: bool = True,
	language: str | None = None,
	force: bool = False,
	message_id: str | None = None,
	delivery_status: str | None = None,
) -> bool:
	if not recipient or not has_outgoing_email_ready():
		return False
	if not force and not is_customer_email_enabled(email_key):
		return False
	if not force and _was_email_already_queued(message_id):
		return False
	is_buyer_receipt = email_key == EMAIL_BUYER_RECEIPT
	allow_secret = False if is_buyer_receipt else include_secret_code
	resolved_language = language or get_card_language(card)
	with print_language(resolved_language):
		context = build_gift_card_email_context(
			card,
			include_secret_code=allow_secret,
			include_card_url=not is_buyer_receipt,
			language=resolved_language,
			delivery_status=delivery_status,
		)
		sender = deliver_customer_email if force else send_customer_email
		sender(
			email_key,
			[recipient],
			context,
			reference=card,
			language=resolved_language,
			message_id=message_id,
		)
	return True


def _was_email_already_queued(message_id: str | None) -> bool:
	if not message_id:
		return False
	return bool(
		frappe.db.exists(
			"Email Queue",
			{
				"message_id": ("in", (message_id, f"<{message_id}>")),
				"status": ("not in", (*FAILED_EMAIL_QUEUE_STATUSES, "Cancelled")),
			},
		)
	)


def _mark_notification_queued(card, *, persist: bool = True) -> None:
	sent_at = now_datetime()
	card.notification_sent_at = sent_at
	card.notification_delivery_state = DELIVERY_STATUS_QUEUED
	if persist:
		card.db_set(
			{
				"notification_sent_at": sent_at,
				"notification_delivery_state": DELIVERY_STATUS_QUEUED,
			},
			update_modified=False,
		)


def _build_prefix_match(email_queue, prefix: str):
	patterns = (f"{prefix}%", f"<{prefix}%")
	return reduce(operator.or_, [email_queue.message_id.like(pattern) for pattern in patterns])


def _card_field(card, field: str):
	return card.get(field) if isinstance(card, dict) else getattr(card, field, None)


def _require_email_sent(sent: bool) -> None:
	if not sent:
		frappe.throw(
			_(
				"Outgoing email is not configured. Configure an outgoing email account to send gift card emails."
			)
		)
