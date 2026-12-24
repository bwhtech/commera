# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

"""Timed gift card reservation holds, deterministic locking, and atomic capture/redemption."""

from __future__ import annotations

import frappe
from frappe import _
from frappe.utils.data import add_to_date, cint, cstr, flt, get_datetime, getdate, now_datetime, today

from commera.checkout_state import CheckoutPriceChangedError
from commera.core import latest_committed_reads, system_user_session
from commera.gift_cards.events import fire_gift_card_event
from commera.gift_cards.gl import post_gift_card_payment_entry
from commera.gift_cards.ledger import (
	STATUS_ACTIVE,
	STATUS_EXHAUSTED,
	append_transaction,
	find_idempotent_transaction,
)
from commera.gift_cards.queries import GIFT_CARD_DOCTYPE
from commera.gift_cards.redemption import (
	get_currency_precision,
	get_doc_precision,
	get_gift_card_allocations,
	get_spendable_balance,
)

HOLD_DOCTYPE = "Commera Gift Card Hold"
HOLD_ACTIVE = "Active"
HOLD_CAPTURED = "Captured"
HOLD_RELEASED = "Released"
HOLD_EXPIRED = "Expired"
DEFAULT_HOLD_TTL_MINUTES = 30
HOLD_CARD_FIELDS = ("name", "status", "currency", "balance", "reserved_amount", "expires_on")


def get_hold_ttl_minutes(gateway: str | None = None) -> int:
	if gateway:
		settings_doctype = frappe.get_cached_value("Payment Gateway Profile", gateway, "gateway_settings")
		if settings_doctype:
			timeout = getattr(frappe.get_cached_doc(settings_doctype), "pending_timeout_seconds", None)
			if cint(timeout) >= 60:
				return max(cint(timeout) // 60, 1)
	return DEFAULT_HOLD_TTL_MINUTES


def lock_gift_cards_sorted(card_names: list[str]) -> dict[str, frappe._dict]:
	"""Acquire InnoDB row locks on gift cards in deterministic ascending `name` order."""
	unique_names = sorted({cstr(name).strip() for name in card_names if cstr(name).strip()})
	if not unique_names:
		return {}
	card = frappe.qb.DocType(GIFT_CARD_DOCTYPE)
	with latest_committed_reads():
		rows = (
			frappe.qb.from_(card)
			.select(*(card[field] for field in HOLD_CARD_FIELDS))
			.where(card.name.isin(unique_names))
			.orderby(card.name)
			.for_update()
			.run(as_dict=True)
		)
	return {cstr(row.name): row for row in rows}


def lock_holds_sorted(filters: dict) -> list[frappe._dict]:
	hold = frappe.qb.DocType(HOLD_DOCTYPE)
	query = frappe.qb.from_(hold).select(
		hold.name,
		hold.gift_card,
		hold.status,
		hold.quotation,
		hold.gateway_payment_request,
		hold.amount,
		hold.currency,
		hold.expires_at,
	)
	for field, value in filters.items():
		if isinstance(value, list | tuple | set):
			values = list(value)
			if not values:
				return []
			query = query.where(hold[field].isin(values))
		elif value is None:
			query = query.where(hold[field].isnull())
		else:
			query = query.where(hold[field] == value)
	with latest_committed_reads():
		return query.orderby(hold.name).for_update().run(as_dict=True)


def get_positive_allocations(allocations: list[dict]) -> list[dict]:
	return sorted(
		[row for row in (allocations or []) if flt(row.get("amount")) > 0 and row.get("gift_card")],
		key=lambda row: cstr(row["gift_card"]),
	)


def has_unlinked_active_hold(quotation_name: str) -> bool:
	hold = frappe.qb.DocType(HOLD_DOCTYPE)
	with latest_committed_reads():
		rows = (
			frappe.qb.from_(hold)
			.select(hold.name)
			.where(
				(hold.quotation == quotation_name)
				& (hold.status == HOLD_ACTIVE)
				& (hold.gateway_payment_request.isnull() | (hold.gateway_payment_request == ""))
				& (hold.expires_at > now_datetime())
			)
			.limit(1)
			.run()
		)
	return bool(rows)


def create_holds_for_quotation(
	quotation,
	allocations: list[dict] | None = None,
	*,
	ttl_minutes: int = DEFAULT_HOLD_TTL_MINUTES,
) -> list[str]:
	"""Atomically verify spendable balances and reserve holds for a split-tender checkout."""
	positive = get_positive_allocations(
		allocations if allocations is not None else get_gift_card_allocations(quotation)
	)
	if not positive:
		return []

	if has_unlinked_active_hold(quotation.name):
		frappe.throw(
			_(
				"A payment is already in progress for this order. Finish or cancel it before changing your cart."
			),
			title=_("Checkout In Progress"),
		)

	precision = get_doc_precision(quotation)
	cards_by_name = lock_gift_cards_sorted([row["gift_card"] for row in positive])
	validate_cards_for_reservation(cards_by_name, positive, quotation.currency, precision)

	expires_at = add_to_date(now_datetime(), minutes=max(cint(ttl_minutes), 1))
	hold_names: list[str] = []
	# Checkout start runs as a shopper without direct Commera Gift Card Hold create rights.
	with system_user_session():
		for row in positive:
			card = cards_by_name[cstr(row["gift_card"])]
			amount = flt(row["amount"], precision)
			hold = frappe.get_doc(
				{
					"doctype": HOLD_DOCTYPE,
					"gift_card": card.name,
					"status": HOLD_ACTIVE,
					"quotation": quotation.name,
					"amount": amount,
					"currency": card.currency,
					"expires_at": expires_at,
				}
			)
			hold.insert(ignore_permissions=True)
			hold_names.append(hold.name)
			new_reserved = flt(flt(card.reserved_amount) + amount, precision)
			frappe.db.set_value(
				GIFT_CARD_DOCTYPE, card.name, "reserved_amount", new_reserved, update_modified=False
			)
			card.reserved_amount = new_reserved
	return hold_names


def bind_holds_to_payment_request(hold_names: list[str], payment_request_name: str) -> None:
	if not hold_names or not payment_request_name:
		return
	hold = frappe.qb.DocType(HOLD_DOCTYPE)
	(
		frappe.qb.update(hold)
		.set(hold.gateway_payment_request, payment_request_name)
		.where(hold.name.isin(hold_names))
		.run()
	)


def release_holds_by_names(
	hold_names: list[str],
	*,
	target_status: str = HOLD_RELEASED,
	expired_before=None,
) -> list[str]:
	"""Atomically transition Active holds to Released/Expired and decrement reserved_amount."""
	unique_names = sorted({cstr(name).strip() for name in hold_names if cstr(name).strip()})
	if not unique_names:
		return []

	card_names = frappe.get_all(
		HOLD_DOCTYPE,
		filters={"name": ("in", unique_names), "status": HOLD_ACTIVE},
		pluck="gift_card",
	)
	if not card_names:
		return []

	# Always lock Gift Cards in ascending name order before locking Hold rows.
	cards_by_name = lock_gift_cards_sorted(card_names)
	holds = lock_holds_sorted({"name": unique_names, "status": HOLD_ACTIVE})
	cutoff = get_datetime(expired_before) if expired_before is not None else None

	released_by_card: dict[str, float] = {}
	released_names: list[str] = []
	for hold in holds:
		if hold.status != HOLD_ACTIVE:
			continue
		if cutoff is not None and get_datetime(hold.expires_at) > cutoff:
			continue
		released_names.append(hold.name)
		card_name = cstr(hold.gift_card)
		card = cards_by_name.get(card_name)
		precision = get_currency_precision(hold.currency or (card.currency if card else None))
		released_by_card[card_name] = flt(
			released_by_card.get(card_name, 0.0) + flt(hold.amount, precision), precision
		)

	if not released_names:
		return []

	hold_table = frappe.qb.DocType(HOLD_DOCTYPE)
	frappe.qb.update(hold_table).set(hold_table.status, target_status).where(
		hold_table.name.isin(released_names)
	).run()

	for card_name in sorted(released_by_card):
		card = cards_by_name.get(card_name)
		if not card:
			continue
		precision = get_currency_precision(card.currency)
		new_reserved = max(flt(flt(card.reserved_amount) - released_by_card[card_name], precision), 0.0)
		frappe.db.set_value(
			GIFT_CARD_DOCTYPE, card_name, "reserved_amount", new_reserved, update_modified=False
		)
	return released_names


def release_holds_for_payment_request(payment_request_name: str) -> list[str]:
	if not payment_request_name:
		return []
	hold_names = frappe.get_all(
		HOLD_DOCTYPE,
		filters={"gateway_payment_request": payment_request_name, "status": HOLD_ACTIVE},
		pluck="name",
	)
	return release_holds_by_names(hold_names, target_status=HOLD_RELEASED)


def expire_overdue_holds(as_of=None) -> list[str]:
	cutoff = get_datetime(as_of) if as_of is not None else now_datetime()
	overdue = frappe.get_all(
		HOLD_DOCTYPE,
		filters={"status": HOLD_ACTIVE, "expires_at": ("<=", cutoff)},
		fields=["name", "gift_card"],
		order_by="gift_card asc, name asc",
	)
	if not overdue:
		return []
	grouped: dict[str, list[str]] = {}
	for row in overdue:
		grouped.setdefault(cstr(row.gift_card), []).append(cstr(row.name))

	expired: list[str] = []
	for card_name in sorted(grouped):
		savepoint = f"gc_hold_exp_{frappe.generate_hash(length=8)}"
		frappe.db.savepoint(savepoint)
		try:
			expired.extend(
				release_holds_by_names(grouped[card_name], target_status=HOLD_EXPIRED, expired_before=cutoff)
			)
		except Exception:
			frappe.db.rollback(save_point=savepoint)
			frappe.log_error(
				title="Gift card hold expiry failed",
				reference_doctype=GIFT_CARD_DOCTYPE,
				reference_name=card_name,
			)
	return expired


def verify_locked_gift_cards_for_full_checkout(quotation) -> list[dict]:
	"""Lock sorted gift cards and confirm spendable balances cover 100% gift card placement."""
	positive = get_positive_allocations(get_gift_card_allocations(quotation))
	if not positive:
		return []
	precision = get_doc_precision(quotation)
	cards_by_name = lock_gift_cards_sorted([row["gift_card"] for row in positive])
	validate_cards_for_reservation(cards_by_name, positive, quotation.currency, precision)
	return positive


def prepare_split_tender_capture(quotation, payment_request_name: str) -> dict:
	"""Lock gift cards + holds on gateway Paid and verify funds without ever allowing negative balance."""
	positive = get_positive_allocations(get_gift_card_allocations(quotation))
	if not positive:
		return {"allocations": [], "holds_by_card": {}, "shortfall": None}

	precision = get_doc_precision(quotation)
	cards_by_name = lock_gift_cards_sorted([row["gift_card"] for row in positive])
	active_holds = lock_holds_sorted({"gateway_payment_request": payment_request_name, "status": HOLD_ACTIVE})
	holds_by_card: dict[str, list[frappe._dict]] = {}
	for hold in active_holds:
		holds_by_card.setdefault(cstr(hold.gift_card), []).append(hold)

	today_date = getdate(today())
	for row in positive:
		card_name = cstr(row["gift_card"])
		amount = flt(row["amount"], precision)
		card = cards_by_name.get(card_name)
		if not card or card.status != STATUS_ACTIVE:
			return {
				"allocations": positive,
				"holds_by_card": holds_by_card,
				"shortfall": _("Gift card {0} is no longer active.").format(
					row.get("masked_code") or card_name
				),
			}
		if card.expires_on and getdate(card.expires_on) < today_date:
			return {
				"allocations": positive,
				"holds_by_card": holds_by_card,
				"shortfall": _("Gift card {0} has expired.").format(row.get("masked_code") or card_name),
			}
		if card.currency != quotation.currency:
			return {
				"allocations": positive,
				"holds_by_card": holds_by_card,
				"shortfall": _("Gift card {0} currency does not match the order.").format(
					row.get("masked_code") or card_name
				),
			}
		held_for_request = flt(
			sum(flt(hold.amount, precision) for hold in holds_by_card.get(card_name, ())), precision
		)
		other_reserved = max(flt(flt(card.reserved_amount) - held_for_request, precision), 0.0)
		usable = max(flt(flt(card.balance) - other_reserved, precision), 0.0)
		if amount > usable or amount > flt(card.balance, precision):
			return {
				"allocations": positive,
				"holds_by_card": holds_by_card,
				"shortfall": _(
					"Gift card {0} no longer has enough balance ({1} available, {2} needed)."
				).format(row.get("masked_code") or card_name, usable, amount),
			}

	return {"allocations": positive, "holds_by_card": holds_by_card, "shortfall": None}


def redeem_locked_gift_cards_for_order(
	sales_order,
	sales_invoice,
	allocations: list[dict],
	*,
	active_holds_by_card: dict[str, list[frappe._dict]] | None = None,
) -> list[dict]:
	"""Atomically capture holds, debit cards with idempotency keys, and post Gift Card Payment Entries."""
	positive = get_positive_allocations(allocations)
	if not positive:
		return []

	precision = get_doc_precision(sales_order)
	holds_by_card = active_holds_by_card or {}
	cards_by_name = lock_gift_cards_sorted([row["gift_card"] for row in positive])
	redeemed: list[dict] = []

	for row in positive:
		card_name = cstr(row["gift_card"])
		amount = flt(row["amount"], precision)
		idempotency_key = f"redeem:{sales_order.name}:{card_name}"
		if existing := find_idempotent_transaction(card_name, idempotency_key, "Redeem", -amount):
			redeemed.append(
				{
					"gift_card": card_name,
					"amount": amount,
					"transaction": existing["name"],
					"payment_entry": existing.get("payment_entry"),
				}
			)
			continue

		card = cards_by_name.get(card_name)
		if not card or card.status != STATUS_ACTIVE or flt(card.balance, precision) < amount:
			frappe.throw(
				_("Gift card {0} no longer has sufficient balance for redemption.").format(
					row.get("masked_code") or card_name
				)
			)

		card_holds = holds_by_card.get(card_name, ())
		held_amount = flt(sum(flt(hold.amount, precision) for hold in card_holds), precision)
		new_balance = flt(flt(card.balance) - amount, precision)
		new_reserved = max(flt(flt(card.reserved_amount) - held_amount, precision), 0.0)
		new_status = STATUS_EXHAUSTED if new_balance == 0 else card.status

		frappe.db.set_value(
			GIFT_CARD_DOCTYPE,
			card_name,
			{"balance": new_balance, "reserved_amount": new_reserved, "status": new_status},
		)
		if card_holds:
			hold_table = frappe.qb.DocType(HOLD_DOCTYPE)
			frappe.qb.update(hold_table).set(hold_table.status, HOLD_CAPTURED).where(
				hold_table.name.isin([hold.name for hold in card_holds])
			).run()

		transaction = append_transaction(
			card_name,
			card.currency,
			transaction_type="Redeem",
			amount=-amount,
			balance_after=new_balance,
			reference_doctype="Sales Order",
			reference_name=sales_order.name,
			idempotency_key=idempotency_key,
			note=_("Redeemed on order {0}").format(sales_order.name),
		)

		sales_invoice.reload()
		payment_entry = post_gift_card_payment_entry(
			sales_invoice,
			amount,
			payment_type="Receive",
			reference_no=transaction.name,
			remarks=_("Gift card redemption {0} for {1}").format(card_name, sales_order.name),
		)
		frappe.db.set_value(
			"Commera Gift Card Transaction",
			transaction.name,
			"payment_entry",
			payment_entry.name,
			update_modified=False,
		)
		fire_gift_card_event(
			"gift_card_redeemed",
			card_name,
			key=transaction.name,
			amount=amount,
			balance_after=new_balance,
			sales_order=sales_order.name,
			transaction=transaction.name,
			note=transaction.note or None,
		)
		redeemed.append(
			{
				"gift_card": card_name,
				"amount": amount,
				"transaction": transaction.name,
				"payment_entry": payment_entry.name,
			}
		)
	return redeemed


def validate_cards_for_reservation(
	cards_by_name: dict[str, frappe._dict],
	positive_allocations: list[dict],
	currency: str,
	precision: int,
) -> None:
	today_date = getdate(today())
	for row in positive_allocations:
		card_name = cstr(row["gift_card"])
		amount = flt(row["amount"], precision)
		card = cards_by_name.get(card_name)
		if (
			not card
			or card.status != STATUS_ACTIVE
			or card.currency != currency
			or (card.expires_on and getdate(card.expires_on) < today_date)
			or get_spendable_balance(card, precision) < amount
		):
			frappe.throw(
				_("Your gift card balance changed. Please review your checkout and try again."),
				title=_("Gift Card Updated"),
				exc=CheckoutPriceChangedError,
			)
