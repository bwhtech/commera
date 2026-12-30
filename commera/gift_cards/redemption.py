# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

"""Checkout gift card tender seam: validation, allocation, gateway holds, and atomic settlement."""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Literal, NoReturn, TypeVar

import frappe
from bwh_payments_core.currency import get_minor_unit_exponent
from frappe import _
from frappe.utils.data import add_to_date, cint, cstr, flt, get_datetime, now_datetime

from commera.checkout.charges import get_charge_amount
from commera.checkout.state import CheckoutPriceChangedError
from commera.commera_payment_gateways.late_payments import alert_store_owners
from commera.discounts.codes import get_code_discount, normalize_code
from commera.gift_cards import ledger
from commera.gift_cards.accounting import SETTINGS_DOCTYPE
from commera.gift_cards.checkout import has_gift_card_items
from commera.gift_cards.codes import find_gift_card_by_code, mask_gift_card_code
from commera.gift_cards.ledger import get_currency_precision
from commera.gift_cards.queries import GIFT_CARD_DOCTYPE
from commera.gift_cards.settings import is_gift_cards_enabled
from commera.platform.db import latest_committed_reads
from commera.platform.session import system_user_session

T = TypeVar("T")

HOLD_DOCTYPE = "Commera Gift Card Hold"
HOLD_ACTIVE = "Active"
HOLD_CAPTURED = "Captured"
HOLD_RELEASED = "Released"
HOLD_EXPIRED = "Expired"
DEFAULT_HOLD_TTL_MINUTES = 30
DEFAULT_MAX_CARDS_PER_ORDER = 5
VALID_APPLY_KINDS = ("auto", "discount", "gift_card")
INVALID_GIFT_CARD_MESSAGE = (
	"We couldn't find an active gift card with that code. Check the code and try again."
)


class GiftCardRedemptionError(frappe.ValidationError):
	pass


@dataclass(slots=True)
class TenderSettlement:
	"""Locked checkout tender handle carried from placement guard through order invoicing."""

	status: Literal["empty", "locked", "shortfall"]
	total_amount: float = 0.0
	shortfall_reason: str | None = None
	_allocations: tuple[dict, ...] = field(default=(), repr=False)
	_holds_by_card: dict[str, list[frappe._dict]] = field(default_factory=dict, repr=False)
	_precision: int = field(default=2, repr=False)
	_active: bool = field(default=True, repr=False)

	@property
	def is_ready(self) -> bool:
		return self.status != "shortfall"

	@property
	def has_tenders(self) -> bool:
		return self.status == "locked" and self.total_amount > 0

	def apply_to_order(self, sales_order, quotation) -> None:
		sales_order.commera_gift_card_allocations = quotation.get("commera_gift_card_allocations")
		sales_order.commera_gift_card_amount = flt(
			quotation.get("commera_gift_card_amount"), get_doc_precision(sales_order)
		)

	def settle(self, sales_order, sales_invoice) -> list[dict]:
		if self.status == "shortfall":
			raise RuntimeError("Cannot settle gift card tender after a shortfall.")
		if not self._active:
			raise RuntimeError("Cannot settle gift card tender outside lock_for_placement().")
		if not self.has_tenders:
			return []
		release_reserved = {
			card_name: flt(sum(flt(hold.amount, self._precision) for hold in holds), self._precision)
			for card_name, holds in self._holds_by_card.items()
		}
		redeemed = ledger.redeem(
			self._allocations,
			sales_order=sales_order,
			sales_invoice=sales_invoice,
			release_reserved=release_reserved,
			precision=self._precision,
		)
		hold_names = [
			hold.name
			for holds in self._holds_by_card.values()
			for hold in holds
			if hold.status == HOLD_ACTIVE
		]
		if hold_names:
			hold_table = frappe.qb.DocType(HOLD_DOCTYPE)
			frappe.qb.update(hold_table).set(hold_table.status, HOLD_CAPTURED).where(
				hold_table.name.isin(hold_names)
			).run()
		return redeemed


def throw_invalid_gift_card() -> NoReturn:
	frappe.throw(
		_("We couldn't find an active gift card with that code. Check the code and try again."),
		GiftCardRedemptionError,
	)


def throw_invalid_code() -> NoReturn:
	frappe.throw(
		_(
			"We couldn't apply that code. Check that it's a valid discount code or active gift card and try again."
		),
		GiftCardRedemptionError,
	)


def _format_max_cards_error(max_cards: int) -> str:
	if max_cards == 1:
		return _("You can apply at most 1 gift card to an order.")
	return _("You can apply at most {0} gift cards to an order.").format(max_cards)


def apply_code(cart, code: str, *, kind: str = "auto") -> dict:
	"""Apply a discount or gift card code to `cart` without touching session locks."""
	raw_code = cstr(code).strip()
	if not raw_code:
		frappe.throw(_("Enter a discount code or gift card code."))
	resolved_kind = cstr(kind or "auto").strip().lower()
	if resolved_kind not in VALID_APPLY_KINDS:
		frappe.throw(_("Unsupported code kind: {0}.").format(kind), GiftCardRedemptionError)

	if resolved_kind == "gift_card":
		card_name = _add_gift_card_to_cart(cart, raw_code, kind="gift_card")
		return {"kind": "gift_card", "gift_card": card_name}

	normalized_discount = normalize_code(raw_code)
	if resolved_kind == "discount" or get_code_discount(normalized_discount) or not is_gift_cards_enabled():
		cart.add_discount_code(raw_code)
		return {"kind": "discount", "code": normalized_discount}

	card_name = _add_gift_card_to_cart(cart, raw_code, kind="auto")
	return {"kind": "gift_card", "gift_card": card_name}


def remove_gift_card(cart, gift_card_id: str) -> bool:
	target = cstr(gift_card_id).strip()
	existing = get_cart_gift_card_ids(cart)
	remaining = [name for name in existing if name != target]
	cart.gift_cards = "\n".join(remaining) or None
	return len(remaining) < len(existing)


def prune_cart_gift_cards(cart, dropped: Sequence[dict]) -> list[str]:
	removed = []
	for entry in dropped or ():
		card_id = cstr(entry.get("gift_card")).strip()
		if card_id and remove_gift_card(cart, card_id):
			removed.append(card_id)
	return removed


def attach_cart_gift_cards(quotation, cart) -> list[str]:
	card_ids = get_cart_gift_card_ids(cart)
	quotation.flags._commera_gift_card_ids = card_ids
	return card_ids


def allocate_gift_cards_on_quotation(
	quotation, gift_card_ids=None, method=None
) -> tuple[list[dict], list[dict]]:
	"""Allocate eligible gift card balances against `grand_total` after taxes, shipping, and fees."""
	# Frappe calls doc_events as handler(doc, method); positional second arg can be the hook name.
	if isinstance(gift_card_ids, str):
		gift_card_ids = None
	if (
		not quotation
		or quotation.doctype != "Quotation"
		or cint(quotation.docstatus) != 0
		or quotation.flags.get("_commera_freeze_gift_card_allocations")
	):
		return get_gift_card_allocations(quotation), []

	card_ids = (
		deduplicate_ids(gift_card_ids) if gift_card_ids is not None else get_cart_gift_card_ids(quotation)
	)
	if not card_ids:
		_set_quotation_gift_card_fields(quotation, [], [])
		return [], []

	settings = frappe.get_cached_doc(SETTINGS_DOCTYPE)
	precision = get_doc_precision(quotation)
	states = ledger.inspect(card_ids, precision=precision)

	if not cint(settings.enabled):
		dropped = [
			_build_dropped_entry(
				card_id, states.get(card_id), _("Gift cards are not enabled for this store.")
			)
			for card_id in card_ids
		]
		_set_quotation_gift_card_fields(quotation, [], dropped)
		return [], dropped

	if has_gift_card_items(quotation) and not cint(settings.allow_gift_card_purchase_with_gift_card):
		dropped = [
			_build_dropped_entry(
				card_id, states.get(card_id), _("Gift cards cannot be used to purchase gift cards.")
			)
			for card_id in card_ids
		]
		_set_quotation_gift_card_fields(quotation, [], dropped)
		return [], dropped

	max_cards = get_max_cards_per_order(settings)
	own_reserved = _get_own_reserved_amounts(quotation, precision)
	remaining_due = flt(get_charge_amount(quotation), precision)
	allocations: list[dict] = []
	dropped: list[dict] = []

	for card_id in card_ids:
		state = states.get(card_id)
		if len(allocations) >= max_cards:
			dropped.append(_build_dropped_entry(card_id, state, _format_max_cards_error(max_cards)))
			continue
		usable = state.usable_balance(own_reserved.get(card_id, 0.0), precision=precision) if state else 0.0
		if reason := _get_ineligible_state_reason(state, usable, quotation.currency):
			dropped.append(_build_dropped_entry(card_id, state, reason))
			continue

		allocated = flt(min(usable, remaining_due), precision)
		remaining_due = max(flt(remaining_due - allocated, precision), 0.0)
		allocations.append(
			{
				"gift_card": state.name,
				"masked_code": mask_gift_card_code(state.last_characters),
				"last_characters": state.last_characters,
				"amount": allocated,
				"balance": usable,
				"remaining_balance": max(flt(usable - allocated, precision), 0.0),
				"currency": state.currency,
			}
		)

	_set_quotation_gift_card_fields(quotation, allocations, dropped)
	return allocations, dropped


def refresh_quotation_gift_cards(quotation, *, persist: bool = True) -> list[dict]:
	"""Recompute allocations from live balances; returns any cards dropped as ineligible.
	A saved change sets `flags.gift_cards_refreshed` for `keep_refreshed_gift_cards`."""
	card_ids = get_cart_gift_card_ids(quotation)
	if not card_ids:
		return []
	precision = get_doc_precision(quotation)
	previous_allocations = get_gift_card_allocations(quotation)
	previous_amount = flt(quotation.get("commera_gift_card_amount"), precision)
	allocations, dropped = allocate_gift_cards_on_quotation(quotation, card_ids)
	changed = (
		bool(dropped)
		or allocations != previous_allocations
		or flt(quotation.get("commera_gift_card_amount"), precision) != previous_amount
	)
	if changed and persist and not quotation.is_new():
		from commera.checkout.state import save_cart_quotation

		save_cart_quotation(quotation)
		_prune_session_cart_gift_cards(dropped)
		quotation.flags.gift_cards_refreshed = True
	return dropped


@contextmanager
def keep_refreshed_gift_cards(quotation) -> Iterator[None]:
	"""Keep a saved gift card refresh past a refused checkout, or every retry would refuse again."""
	try:
		yield
	except CheckoutPriceChangedError:
		if quotation.flags.pop("gift_cards_refreshed", False):
			frappe.db.commit()  # nosemgrep: frappe-manual-commit
		raise


def reserve_for_gateway(
	quotation,
	gateway: str,
	create_payment_request: Callable[[], T],
) -> T:
	"""Reserve holds, drop locks before gateway HTTP, bind on success, and release on any failure."""
	positive = _get_positive_allocations(get_gift_card_allocations(quotation))
	if not positive:
		return create_payment_request()

	hold_names = _create_holds_for_quotation(
		quotation,
		positive,
		ttl_minutes=_get_hold_ttl_minutes(gateway),
	)
	# Drop DB locks before outbound gateway HTTP; active holds protect balances across concurrent tabs.
	frappe.db.commit()  # nosemgrep: frappe-manual-commit
	try:
		payment_request = create_payment_request()
		_bind_holds_to_payment_request(hold_names, payment_request.name)
		return payment_request
	except Exception:
		# PostgreSQL refuses every query after a failed one until the transaction is rolled back.
		frappe.db.rollback()
		_release_holds_by_names(hold_names, target_status=HOLD_RELEASED)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		raise


@contextmanager
def lock_for_placement(quotation, *, payment_request=None) -> Iterator[TenderSettlement]:
	"""Lock cards (+ holds on split tender), freeze allocations, and yield a verified settlement handle."""
	positive = _get_positive_allocations(get_gift_card_allocations(quotation))
	if not positive:
		settlement = TenderSettlement(status="empty")
		try:
			yield settlement
		finally:
			settlement._active = False
		return

	precision = get_doc_precision(quotation)
	card_names = [cstr(row["gift_card"]) for row in positive]
	states = ledger.inspect(card_names, currency=quotation.currency, precision=precision, for_update=True)
	holds_by_card: dict[str, list[frappe._dict]] = {}

	if payment_request is not None:
		active_holds = _lock_holds_sorted(
			{"gateway_payment_request": payment_request.name, "status": HOLD_ACTIVE}
		)
		for hold in active_holds:
			holds_by_card.setdefault(cstr(hold.gift_card), []).append(hold)
		shortfall = _check_split_tender_shortfall(
			positive, states, holds_by_card, quotation.currency, precision
		)
		if shortfall:
			_record_shortfall(quotation, payment_request, shortfall)
			settlement = TenderSettlement(status="shortfall", shortfall_reason=shortfall)
			try:
				yield settlement
			finally:
				settlement._active = False
			return
	else:
		_validate_states_for_checkout(states, positive, quotation.currency, precision)

	previous_freeze = bool(quotation.flags.get("_commera_freeze_gift_card_allocations"))
	quotation.flags._commera_freeze_gift_card_allocations = True
	total_amount = flt(sum(flt(row["amount"], precision) for row in positive), precision)
	settlement = TenderSettlement(
		status="locked",
		total_amount=total_amount,
		_allocations=tuple(positive),
		_holds_by_card=holds_by_card,
		_precision=precision,
	)
	try:
		yield settlement
	finally:
		settlement._active = False
		quotation.flags._commera_freeze_gift_card_allocations = previous_freeze


def release_holds_for_payment_request(payment_request_name: str) -> list[str]:
	if not payment_request_name:
		return []
	hold_names = frappe.get_all(
		HOLD_DOCTYPE,
		filters={"gateway_payment_request": payment_request_name, "status": HOLD_ACTIVE},
		pluck="name",
	)
	return _release_holds_by_names(hold_names, target_status=HOLD_RELEASED)


def expire_overdue_holds(as_of=None) -> list[str]:
	"""5-minute cron: expire overdue Active holds per card in isolated savepoints."""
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
				_release_holds_by_names(grouped[card_name], target_status=HOLD_EXPIRED, expired_before=cutoff)
			)
		except Exception:
			frappe.db.rollback(save_point=savepoint)
			frappe.log_error(
				title="Gift card hold expiry failed",
				reference_doctype=GIFT_CARD_DOCTYPE,
				reference_name=card_name,
			)
	return expired


def get_cod_refusal_reason(doc) -> str | None:
	if not doc:
		return None
	if get_gift_card_amount(doc) > 0:
		return _("Cash on delivery is not available when paying with a gift card.")
	if has_gift_card_items(doc):
		return _("Cash on delivery is not available for orders containing gift cards.")
	return None


def get_gift_card_allocations(doc) -> list[dict]:
	if not doc:
		return []
	raw = doc.get("commera_gift_card_allocations")
	if not raw:
		return []
	parsed = frappe.parse_json(raw) if isinstance(raw, str) else raw
	return [row for row in parsed if isinstance(row, dict)] if isinstance(parsed, list) else []


def get_gift_card_amount(doc) -> float:
	if not doc:
		return 0.0
	precision = get_doc_precision(doc)
	if stored := flt(doc.get("commera_gift_card_amount"), precision):
		return stored
	allocations = get_gift_card_allocations(doc)
	return flt(sum(flt(row.get("amount"), precision) for row in allocations), precision)


def get_amount_due(doc) -> float:
	if not doc:
		return 0.0
	precision = get_doc_precision(doc)
	return max(flt(get_charge_amount(doc) - get_gift_card_amount(doc), precision), 0.0)


def get_cart_gift_card_ids(doc) -> list[str]:
	if not doc:
		return []
	if getattr(doc, "doctype", None) == "Commera Cart":
		return deduplicate_ids(cstr(doc.get("gift_cards")).splitlines())
	if doc.get("flags") and doc.flags.get("_commera_gift_card_ids") is not None:
		return deduplicate_ids(doc.flags.get("_commera_gift_card_ids"))
	return deduplicate_ids(row.get("gift_card") for row in get_gift_card_allocations(doc))


def get_max_cards_per_order(settings=None) -> int:
	resolved = settings or frappe.get_cached_doc(SETTINGS_DOCTYPE)
	return cint(resolved.max_cards_per_order) or DEFAULT_MAX_CARDS_PER_ORDER


def get_doc_precision(doc) -> int:
	currency = doc.get("currency") if doc else None
	doc_precision = 0
	if doc and hasattr(doc, "precision"):
		try:
			doc_precision = cint(doc.precision("grand_total"))
		except Exception:
			pass
	if not doc_precision:
		doc_precision = cint(frappe.get_precision("Quotation", "grand_total", currency))
	if currency:
		return max(doc_precision or 2, cint(get_minor_unit_exponent(currency)))
	return doc_precision or 2


def deduplicate_ids(values) -> list[str]:
	return list(dict.fromkeys(cstr(value).strip() for value in (values or ()) if cstr(value).strip()))


def _add_gift_card_to_cart(cart, code: str, *, kind: str = "gift_card") -> str:
	preview = cart.get_quotation_preview()
	existing_ids = get_cart_gift_card_ids(cart)
	settings = frappe.get_cached_doc(SETTINGS_DOCTYPE)
	if not cint(settings.enabled):
		frappe.throw(_("Gift cards are not enabled for this store."), GiftCardRedemptionError)

	card_name = None
	state = None
	precision = get_currency_precision(preview.currency)
	if kind == "auto":
		card_name = find_gift_card_by_code(code)
		if not card_name:
			throw_invalid_code()
		state = ledger.inspect(card_name, precision=precision).get(card_name)
		if not state or not state.is_spendable:
			throw_invalid_code()

	if has_gift_card_items(preview) and not cint(settings.allow_gift_card_purchase_with_gift_card):
		frappe.throw(_("Gift cards cannot be used to purchase gift cards."), GiftCardRedemptionError)

	max_cards = get_max_cards_per_order(settings)
	if len(existing_ids) >= max_cards:
		frappe.throw(_format_max_cards_error(max_cards), GiftCardRedemptionError)

	if card_name is None:
		card_name = find_gift_card_by_code(code)
	if not card_name:
		throw_invalid_gift_card()
	if card_name in existing_ids:
		frappe.throw(_("This gift card is already applied to your cart."), GiftCardRedemptionError)

	if state is None:
		state = ledger.inspect(card_name, precision=precision).get(card_name)
	if not state or not state.is_spendable:
		throw_invalid_gift_card()
	if preview.currency and state.currency != cstr(preview.currency).strip().upper():
		frappe.throw(
			_("This gift card is in {0} and cannot be used for a {1} order.").format(
				state.currency, preview.currency
			),
			GiftCardRedemptionError,
		)

	cart.gift_cards = "\n".join([*existing_ids, state.name])
	return state.name


def _create_holds_for_quotation(quotation, positive: list[dict], *, ttl_minutes: int) -> list[str]:
	if _has_unlinked_active_hold(quotation.name):
		frappe.throw(
			_(
				"A payment is already in progress for this order. Finish or cancel it before changing your cart."
			),
			title=_("Checkout In Progress"),
		)

	precision = get_doc_precision(quotation)
	deltas = {cstr(row["gift_card"]): flt(row["amount"], precision) for row in positive}
	try:
		states = ledger.adjust_reservations(deltas, precision=precision, currency=quotation.currency)
	except frappe.ValidationError:
		frappe.throw(
			_("Your gift card balance changed. Please review your checkout and try again."),
			title=_("Gift Card Updated"),
			exc=CheckoutPriceChangedError,
		)

	expires_at = add_to_date(now_datetime(), minutes=max(cint(ttl_minutes), 1))
	hold_names: list[str] = []
	# Checkout start runs as a shopper without direct Commera Gift Card Hold create rights.
	with system_user_session():
		for row in positive:
			card_name = cstr(row["gift_card"])
			state = states[card_name]
			hold = frappe.get_doc(
				{
					"doctype": HOLD_DOCTYPE,
					"gift_card": state.name,
					"status": HOLD_ACTIVE,
					"quotation": quotation.name,
					"amount": flt(row["amount"], precision),
					"currency": state.currency,
					"expires_at": expires_at,
				}
			)
			hold.insert(ignore_permissions=True)
			hold_names.append(hold.name)
	return hold_names


def _release_holds_by_names(
	hold_names: Sequence[str],
	*,
	target_status: str,
	expired_before=None,
) -> list[str]:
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
	states = ledger.inspect(card_names, for_update=True)
	holds = _lock_holds_sorted({"name": unique_names, "status": HOLD_ACTIVE})
	cutoff = get_datetime(expired_before) if expired_before is not None else None

	released_by_card: dict[str, tuple[float, int]] = {}
	released_names: list[str] = []
	for hold in holds:
		if hold.status != HOLD_ACTIVE:
			continue
		if cutoff is not None and get_datetime(hold.expires_at) > cutoff:
			continue
		released_names.append(hold.name)
		card_name = cstr(hold.gift_card)
		state = states.get(card_name)
		precision = get_currency_precision(hold.currency or (state.currency if state else None))
		prev_amount, _prev_prec = released_by_card.get(card_name, (0.0, precision))
		released_by_card[card_name] = (flt(prev_amount + flt(hold.amount, precision), precision), precision)

	if not released_names:
		return []

	hold_table = frappe.qb.DocType(HOLD_DOCTYPE)
	frappe.qb.update(hold_table).set(hold_table.status, target_status).where(
		hold_table.name.isin(released_names)
	).run()

	for card_name in sorted(released_by_card):
		amount, precision = released_by_card[card_name]
		ledger.adjust_reservations({card_name: -amount}, precision=precision)
	return released_names


def _bind_holds_to_payment_request(hold_names: Sequence[str], payment_request_name: str) -> None:
	if not hold_names or not payment_request_name:
		return
	hold = frappe.qb.DocType(HOLD_DOCTYPE)
	(
		frappe.qb.update(hold)
		.set(hold.gateway_payment_request, payment_request_name)
		.where(hold.name.isin(list(hold_names)))
		.run()
	)


def _check_split_tender_shortfall(
	positive: list[dict],
	states: dict[str, ledger.CardState],
	holds_by_card: dict[str, list[frappe._dict]],
	currency: str,
	precision: int,
) -> str | None:
	expected_currency = cstr(currency).strip().upper()
	for row in positive:
		card_name = cstr(row["gift_card"])
		label = row.get("masked_code") or card_name
		amount = flt(row["amount"], precision)
		state = states.get(card_name)
		if not state or state.status != ledger.STATUS_ACTIVE:
			return _("Gift card {0} is no longer active.").format(label)
		if state.is_expired:
			return _("Gift card {0} has expired.").format(label)
		if state.currency != expected_currency:
			return _("Gift card {0} currency does not match the order.").format(label)
		own_reserved = flt(
			sum(flt(hold.amount, precision) for hold in holds_by_card.get(card_name, ())), precision
		)
		usable = state.usable_balance(own_reserved, precision=precision)
		if amount > usable or amount > state.balance:
			return _("Gift card {0} no longer has enough balance ({1} available, {2} needed).").format(
				label, usable, amount
			)
	return None


def _record_shortfall(quotation, payment_request, reason: str) -> None:
	release_holds_for_payment_request(payment_request.name)
	payment_request.db_set(
		{"status_reason_code": "gift_card_shortfall", "status_reason": reason},
		update_modified=False,
	)
	frappe.log_error(
		title=_("Split-tender gift card shortfall on {0}").format(payment_request.name),
		message=reason,
		reference_doctype="Quotation",
		reference_name=quotation.name,
		defer_insert=True,
	)
	alert_store_owners(quotation, payment_request, kind="gift_card_shortfall", reason=reason)


def _validate_states_for_checkout(
	states: dict[str, ledger.CardState],
	positive: list[dict],
	currency: str,
	precision: int,
) -> None:
	expected_currency = cstr(currency).strip().upper()
	for row in positive:
		card_name = cstr(row["gift_card"])
		amount = flt(row["amount"], precision)
		state = states.get(card_name)
		if (
			not state
			or not state.is_spendable
			or state.currency != expected_currency
			or state.available_balance < amount
		):
			frappe.throw(
				_("Your gift card balance changed. Please review your checkout and try again."),
				title=_("Gift Card Updated"),
				exc=CheckoutPriceChangedError,
			)


def _lock_holds_sorted(filters: dict) -> list[frappe._dict]:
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
	for field_name, value in filters.items():
		if isinstance(value, list | tuple | set):
			values = list(value)
			if not values:
				return []
			query = query.where(hold[field_name].isin(values))
		elif value is None:
			query = query.where(hold[field_name].isnull())
		else:
			query = query.where(hold[field_name] == value)
	with latest_committed_reads():
		return query.orderby(hold.name).for_update().run(as_dict=True)


def _has_unlinked_active_hold(quotation_name: str) -> bool:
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


def _get_hold_ttl_minutes(gateway: str | None = None) -> int:
	if gateway:
		settings_doctype = frappe.get_cached_value("Payment Gateway Profile", gateway, "gateway_settings")
		if settings_doctype:
			timeout = getattr(frappe.get_cached_doc(settings_doctype), "pending_timeout_seconds", None)
			if cint(timeout) >= 60:
				return max(cint(timeout) // 60, 1)
	return DEFAULT_HOLD_TTL_MINUTES


def _get_positive_allocations(allocations: Sequence[dict]) -> list[dict]:
	return sorted(
		[row for row in (allocations or ()) if flt(row.get("amount")) > 0 and row.get("gift_card")],
		key=lambda row: cstr(row["gift_card"]),
	)


def _get_own_reserved_amounts(quotation, precision: int) -> dict[str, float]:
	"""What this checkout's own pending payments reserve per card. Unlinked holds are still in flight."""
	quotation_name = quotation.flags.get("_commera_open_quotation") or quotation.get("name")
	if not quotation_name:
		return {}
	hold = frappe.qb.DocType(HOLD_DOCTYPE)
	payment_request = frappe.qb.DocType("Gateway Payment Request")
	rows = (
		frappe.qb.from_(hold)
		.inner_join(payment_request)
		.on(payment_request.name == hold.gateway_payment_request)
		.select(hold.gift_card, hold.amount)
		.where(
			(hold.quotation == quotation_name)
			& (hold.status == HOLD_ACTIVE)
			& (payment_request.status == "Pending")
		)
		.run(as_dict=True)
	)
	reserved: dict[str, float] = {}
	for row in rows:
		card_name = cstr(row.gift_card)
		reserved[card_name] = flt(reserved.get(card_name, 0.0) + flt(row.amount, precision), precision)
	return reserved


def _prune_session_cart_gift_cards(dropped: Sequence[dict]) -> None:
	if not dropped:
		return
	from commera.commera.doctype.commera_cart.commera_cart import get_session_cart

	server_cart = get_session_cart()
	if server_cart and prune_cart_gift_cards(server_cart, dropped):
		server_cart.save(ignore_permissions=True)


def _get_ineligible_state_reason(
	state: ledger.CardState | None, usable: float, currency: str | None
) -> str | None:
	if not state or state.status != ledger.STATUS_ACTIVE or state.is_expired or usable <= 0:
		return _("Gift card is no longer available.")
	if currency and state.currency != cstr(currency).strip().upper():
		return _("Gift card currency {0} does not match {1}.").format(state.currency, currency)
	return None


def _build_dropped_entry(card_id: str, state: ledger.CardState | None, reason: str) -> dict:
	last_characters = state.last_characters if state else ""
	return {
		"gift_card": card_id,
		"masked_code": mask_gift_card_code(last_characters),
		"last_characters": last_characters,
		"reason": reason,
		"removed": True,
	}


def _set_quotation_gift_card_fields(quotation, allocations: list[dict], dropped: list[dict]) -> None:
	precision = get_doc_precision(quotation)
	quotation.commera_gift_card_allocations = (
		frappe.as_json(allocations, indent=None) if allocations else None
	)
	quotation.commera_gift_card_amount = flt(
		sum(flt(row["amount"], precision) for row in allocations), precision
	)
	quotation.flags.dropped_gift_cards = dropped
