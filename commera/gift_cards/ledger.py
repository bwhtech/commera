# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

"""Single-writer Gift Card ledger: issuance, locking, balance mutations, lifecycle, and cron sweeps."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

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
	post_adjustment_journal_entry,
	post_breakage_journal_entry,
	post_manual_issue_journal_entry,
)
from commera.gift_cards.codes import (
	format_gift_card_code,
	generate_gift_card_code,
	generate_public_token,
	get_last_characters,
	hash_gift_card_code,
	validate_custom_code,
)
from commera.gift_cards.events import fire_gift_card_event
from commera.gift_cards.gl import (
	post_batch_breakage_journal_entry,
	post_batch_issue_journal_entry,
	post_gift_card_payment_entry,
)
from commera.gift_cards.queries import (
	GIFT_CARD_DOCTYPE,
	TRANSACTION_DOCTYPE,
	TRANSACTION_FIELDS,
	get_currency_precision,
	get_gift_card_detail,
	serialize_transaction,
)
from commera.gift_cards.recipient import (
	compute_scheduled_send_at_utc,
	now_utc,
	parse_timezone_offset,
)
from commera.platform.db import latest_committed_reads
from commera.platform.store_config import get_store_company, get_store_currency

STATUS_ACTIVE = "Active"
STATUS_SCHEDULED = "Scheduled"
STATUS_FROZEN = "Frozen"
STATUS_EXHAUSTED = "Exhausted"
STATUS_EXPIRED = "Expired"
STATUS_DISABLED = "Disabled"

MAX_CODE_GENERATION_ATTEMPTS = 5
ELIGIBLE_BREAKAGE_STATUSES = (STATUS_EXPIRED, STATUS_DISABLED)
RECIPIENT_EDITABLE_FIELDS = (
	"send_to_recipient",
	"recipient_name",
	"recipient_email",
	"recipient_message",
	"send_on",
	"recipient_timezone_offset",
	"scheduled_send_at",
)
INSPECT_FIELDS = (
	"name",
	"status",
	"company",
	"currency",
	"initial_value",
	"balance",
	"reserved_amount",
	"expires_on",
	"last_characters",
	"breakage_journal_entry",
	"disabled_at",
	"creation",
)


@dataclass(frozen=True, slots=True)
class CardState:
	name: str
	status: str
	effective_status: str
	company: str
	currency: str
	initial_value: float
	balance: float
	reserved_amount: float
	available_balance: float
	expires_on: date | None
	is_expired: bool
	is_spendable: bool
	last_characters: str = ""
	breakage_journal_entry: str | None = None

	def usable_balance(self, own_reserved: float = 0.0, *, precision: int | None = None) -> float:
		precision = _resolve_precision(precision, self.currency)
		other_reserved = max(flt(self.reserved_amount - flt(own_reserved, precision), precision), 0.0)
		return max(flt(self.balance - other_reserved, precision), 0.0)


def inspect(
	cards: str | Sequence[str | Mapping[str, Any] | Any],
	*,
	as_of_date: date | str | None = None,
	currency: str | None = None,
	precision: int | None = None,
	for_update: bool = False,
) -> dict[str, CardState]:
	"""Evaluate canonical expiry/spendability state; locks rows in name ASC order when for_update=True."""
	items = [cards] if isinstance(cards, str) else list(cards or [])
	if not items:
		return {}

	cutoff = getdate(as_of_date or today())
	expected_currency = cstr(currency).strip().upper() or None
	rows_by_name: dict[str, Any] = {}

	if for_update or isinstance(items[0], str):
		ordered_names = sorted(
			{cstr(item if isinstance(item, str) else _field(item, "name")) for item in items if item}
		)
		ordered_names = [name for name in ordered_names if name]
		if not ordered_names:
			return {}
		rows = _fetch_card_rows(ordered_names, for_update=for_update)
		rows_by_name = {cstr(row.name): row for row in rows}
	else:
		for item in items:
			name = cstr(_field(item, "name"))
			if name:
				rows_by_name[name] = item

	return {
		name: _build_card_state(row, cutoff=cutoff, currency=expected_currency, precision=precision)
		for name, row in rows_by_name.items()
	}


def lock_card(name: str):
	"""Acquire a FOR UPDATE lock on one Commera Gift Card and return its latest committed Document."""
	card_name = cstr(name).strip()
	if card_name:
		try:
			return _load_locked_card(card_name)
		except frappe.DoesNotExistError:
			frappe.clear_last_message()
	frappe.throw(_("Gift card {0} not found.").format(card_name), frappe.DoesNotExistError)


def lock_cards(names: Sequence[str], *, require_all: bool = False) -> dict[str, Any]:
	"""Acquire sorted name ASC FOR UPDATE locks in one query and return locked Documents."""
	ordered = sorted({cstr(name).strip() for name in names if cstr(name).strip()})
	if not ordered:
		return {}
	locked_rows = _fetch_card_rows(ordered, for_update=True)
	found_names = [cstr(row.name) for row in locked_rows]
	if require_all and len(found_names) != len(ordered):
		missing = next(name for name in ordered if name not in set(found_names))
		frappe.throw(_("Gift card {0} not found.").format(missing), frappe.DoesNotExistError)
	return {name: _load_locked_card(name) for name in found_names}


def _load_locked_card(name: str):
	# A plain read after the lock returns this transaction's older snapshot, so load with the locking read.
	with latest_committed_reads():
		return frappe.get_doc(GIFT_CARD_DOCTYPE, name, for_update=True)


def _save_locked_card(card, *, ignore_permissions: bool = False) -> None:
	card.flags._commera_ledger_write = True
	# Document.save re-reads the row FOR UPDATE, which snapshot isolation refuses after another commit.
	with latest_committed_reads():
		card.save(ignore_permissions=ignore_permissions)


def is_expired(card: Any, *, as_of_date: date | str | None = None) -> bool:
	if not card:
		return False
	if cstr(_field(card, "status")) == STATUS_EXPIRED:
		return True
	expires_on = _field(card, "expires_on")
	return bool(expires_on and getdate(expires_on) < getdate(as_of_date or today()))


def spendable_balance(card: Any, *, precision: int | None = None, releasing: float = 0.0) -> float:
	if not card:
		return 0.0
	precision = _resolve_precision(precision, _field(card, "currency"))
	balance = flt(_field(card, "balance"), precision)
	reserved = max(
		flt(flt(_field(card, "reserved_amount"), precision) - flt(releasing, precision), precision), 0.0
	)
	return max(flt(balance - reserved, precision), 0.0)


def is_spendable(
	card: Any,
	*,
	amount: float = 0.0,
	currency: str | None = None,
	as_of_date: date | str | None = None,
	precision: int | None = None,
	releasing: float = 0.0,
) -> bool:
	if not card or cstr(_field(card, "status")) != STATUS_ACTIVE:
		return False
	if is_expired(card, as_of_date=as_of_date):
		return False
	if currency and cstr(_field(card, "currency")).strip().upper() != cstr(currency).strip().upper():
		return False
	precision = _resolve_precision(precision, _field(card, "currency"))
	usable = spendable_balance(card, precision=precision, releasing=releasing)
	needed = flt(amount, precision)
	return usable >= needed if needed > 0 else usable > 0


def resolve_expiry_date(expires_on: date | str | None = None, settings=None, *, as_of_date=None):
	today_date = getdate(as_of_date or today())
	if expires_on:
		parsed = getdate(expires_on)
		if parsed < today_date:
			frappe.throw(_("Expiry date cannot be in the past."))
		return parsed
	resolved_settings = settings or frappe.get_cached_doc(SETTINGS_DOCTYPE)
	if resolved_settings.default_expiry_policy != "After Duration":
		return None
	value = cint(resolved_settings.default_expiry_value)
	if value <= 0:
		return None
	if resolved_settings.default_expiry_unit == "Days":
		return add_days(today_date, value)
	if resolved_settings.default_expiry_unit == "Months":
		return add_months(today_date, value)
	if resolved_settings.default_expiry_unit == "Years":
		return add_years(today_date, value)
	return None


def issue(
	initial_value: float,
	*,
	currency: str | None = None,
	company: str | None = None,
	source: str = "Manual",
	code: str | None = None,
	customer: str | None = None,
	purchaser_email: str | None = None,
	expires_on: date | str | None = None,
	note: str | None = None,
	send_to_recipient: int | bool = 0,
	recipient_name: str | None = None,
	recipient_email: str | None = None,
	recipient_message: str | None = None,
	send_on: date | str | None = None,
	recipient_timezone_offset: int | None = None,
	scheduled_send_at: datetime | str | None = None,
	template_suffix: str | None = None,
	sales_order: str | None = None,
	sales_order_item: str | None = None,
	item_code: str | None = None,
	unit_index: int = 0,
	payment_entry: str | None = None,
	post_gl: int | bool | None = None,
	offset_account: str | None = None,
	idempotency_key: str | None = None,
	send_email: int | bool = 0,
	email_language: str | None = None,
) -> dict:
	"""Issue one Commera Gift Card, optional GL, immutable Issue ledger row, event, and optional email."""
	settings = frappe.get_cached_doc(SETTINGS_DOCTYPE)
	resolved_company = company or get_store_company()
	if not resolved_company:
		frappe.throw(_("Set a company in store settings before issuing gift cards."))
	resolved_currency = currency or get_store_currency(resolved_company)
	precision = get_currency_precision(resolved_currency)
	amount = flt(initial_value, precision)
	if amount <= 0:
		frappe.throw(_("Initial value must be greater than zero."))
	if existing_card := _find_idempotent_issue(idempotency_key, amount, resolved_currency):
		return {"gift_card": get_gift_card_detail(existing_card), "code": None, "email_warning": None}
	if source == "Manual" and flt(settings.max_issue_amount) > 0 and amount > flt(settings.max_issue_amount):
		frappe.throw(
			_("Gift card amount cannot exceed the maximum issue limit of {0}.").format(
				flt(settings.max_issue_amount, precision)
			)
		)

	formatted_code, code_hash, last_characters = _prepare_code(code)
	is_recipient = cint(send_to_recipient)
	resolved_send_on, resolved_offset, resolved_scheduled_at, is_scheduled = _resolve_delivery_schedule(
		is_recipient,
		send_on,
		recipient_timezone_offset,
		scheduled_send_at,
	)
	delivery_date = resolved_send_on if is_scheduled else None
	resolved_expiry = resolve_expiry_date(
		expires_on, settings, as_of_date=None if expires_on else delivery_date
	)
	_validate_expiry_after_send_date(resolved_expiry, delivery_date)
	status = STATUS_SCHEDULED if is_scheduled else STATUS_ACTIVE

	card = _insert_card_doc(
		code_hash=code_hash,
		code_secret=formatted_code,
		last_characters=last_characters,
		status=status,
		source=source,
		company=resolved_company,
		currency=resolved_currency,
		initial_value=amount,
		balance=amount,
		expires_on=resolved_expiry,
		customer=customer,
		purchaser_email=purchaser_email,
		send_to_recipient=is_recipient,
		recipient_name=recipient_name,
		recipient_email=recipient_email,
		recipient_message=recipient_message,
		send_on=resolved_send_on,
		recipient_timezone_offset=resolved_offset,
		scheduled_send_at=resolved_scheduled_at,
		template_suffix=template_suffix,
		sales_order=sales_order,
		sales_order_item=sales_order_item,
		item_code=item_code,
		unit_index=unit_index,
		note=note,
	)

	journal_entry = None
	if _should_post_issue_gl(source, post_gl, settings):
		ensure_gift_card_accounting(resolved_company)
		journal_entry = post_manual_issue_journal_entry(
			card, amount, expense_account=offset_account, note=note
		)
		card.db_set("issue_journal_entry", journal_entry, update_modified=False)

	transaction = _append_transaction(
		card.name,
		card.currency,
		transaction_type="Issue",
		amount=amount,
		balance_after=amount,
		reference_doctype="Sales Order" if sales_order else None,
		reference_name=sales_order or None,
		payment_entry=payment_entry,
		journal_entry=journal_entry,
		idempotency_key=idempotency_key,
		note=note,
	)
	if card.status == STATUS_ACTIVE:
		fire_gift_card_event("gift_card_issued", card, transaction=transaction.name, note=card.note or None)

	email_warning = None
	if cint(send_email) and card.status == STATUS_ACTIVE:
		from commera.gift_cards.emails import deliver_issue_email_safe

		email_warning = deliver_issue_email_safe(
			card,
			language=email_language,
			require_target=(source == "Manual"),
		)

	return {
		"gift_card": get_gift_card_detail(card.name),
		"code": formatted_code,
		"email_warning": email_warning,
	}


def issue_batch(
	items: Sequence[Mapping[str, Any]],
	*,
	company: str | None = None,
	source: str = "Manual",
	code_prefix: str | None = None,
	post_gl: int | bool | None = None,
	offset_account: str | None = None,
	gl_remark_prefix: str = "Bulk gift card batch",
	default_note: str | None = None,
	gl_note: str | None = None,
) -> dict:
	"""Issue a batch of gift cards with unified multi-currency GL posting and immutable Issue rows."""
	resolved_company = company or get_store_company()
	if not resolved_company:
		frappe.throw(_("Set a company in store settings before issuing gift cards."))
	default_currency = get_store_currency(resolved_company)
	settings = frappe.get_cached_doc(SETTINGS_DOCTYPE)
	should_post_gl = _should_post_issue_gl(source, post_gl, settings)

	created: list[dict[str, Any]] = []
	groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
	seen_hashes: set[str] = set()

	for item in items:
		currency = cstr(item.get("currency")).strip().upper() or default_currency
		precision = get_currency_precision(currency)
		initial_value = flt(item["initial_value"], precision)
		balance = flt(item.get("balance", initial_value), precision)
		if item.get("code_hash") and item.get("formatted_code") and item.get("last_characters"):
			formatted_code = item["formatted_code"]
			code_hash = item["code_hash"]
			last_characters = item["last_characters"]
		else:
			formatted_code, code_hash, last_characters = _prepare_batch_code(
				item.get("code"), code_prefix, seen_hashes
			)
		seen_hashes.add(code_hash)
		recipient_email = cstr(item.get("recipient_email")).strip() or None
		card = _insert_card_doc(
			code_hash=code_hash,
			code_secret=formatted_code,
			last_characters=last_characters,
			status=STATUS_ACTIVE,
			source=source,
			company=resolved_company,
			currency=currency,
			initial_value=initial_value,
			balance=balance,
			expires_on=item.get("expires_on"),
			customer=item.get("customer"),
			send_to_recipient=1 if recipient_email else cint(item.get("send_to_recipient")),
			recipient_name=item.get("recipient_name"),
			recipient_email=recipient_email,
			note=item.get("note"),
		)
		entry = {
			"name": card.name,
			"code": formatted_code,
			"initial_value": initial_value,
			"balance": balance,
			"currency": currency,
			"expires_on": item.get("expires_on"),
			"note": item.get("note"),
		}
		created.append(entry)
		groups[currency].append(entry)

	group_totals = {
		currency: flt(sum(entry["balance"] for entry in group), get_currency_precision(currency))
		for currency, group in groups.items()
	}
	journal_entries_by_currency: dict[str, str] = {}
	journal_entries: list[str] = []
	if should_post_gl and created:
		ensure_gift_card_accounting(resolved_company)
		for card_currency in sorted(groups):
			group = groups[card_currency]
			group_total = group_totals[card_currency]
			if group_total <= 0:
				continue
			je = post_batch_issue_journal_entry(
				resolved_company,
				group_total,
				len(group),
				currency=card_currency,
				offset_account=offset_account,
				prefix=gl_remark_prefix,
				note=gl_note,
			)
			journal_entries_by_currency[card_currency] = je
			journal_entries.append(je)
			frappe.db.set_value(
				GIFT_CARD_DOCTYPE,
				{"name": ("in", [entry["name"] for entry in group])},
				"issue_journal_entry",
				je,
				update_modified=False,
			)

	for entry in created:
		_append_transaction(
			entry["name"],
			entry["currency"],
			transaction_type="Issue",
			amount=entry["balance"],
			balance_after=entry["balance"],
			journal_entry=journal_entries_by_currency.get(entry["currency"]),
			note=entry["note"] or default_note,
		)

	totals_by_currency = [
		{"currency": currency, "amount": group_totals[currency]} for currency in sorted(group_totals)
	]
	return {
		"cards": created,
		"journal_entry": journal_entries[0] if journal_entries else None,
		"journal_entries": journal_entries,
		"totals_by_currency": totals_by_currency,
	}


def update(name: str, values: dict) -> dict:
	"""Update metadata, expiry, or pre-delivery recipient schedule under a row lock."""
	from commera.gift_cards.emails import can_edit_gift_card_recipient

	card = lock_card(name)
	if card.status == STATUS_DISABLED:
		frappe.throw(_("Disabled gift cards cannot be updated."))

	old_send_to_recipient = cint(card.send_to_recipient)
	old_recipient_email = cstr(card.recipient_email).strip().lower()
	old_customer = cstr(card.customer).strip()
	old_purchaser_email = cstr(card.purchaser_email).strip().lower()
	can_rebind_pre_delivery = can_edit_gift_card_recipient(card)

	retrying_failed_delivery = False
	if any(field in values for field in RECIPIENT_EDITABLE_FIELDS):
		if not can_rebind_pre_delivery:
			frappe.throw(_("Recipient details cannot be changed after the notification has been sent."))
		retrying_failed_delivery = bool(card.notification_sent_at)

	was_scheduled = card.status == STATUS_SCHEDULED
	if "expires_on" in values:
		new_expiry = getdate(values["expires_on"]) if cstr(values["expires_on"]).strip() else None
		if new_expiry and new_expiry < getdate(today()):
			frappe.throw(_("Expiry date cannot be in the past."))
		card.expires_on = new_expiry
		if card.status == STATUS_EXPIRED and not card.breakage_journal_entry and flt(card.balance) > 0:
			card.status = STATUS_ACTIVE
	if "customer" in values:
		card.customer = cstr(values["customer"]).strip() or None
	if "purchaser_email" in values:
		card.purchaser_email = cstr(values["purchaser_email"]).strip() or None
	if "note" in values:
		card.note = cstr(values["note"]).strip() or None
	if "template_suffix" in values:
		card.template_suffix = cstr(values["template_suffix"]).strip() or None

	_apply_recipient_updates(card, values)
	if card.status == STATUS_SCHEDULED:
		_validate_expiry_after_send_date(card.expires_on, card.send_on)
	if retrying_failed_delivery and card.status == STATUS_SCHEDULED:
		card.notification_sent_at = None
		card.notification_delivery_state = None

	recipient_changed = (
		cint(card.send_to_recipient) != old_send_to_recipient
		or cstr(card.recipient_email).strip().lower() != old_recipient_email
	)
	customer_rebound = bool(old_customer and cstr(card.customer).strip() != old_customer)
	purchaser_rebound = bool(
		old_purchaser_email and cstr(card.purchaser_email).strip().lower() != old_purchaser_email
	)
	if recipient_changed or ((customer_rebound or purchaser_rebound) and can_rebind_pre_delivery):
		_rotate_card_credentials(card)

	_save_locked_card(card)

	if was_scheduled and card.status == STATUS_ACTIVE:
		if cint(card.send_to_recipient) and card.recipient_email and not card.notification_sent_at:
			from commera.gift_cards.emails import EMAIL_RECEIVED, deliver_card_code

			deliver_card_code(card, recipient=card.recipient_email, email_key=EMAIL_RECEIVED, persist=True)
		fire_gift_card_event("gift_card_issued", card, note=card.note or None)

	fire_gift_card_event("gift_card_updated", card, repeatable=True, note=card.note or None)
	return get_gift_card_detail(card.name)


def credit(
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
	"""Idempotently credit a gift card balance, post optional GL, append ledger row, and emit event."""
	card = lock_card(name)
	precision = get_currency_precision(card.currency)
	credit_amount = flt(amount, precision)
	if credit_amount <= 0:
		frappe.throw(_("Credit amount must be greater than zero."))
	if existing := _find_idempotent_transaction(card.name, idempotency_key, transaction_type, credit_amount):
		return {"gift_card": get_gift_card_detail(card.name), "transaction": existing}
	if card.status == STATUS_DISABLED:
		frappe.throw(_("Cannot credit a disabled gift card."))
	if is_expired(card):
		frappe.throw(_("Expired gift cards cannot be credited."))

	card.balance = flt(flt(card.balance) + credit_amount, precision)
	if card.status == STATUS_EXHAUSTED:
		card.status = STATUS_ACTIVE
	_save_locked_card(card)

	settings = frappe.get_cached_doc(SETTINGS_DOCTYPE)
	journal_entry = None
	if _should_post_adjustment_gl(transaction_type, post_gl, settings):
		ensure_gift_card_accounting(card.company)
		journal_entry = post_adjustment_journal_entry(
			card, credit_amount, offset_account=offset_account, note=note
		)

	transaction = _append_transaction(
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
		balance_after=flt(card.balance, precision),
		transaction=transaction.name,
		reason=transaction_type,
		sales_order=reference_name if reference_doctype == "Sales Order" else (card.sales_order or None),
		note=transaction.note or None,
	)
	return {"gift_card": get_gift_card_detail(card.name), "transaction": serialize_transaction(transaction)}


def debit(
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
	"""Idempotently debit an active gift card balance, post optional GL, append ledger row, and emit event."""
	card = lock_card(name)
	precision = get_currency_precision(card.currency)
	debit_amount = flt(amount, precision)
	if debit_amount <= 0:
		frappe.throw(_("Debit amount must be greater than zero."))
	if existing := _find_idempotent_transaction(card.name, idempotency_key, transaction_type, -debit_amount):
		return {"gift_card": get_gift_card_detail(card.name), "transaction": existing}
	if card.status != STATUS_ACTIVE:
		frappe.throw(_("Only active gift cards can be debited."))
	if is_expired(card):
		frappe.throw(_("Expired gift cards cannot be debited."))

	available = spendable_balance(card, precision=precision)
	if debit_amount > available:
		frappe.throw(_("Debit amount exceeds the available balance of {0}.").format(available))

	card.balance = flt(flt(card.balance) - debit_amount, precision)
	if card.balance == 0:
		card.status = STATUS_EXHAUSTED
	_save_locked_card(card)

	settings = frappe.get_cached_doc(SETTINGS_DOCTYPE)
	journal_entry = None
	if _should_post_adjustment_gl(transaction_type, post_gl, settings):
		ensure_gift_card_accounting(card.company)
		journal_entry = post_adjustment_journal_entry(
			card, -debit_amount, offset_account=offset_account, note=note
		)

	transaction = _append_transaction(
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
		balance_after=flt(card.balance, precision),
		transaction=transaction.name,
		sales_order=reference_name if reference_doctype == "Sales Order" else (card.sales_order or None),
		note=transaction.note or None,
	)
	return {"gift_card": get_gift_card_detail(card.name), "transaction": serialize_transaction(transaction)}


def redeem(
	allocations: Sequence[Mapping[str, Any]],
	*,
	sales_order,
	sales_invoice=None,
	release_reserved: Mapping[str, float] | None = None,
	precision: int | None = None,
) -> list[dict]:
	"""Atomically lock, debit, post Receive Payment Entries, and log Redeem rows for an order."""
	precision = _resolve_precision(precision, sales_order.currency)
	positive = [
		row
		for row in (allocations or [])
		if cstr(row.get("gift_card")) and flt(row.get("amount"), precision) > 0
	]
	if not positive:
		return []

	releasing_map = release_reserved or {}
	locked = lock_cards([cstr(row["gift_card"]) for row in positive], require_all=True)
	redeemed: list[dict] = []

	for row in positive:
		card_name = cstr(row["gift_card"])
		amount = flt(row["amount"], precision)
		held_amount = flt(releasing_map.get(card_name), precision)
		idempotency_key = f"redeem:{sales_order.name}:{card_name}"

		if existing := _find_idempotent_transaction(
			card_name, idempotency_key, "Redeem", -amount, precision=precision
		):
			redeemed.append(
				{
					"gift_card": card_name,
					"amount": amount,
					"transaction": existing["name"],
					"payment_entry": existing.get("payment_entry"),
				}
			)
			continue

		card = locked[card_name]
		if not is_spendable(card, amount=amount, precision=precision, releasing=held_amount):
			frappe.throw(_("Gift card {0} no longer has sufficient available balance.").format(card_name))

		next_balance = flt(flt(card.balance, precision) - amount, precision)
		next_reserved = max(flt(flt(card.reserved_amount, precision) - held_amount, precision), 0.0)
		card.balance = next_balance
		card.reserved_amount = next_reserved
		if next_balance == 0:
			card.status = STATUS_EXHAUSTED
		_save_locked_card(card, ignore_permissions=True)

		transaction = _append_transaction(
			card.name,
			card.currency,
			transaction_type="Redeem",
			amount=-amount,
			balance_after=next_balance,
			reference_doctype="Sales Order",
			reference_name=sales_order.name,
			idempotency_key=idempotency_key,
			note=_("Redeemed on order {0}").format(sales_order.name),
			precision=precision,
		)

		payment_entry_name = None
		if sales_invoice is not None:
			sales_invoice.reload()
			payment_entry = post_gift_card_payment_entry(
				sales_invoice,
				amount,
				payment_type="Receive",
				reference_no=transaction.name,
				remarks=_("Gift card redemption {0} for {1}").format(card.name, sales_order.name),
			)
			payment_entry_name = payment_entry.name
			frappe.db.set_value(
				TRANSACTION_DOCTYPE,
				transaction.name,
				"payment_entry",
				payment_entry_name,
				update_modified=False,
			)

		fire_gift_card_event(
			"gift_card_redeemed",
			card,
			key=transaction.name,
			amount=amount,
			balance_after=next_balance,
			transaction=transaction.name,
			sales_order=sales_order.name,
			note=transaction.note or None,
		)
		redeemed.append(
			{
				"gift_card": card.name,
				"amount": amount,
				"transaction": transaction.name,
				"payment_entry": payment_entry_name,
			}
		)

	return redeemed


def adjust_reservations(
	deltas: Mapping[str, float],
	*,
	precision: int | None = None,
	currency: str | None = None,
) -> dict[str, CardState]:
	"""Atomically adjust Commera Gift Card.reserved_amount in sorted name ASC order."""
	cleaned = {
		cstr(name).strip(): flt(delta)
		for name, delta in (deltas or {}).items()
		if cstr(name).strip() and flt(delta, precision) != 0
	}
	if not cleaned:
		return {}

	locked = lock_cards(list(cleaned), require_all=True)
	cutoff = getdate(today())
	expected_currency = cstr(currency).strip().upper() or None

	for card_name in sorted(cleaned):
		card = locked[card_name]
		card_precision = _resolve_precision(precision, card.currency)
		delta = flt(cleaned[card_name], card_precision)
		if not delta:
			continue
		current_reserved = flt(card.reserved_amount, card_precision)
		if delta > 0:
			if not is_spendable(
				card, amount=delta, currency=expected_currency, as_of_date=cutoff, precision=card_precision
			):
				frappe.throw(_("Gift card {0} no longer has sufficient available balance.").format(card_name))
			next_reserved = flt(current_reserved + delta, card_precision)
		else:
			next_reserved = max(flt(current_reserved + delta, card_precision), 0.0)
		card.reserved_amount = next_reserved
		_save_locked_card(card, ignore_permissions=True)

	return {
		name: _build_card_state(locked[name], cutoff=cutoff, currency=expected_currency, precision=precision)
		for name in sorted(cleaned)
	}


def freeze(name: str, reason: str | None = None) -> dict:
	card = lock_card(name)
	if card.status != STATUS_ACTIVE:
		frappe.throw(_("Only active gift cards can be frozen."))
	card.status = STATUS_FROZEN
	card.frozen_at = now_datetime()
	card.status_reason = cstr(reason).strip() or None
	_save_locked_card(card)
	fire_gift_card_event(
		"gift_card_updated",
		card,
		repeatable=True,
		reason=card.status_reason,
		note=card.note or None,
	)
	return get_gift_card_detail(card.name)


def unfreeze(name: str) -> dict:
	card = lock_card(name)
	if card.status != STATUS_FROZEN:
		frappe.throw(_("Only frozen gift cards can be unfrozen."))
	card.frozen_at = None
	card.status_reason = None
	if is_expired(card):
		card.status = STATUS_EXPIRED
	elif flt(card.balance) <= 0:
		card.status = STATUS_EXHAUSTED
	else:
		card.status = STATUS_ACTIVE
	_save_locked_card(card)
	fire_gift_card_event("gift_card_updated", card, repeatable=True, reason=None, note=card.note or None)
	return get_gift_card_detail(card.name)


def disable(
	name: str,
	reason: str | None = None,
	*,
	recognize_breakage: int | bool = 0,
) -> dict:
	"""Manually disable a card: preserve balance (Disable amount=0), optional breakage, emit event."""
	card = lock_card(name)
	if card.status == STATUS_DISABLED:
		frappe.throw(_("This gift card is already disabled."))
	if flt(card.reserved_amount) > 0:
		frappe.throw(_("Cannot disable a gift card with active checkout holds."))

	clean_reason = cstr(reason).strip() or None
	remaining_balance = flt(card.balance, get_currency_precision(card.currency))
	disable_tx = _apply_disable(card, reason=clean_reason, zero_balance=False)

	if cint(recognize_breakage) and remaining_balance > 0:
		ensure_gift_card_accounting(card.company)
		journal_entry = post_breakage_journal_entry(card, remaining_balance, note=clean_reason)
		card.balance = 0.0
		card.breakage_journal_entry = journal_entry
		_save_locked_card(card)
		_append_transaction(
			card.name,
			card.currency,
			transaction_type="Unredeemed balance",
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
		transaction=disable_tx.name,
		note=clean_reason,
	)
	return get_gift_card_detail(card.name)


def revoke(
	card_names: Sequence[str],
	*,
	sales_order: str,
	reason: str = "Purchase order refunded",
) -> list[Any]:
	"""Revoke untouched purchased gift cards on refund: zero balance, log Disable, emit event."""
	ordered = sorted({cstr(name).strip() for name in card_names if cstr(name).strip()})
	if not ordered:
		return []

	locked = lock_cards(ordered, require_all=False)
	active_cards = [
		locked[name] for name in ordered if name in locked and locked[name].status != STATUS_DISABLED
	]
	if not active_cards:
		return []

	_assert_cards_untouched(active_cards)
	revoked = []
	for card in active_cards:
		remaining = flt(card.balance, get_currency_precision(card.currency))
		idempotency_key = f"refund-disable:{sales_order}:{card.name}"
		disable_tx = _apply_disable(
			card,
			reason=reason,
			zero_balance=True,
			reference_doctype="Sales Order",
			reference_name=sales_order,
			idempotency_key=idempotency_key,
			ignore_permissions=True,
		)
		fire_gift_card_event(
			"gift_card_disabled",
			card,
			key=disable_tx.name,
			remaining_balance=remaining,
			reason=reason,
			transaction=disable_tx.name,
			sales_order=sales_order,
			note=reason,
		)
		revoked.append(card)
	return revoked


def close_breakage(
	card_names: Sequence[str],
	*,
	as_of_date: date | str | None = None,
	note: str | None = None,
) -> dict:
	"""Lock eligible cards sorted, post batched breakage GL, zero balance, and close Expired cards."""
	ordered = sorted({cstr(name).strip() for name in card_names if cstr(name).strip()})
	if not ordered:
		return {"closed_names": [], "journal_entry": None, "journal_entries": [], "totals_by_currency": []}

	cutoff = getdate(as_of_date) if as_of_date else None
	clean_note = cstr(note).strip() or None
	tx_note = clean_note or _("Breakage recognized")
	close_reason = clean_note or _("Closed via breakage recognition.")
	locked = lock_cards(ordered, require_all=False)

	groups: dict[tuple[str, str], list[Any]] = defaultdict(list)
	for name in ordered:
		card = locked.get(name)
		if card and _is_breakage_eligible(card, cutoff):
			groups[(card.company, cstr(card.currency).strip().upper())].append(card)

	journal_entries: list[str] = []
	closed_names: list[str] = []
	totals_map: dict[str, float] = defaultdict(float)

	for (card_company, card_currency), cards in sorted(groups.items()):
		precision = get_currency_precision(card_currency)
		batch_total = flt(sum(flt(card.balance, precision) for card in cards), precision)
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
		totals_map[card_currency] = flt(totals_map[card_currency] + batch_total, precision)

		for card in cards:
			remaining = flt(card.balance, precision)
			was_expired = card.status == STATUS_EXPIRED
			card.balance = 0.0
			card.breakage_journal_entry = journal_entry
			if was_expired:
				card.status = STATUS_DISABLED
				card.disabled_at = card.disabled_at or now_datetime()
				card.frozen_at = None
				card.status_reason = card.status_reason or close_reason
			_save_locked_card(card)
			breakage_tx = _append_transaction(
				card.name,
				card.currency,
				transaction_type="Unredeemed balance",
				amount=-remaining,
				balance_after=0.0,
				journal_entry=journal_entry,
				note=tx_note,
			)
			if was_expired:
				fire_gift_card_event(
					"gift_card_disabled",
					card,
					key=f"breakage-disable:{breakage_tx.name}",
					remaining_balance=0.0,
					reason=card.status_reason,
					transaction=breakage_tx.name,
					note=tx_note,
				)
			closed_names.append(card.name)

	totals_by_currency = [{"currency": curr, "amount": totals_map[curr]} for curr in sorted(totals_map)]
	return {
		"closed_names": closed_names,
		"journal_entry": journal_entries[0] if journal_entries else None,
		"journal_entries": journal_entries,
		"totals_by_currency": totals_by_currency,
	}


def activate_scheduled_gift_cards(as_of=None) -> list[str]:
	"""15-minute cron: sync delivery outcomes, activate due Scheduled cards, and email recipients."""
	from commera.gift_cards.emails import sync_gift_card_delivery_outcomes

	sync_gift_card_delivery_outcomes()
	cutoff = get_datetime(as_of) if as_of is not None else now_utc()
	due_names = frappe.get_all(
		GIFT_CARD_DOCTYPE,
		filters={"status": STATUS_SCHEDULED, "scheduled_send_at": ("<=", cutoff)},
		pluck="name",
		order_by="scheduled_send_at asc, name asc",
	)
	return [card_name for card_name in due_names if _activate_single_scheduled_card(card_name, cutoff)]


def expire_overdue_gift_cards(as_of_date=None) -> list[str]:
	"""Daily cron: mark overdue Active and Frozen cards as Expired and append ledger rows."""
	cutoff = getdate(as_of_date or today())
	overdue_names = frappe.get_all(
		GIFT_CARD_DOCTYPE,
		filters={"status": ("in", [STATUS_ACTIVE, STATUS_FROZEN]), "expires_on": ("<", cutoff)},
		pluck="name",
		order_by="expires_on asc, name asc",
	)
	return [card_name for card_name in overdue_names if _expire_single_overdue_card(card_name, cutoff)]


def _activate_single_scheduled_card(card_name: str, cutoff) -> bool:
	from commera.gift_cards.emails import EMAIL_RECEIVED, deliver_card_code

	savepoint = f"gc_sched_{frappe.generate_hash(length=8)}"
	frappe.db.savepoint(savepoint)
	try:
		card = lock_card(card_name)
		if card.status != STATUS_SCHEDULED:
			return False
		if not card.scheduled_send_at or get_datetime(card.scheduled_send_at) > cutoff:
			return False

		card.status = STATUS_ACTIVE
		if card.recipient_email:
			deliver_card_code(
				card,
				recipient=card.recipient_email,
				email_key=EMAIL_RECEIVED,
				persist=False,
			)
		_save_locked_card(card, ignore_permissions=True)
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


def _expire_single_overdue_card(card_name: str, cutoff: date) -> bool:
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
			GIFT_CARD_DOCTYPE, row.name, {"status": STATUS_EXPIRED, "status_reason": status_reason}
		)
	balance = flt(row.balance, get_currency_precision(row.currency))
	transaction = _append_transaction(
		row.name,
		row.currency,
		transaction_type="Expire",
		amount=0.0,
		balance_after=balance,
		note=_("Expired on {0}.").format(row.expires_on),
	)
	fire_gift_card_event(
		"gift_card_expired",
		row.name,
		key=transaction.name,
		remaining_balance=balance,
		transaction=transaction.name,
		reason=status_reason,
		note=transaction.note or None,
	)
	return True


def _apply_disable(
	card,
	*,
	reason: str | None,
	zero_balance: bool,
	reference_doctype: str | None = None,
	reference_name: str | None = None,
	idempotency_key: str | None = None,
	ignore_permissions: bool = False,
):
	remaining = flt(card.balance, get_currency_precision(card.currency))
	tx_amount = -remaining if zero_balance else 0.0
	balance_after = 0.0 if zero_balance else remaining
	card.status = STATUS_DISABLED
	card.disabled_at = now_datetime()
	card.frozen_at = None
	card.status_reason = reason
	if zero_balance:
		card.balance = 0.0
	_save_locked_card(card, ignore_permissions=ignore_permissions)
	return _append_transaction(
		card.name,
		card.currency,
		transaction_type="Disable",
		amount=tx_amount,
		balance_after=balance_after,
		reference_doctype=reference_doctype,
		reference_name=reference_name,
		idempotency_key=idempotency_key,
		note=reason,
	)


def _assert_cards_untouched(cards: Sequence[Any]) -> None:
	card_names = [card.name for card in cards]
	debited_names = set(
		frappe.get_all(
			TRANSACTION_DOCTYPE,
			filters={"gift_card": ("in", card_names), "transaction_type": ("in", ["Redeem", "Debit"])},
			pluck="gift_card",
		)
	)
	for card in cards:
		precision = get_currency_precision(card.currency)
		if (
			card.name in debited_names
			or flt(card.balance, precision) < flt(card.initial_value, precision)
			or flt(card.reserved_amount, precision) > 0
		):
			frappe.throw(
				_(
					"Cannot refund a purchased gift card after it has been partially or fully redeemed. "
					"Disable the card or handle the remaining balance manually."
				)
			)


def _is_breakage_eligible(card, cutoff: date | None) -> bool:
	if card.status not in ELIGIBLE_BREAKAGE_STATUSES:
		return False
	if flt(card.balance) <= 0 or flt(card.reserved_amount) > 0:
		return False
	if cstr(card.breakage_journal_entry).strip():
		return False
	if cutoff is None:
		return True
	if card.status == STATUS_EXPIRED:
		return bool(card.expires_on and getdate(card.expires_on) <= cutoff)
	reference_date = card.disabled_at or card.creation
	return bool(reference_date and getdate(reference_date) <= cutoff)


def _insert_card_doc(
	*,
	code_hash: str,
	code_secret: str,
	last_characters: str,
	status: str,
	source: str,
	company: str,
	currency: str,
	initial_value: float,
	balance: float,
	expires_on=None,
	customer: str | None = None,
	purchaser_email: str | None = None,
	send_to_recipient: int = 0,
	recipient_name: str | None = None,
	recipient_email: str | None = None,
	recipient_message: str | None = None,
	send_on=None,
	recipient_timezone_offset: int = 0,
	scheduled_send_at=None,
	template_suffix: str | None = None,
	sales_order: str | None = None,
	sales_order_item: str | None = None,
	item_code: str | None = None,
	unit_index: int = 0,
	note: str | None = None,
):
	card = frappe.get_doc(
		{
			"doctype": GIFT_CARD_DOCTYPE,
			"code_hash": code_hash,
			"code_secret": code_secret,
			"last_characters": last_characters,
			"public_token": generate_public_token(),
			"status": status,
			"source": source,
			"company": company,
			"currency": currency,
			"initial_value": initial_value,
			"balance": balance,
			"reserved_amount": 0.0,
			"expires_on": expires_on,
			"customer": customer or None,
			"purchaser_email": cstr(purchaser_email).strip() or None,
			"send_to_recipient": cint(send_to_recipient),
			"recipient_name": cstr(recipient_name).strip() or None,
			"recipient_email": cstr(recipient_email).strip() or None,
			"recipient_message": cstr(recipient_message).strip() or None,
			"send_on": send_on,
			"recipient_timezone_offset": cint(recipient_timezone_offset),
			"scheduled_send_at": scheduled_send_at,
			"template_suffix": cstr(template_suffix).strip() or None,
			"sales_order": sales_order or None,
			"sales_order_item": sales_order_item or None,
			"item_code": item_code or None,
			"unit_index": cint(unit_index),
			"note": cstr(note).strip() or None,
		}
	)
	card.flags._commera_ledger_write = True
	card.insert()
	return card


def _rotate_card_credentials(card) -> None:
	formatted_code, code_hash, last_characters = _prepare_code(None)
	card.code_hash = code_hash
	card.code_secret = formatted_code
	card.last_characters = last_characters
	card.public_token = generate_public_token()


def _validate_expiry_after_send_date(expires_on, send_on) -> None:
	if expires_on and send_on and getdate(expires_on) < getdate(send_on):
		frappe.throw(_("Expiry date cannot be before the scheduled send date."))


def _apply_recipient_updates(card, values: dict) -> None:
	if "send_to_recipient" in values:
		card.send_to_recipient = cint(values["send_to_recipient"])
		if not card.send_to_recipient:
			card.recipient_name = None
			card.recipient_email = None
			card.recipient_message = None
			card.send_on = None
			card.recipient_timezone_offset = 0
			card.scheduled_send_at = None
	if cint(card.send_to_recipient):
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
		send_on_date, offset, scheduled_at, is_scheduled = _resolve_delivery_schedule(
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


def _prepare_code(custom_code: str | None) -> tuple[str, str, str]:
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


def _prepare_batch_code(
	custom_code: str | None, code_prefix: str | None, seen_hashes: set[str]
) -> tuple[str, str, str]:
	if cstr(custom_code).strip():
		normalized = validate_custom_code(custom_code)
		code_hash = hash_gift_card_code(normalized)
		if code_hash in seen_hashes or frappe.db.exists(GIFT_CARD_DOCTYPE, {"code_hash": code_hash}):
			frappe.throw(_("A gift card with this code already exists."))
		return format_gift_card_code(normalized), code_hash, get_last_characters(normalized)

	for _attempt in range(MAX_CODE_GENERATION_ATTEMPTS):
		generated = generate_gift_card_code(code_prefix)
		code_hash = hash_gift_card_code(generated)
		if code_hash not in seen_hashes and not frappe.db.exists(GIFT_CARD_DOCTYPE, {"code_hash": code_hash}):
			return generated, code_hash, get_last_characters(generated)
	frappe.throw(_("Could not generate a unique gift card code. Please try again."))


def _resolve_delivery_schedule(
	send_to_recipient: int,
	send_on: date | str | None,
	recipient_timezone_offset: int | None,
	explicit_scheduled_send_at: datetime | str | None,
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
		return send_on_date, offset, compute_scheduled_send_at_utc(send_on_date, offset), True
	return send_on_date, offset, None, False


def _should_post_issue_gl(source: str, post_gl: int | bool | None, settings) -> bool:
	if post_gl is not None:
		return bool(cint(post_gl))
	return source in ("Manual", "Automation", "Bulk import") and bool(cint(settings.post_gl_on_manual_issue))


def _should_post_adjustment_gl(transaction_type: str, post_gl: int | bool | None, settings) -> bool:
	if post_gl is not None:
		return bool(cint(post_gl))
	return transaction_type in ("Credit", "Debit") and bool(cint(settings.post_gl_on_manual_issue))


def _fetch_card_rows(ordered_names: list[str], *, for_update: bool) -> list[frappe._dict]:
	card_table = frappe.qb.DocType(GIFT_CARD_DOCTYPE)
	query = (
		frappe.qb.from_(card_table)
		.select(*(card_table[field] for field in INSPECT_FIELDS))
		.where(card_table.name.isin(ordered_names))
		.orderby(card_table.name)
	)
	if for_update:
		query = query.for_update()
		with latest_committed_reads():
			return query.run(as_dict=True)
	return query.run(as_dict=True)


def _build_card_state(row: Any, *, cutoff: date, currency: str | None, precision: int | None) -> CardState:
	status = cstr(_field(row, "status"))
	expires_raw = _field(row, "expires_on")
	expires_date = getdate(expires_raw) if expires_raw else None
	expired = status == STATUS_EXPIRED or bool(expires_date and expires_date < cutoff)
	effective_status = STATUS_EXPIRED if expired and status == STATUS_ACTIVE else status
	row_currency = cstr(_field(row, "currency")).strip().upper()
	precision = _resolve_precision(precision, row_currency)
	balance = flt(_field(row, "balance"), precision)
	reserved = flt(_field(row, "reserved_amount"), precision)
	available = max(flt(balance - reserved, precision), 0.0)
	currency_ok = not currency or row_currency == currency
	spendable = status == STATUS_ACTIVE and not expired and available > 0 and currency_ok
	return CardState(
		name=cstr(_field(row, "name")),
		status=status,
		effective_status=effective_status,
		company=cstr(_field(row, "company")),
		currency=row_currency,
		initial_value=flt(_field(row, "initial_value"), precision),
		balance=balance,
		reserved_amount=reserved,
		available_balance=available,
		expires_on=expires_date,
		is_expired=expired,
		is_spendable=spendable,
		last_characters=cstr(_field(row, "last_characters")),
		breakage_journal_entry=cstr(_field(row, "breakage_journal_entry")).strip() or None,
	)


def _find_idempotent_transaction(
	gift_card_name: str,
	idempotency_key: str | None,
	expected_type: str,
	expected_amount: float,
	*,
	precision: int | None = None,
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
	precision = _resolve_precision(precision, row.currency)
	if (
		row.gift_card != gift_card_name
		or row.transaction_type != expected_type
		or flt(row.amount, precision) != flt(expected_amount, precision)
	):
		frappe.throw(_("Idempotency key {0} was already used with different gift card details.").format(key))
	return serialize_transaction(row)


def _find_idempotent_issue(
	idempotency_key: str | None, expected_amount: float, expected_currency: str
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
	precision = get_currency_precision(expected_currency)
	if (
		row.transaction_type != "Issue"
		or flt(row.amount, precision) != flt(expected_amount, precision)
		or row.currency != expected_currency
	):
		frappe.throw(_("Idempotency key {0} was already used with different gift card details.").format(key))
	return row.gift_card


def _append_transaction(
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
	precision: int | None = None,
):
	precision = _resolve_precision(precision, currency)
	transaction = frappe.get_doc(
		{
			"doctype": TRANSACTION_DOCTYPE,
			"gift_card": card_name,
			"transaction_type": transaction_type,
			"amount": flt(amount, precision),
			"balance_after": flt(balance_after, precision),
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
	# Ledger rows are read-only for Commera Admin; callers check Commera Gift Card permissions first.
	transaction.insert(ignore_permissions=True)
	return transaction


def _resolve_precision(precision: int | None, currency: str | None) -> int:
	return get_currency_precision(currency) if precision is None else precision


def _field(card: Any, name: str):
	return card.get(name) if isinstance(card, Mapping) else getattr(card, name, None)
