# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

"""Cart and checkout gift card validation, unified code application, and post-tax allocation."""

from __future__ import annotations

import frappe
from bwh_payments_core.currency import get_minor_unit_exponent
from frappe import _
from frappe.utils.data import cint, cstr, flt, getdate, today

from commera.cart_charges import get_charge_amount
from commera.discounts.codes import get_code_discount, normalize_code
from commera.gift_cards.accounting import SETTINGS_DOCTYPE
from commera.gift_cards.checkout import has_gift_card_items
from commera.gift_cards.codes import find_gift_card_by_code, mask_gift_card_code
from commera.gift_cards.ledger import STATUS_ACTIVE
from commera.gift_cards.queries import GIFT_CARD_DOCTYPE
from commera.gift_cards.settings import is_gift_cards_enabled

DEFAULT_MAX_CARDS_PER_ORDER = 5
INVALID_GIFT_CARD_MESSAGE = (
	"We couldn't find an active gift card with that code. Check the code and try again."
)
CARD_ALLOCATION_FIELDS = (
	"name",
	"last_characters",
	"status",
	"currency",
	"balance",
	"reserved_amount",
	"expires_on",
)


class GiftCardRedemptionError(frappe.ValidationError):
	pass


def throw_invalid_gift_card():
	frappe.throw(
		_("We couldn't find an active gift card with that code. Check the code and try again."),
		GiftCardRedemptionError,
	)


def get_max_cards_per_order(settings=None) -> int:
	settings = settings or frappe.get_cached_doc(SETTINGS_DOCTYPE)
	return cint(settings.max_cards_per_order) or DEFAULT_MAX_CARDS_PER_ORDER


def get_spendable_balance(card, precision: int = 2) -> float:
	if not card:
		return 0.0
	return max(flt(flt(card.balance) - flt(card.reserved_amount), precision), 0.0)


def get_cart_gift_card_ids(doc) -> list[str]:
	if not doc:
		return []
	if getattr(doc, "doctype", None) == "Commera Cart":
		return deduplicate_ids(cstr(doc.get("gift_cards")).splitlines())
	if doc.get("flags") and doc.flags.get("commera_gift_card_ids") is not None:
		return deduplicate_ids(doc.flags.get("commera_gift_card_ids"))
	return deduplicate_ids(row.get("gift_card") for row in get_gift_card_allocations(doc))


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


def validate_gift_card_for_cart(
	code: str,
	cart_currency: str | None,
	existing_ids: list[str],
	*,
	contains_gift_card: bool = False,
) -> frappe._dict:
	settings = frappe.get_cached_doc(SETTINGS_DOCTYPE)
	if not cint(settings.enabled):
		frappe.throw(_("Gift cards are not enabled for this store."), GiftCardRedemptionError)
	if contains_gift_card and not cint(settings.allow_gift_card_purchase_with_gift_card):
		frappe.throw(_("Gift cards cannot be used to purchase gift cards."), GiftCardRedemptionError)

	max_cards = get_max_cards_per_order(settings)
	if len(existing_ids) >= max_cards:
		frappe.throw(
			_("You can apply at most {0} gift cards to an order.").format(max_cards),
			GiftCardRedemptionError,
		)

	card_name = find_gift_card_by_code(code)
	if not card_name:
		throw_invalid_gift_card()
	if card_name in existing_ids:
		frappe.throw(_("This gift card is already applied to your cart."), GiftCardRedemptionError)

	card = frappe.db.get_value(GIFT_CARD_DOCTYPE, card_name, CARD_ALLOCATION_FIELDS, as_dict=True)
	if not is_card_currently_spendable(card):
		throw_invalid_gift_card()
	if cart_currency and card.currency != cart_currency:
		frappe.throw(
			_("This gift card is in {0} and cannot be used for a {1} order.").format(
				card.currency, cart_currency
			),
			GiftCardRedemptionError,
		)
	return card


def add_gift_card(cart, code: str) -> str:
	preview = cart.get_quotation_preview()
	existing_ids = get_cart_gift_card_ids(cart)
	card = validate_gift_card_for_cart(
		code,
		preview.currency,
		existing_ids,
		contains_gift_card=has_gift_card_items(preview),
	)
	cart.gift_cards = "\n".join([*existing_ids, card.name])
	return card.name


def remove_gift_card(cart, gift_card_id: str) -> bool:
	target = cstr(gift_card_id).strip()
	existing = get_cart_gift_card_ids(cart)
	remaining = [name for name in existing if name != target]
	cart.gift_cards = "\n".join(remaining) or None
	return len(remaining) < len(existing)


def apply_code(cart, code: str) -> dict:
	"""Apply either a discount code or a gift card code to `cart`, storing only card IDs."""
	raw_code = cstr(code).strip()
	if not raw_code:
		frappe.throw(_("Enter a discount code or gift card code."))

	normalized_discount = normalize_code(raw_code)
	if get_code_discount(normalized_discount):
		cart.add_discount_code(raw_code)
		return {"kind": "discount", "code": normalized_discount}

	if is_gift_cards_enabled():
		card_name = add_gift_card(cart, raw_code)
		return {"kind": "gift_card", "gift_card": card_name}

	cart.add_discount_code(raw_code)
	return {"kind": "discount", "code": normalized_discount}


def apply_code_to_session_cart(code: str) -> dict:
	from commera.sdk.cart import get_existing_cart, locked_open_checkout, save_server_cart

	with locked_open_checkout() as quotation:
		cart = get_existing_cart()
		outcome = apply_code(cart, code)
		sync_cart_codes_to_quotation(cart, quotation)
		return {**save_server_cart(cart), "applied_kind": outcome["kind"]}


def add_gift_card_to_session_cart(code: str) -> dict:
	from commera.sdk.cart import get_existing_cart, locked_open_checkout, save_server_cart

	with locked_open_checkout() as quotation:
		cart = get_existing_cart()
		add_gift_card(cart, code)
		sync_cart_codes_to_quotation(cart, quotation)
		return save_server_cart(cart)


def remove_gift_card_from_session_cart(gift_card_id: str) -> dict:
	from commera.sdk.cart import get_existing_cart, locked_open_checkout, save_server_cart

	with locked_open_checkout() as quotation:
		cart = get_existing_cart()
		remove_gift_card(cart, gift_card_id)
		sync_cart_codes_to_quotation(cart, quotation)
		return save_server_cart(cart)


def sync_cart_codes_to_quotation(cart, quotation) -> None:
	from commera.cart_charges import reprice_shipping_discount
	from commera.checkout_state import save_cart_quotation

	if not quotation:
		return
	quotation.custom_discount_codes = cart.discount_codes
	quotation.flags.commera_gift_card_ids = get_cart_gift_card_ids(cart)
	reprice_shipping_discount(quotation)
	allocate_gift_cards_on_quotation(quotation, quotation.flags.commera_gift_card_ids)
	save_cart_quotation(quotation)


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
		or quotation.flags.get("commera_freeze_gift_card_allocations")
	):
		return get_gift_card_allocations(quotation), []

	card_ids = (
		deduplicate_ids(gift_card_ids) if gift_card_ids is not None else get_cart_gift_card_ids(quotation)
	)
	if not card_ids:
		set_quotation_gift_card_fields(quotation, [], [])
		return [], []

	settings = frappe.get_cached_doc(SETTINGS_DOCTYPE)
	cards_by_name = read_cards_for_allocation(card_ids)
	precision = get_doc_precision(quotation)

	if not cint(settings.enabled):
		dropped = [
			build_dropped_entry(
				card_id, cards_by_name.get(card_id), _("Gift cards are not enabled for this store.")
			)
			for card_id in card_ids
		]
		set_quotation_gift_card_fields(quotation, [], dropped)
		return [], dropped

	if has_gift_card_items(quotation) and not cint(settings.allow_gift_card_purchase_with_gift_card):
		dropped = [
			build_dropped_entry(
				card_id, cards_by_name.get(card_id), _("Gift cards cannot be used to purchase gift cards.")
			)
			for card_id in card_ids
		]
		set_quotation_gift_card_fields(quotation, [], dropped)
		return [], dropped

	max_cards = get_max_cards_per_order(settings)
	remaining_due = flt(get_charge_amount(quotation), precision)
	allocations: list[dict] = []
	dropped: list[dict] = []

	for card_id in card_ids:
		card = cards_by_name.get(card_id)
		if len(allocations) >= max_cards:
			dropped.append(
				build_dropped_entry(
					card_id, card, _("You can apply at most {0} gift cards to an order.").format(max_cards)
				)
			)
			continue
		if reason := get_ineligible_card_reason(card, quotation.currency, precision):
			dropped.append(build_dropped_entry(card_id, card, reason))
			continue

		spendable = get_spendable_balance(card, precision)
		allocated = flt(min(spendable, remaining_due), precision)
		remaining_due = max(flt(remaining_due - allocated, precision), 0.0)
		allocations.append(
			{
				"gift_card": card.name,
				"masked_code": mask_gift_card_code(card.last_characters),
				"last_characters": cstr(card.last_characters),
				"amount": allocated,
				"balance": spendable,
				"remaining_balance": max(flt(spendable - allocated, precision), 0.0),
				"currency": card.currency,
			}
		)

	set_quotation_gift_card_fields(quotation, allocations, dropped)
	return allocations, dropped


def refresh_quotation_gift_cards(quotation, *, persist: bool = True) -> list[dict]:
	"""Recompute allocations from live balances; returns any cards dropped as ineligible."""
	card_ids = get_cart_gift_card_ids(quotation)
	if not card_ids:
		return []
	previous_allocations = get_gift_card_allocations(quotation)
	previous_amount = flt(quotation.get("commera_gift_card_amount"), get_doc_precision(quotation))
	allocations, dropped = allocate_gift_cards_on_quotation(quotation, card_ids)
	changed = (
		bool(dropped)
		or allocations != previous_allocations
		or flt(quotation.get("commera_gift_card_amount"), get_doc_precision(quotation)) != previous_amount
	)
	if changed and persist and not quotation.is_new():
		from commera.checkout_state import save_cart_quotation

		save_cart_quotation(quotation)
	return dropped


def copy_gift_card_allocations_to_order(sales_order, quotation) -> None:
	sales_order.commera_gift_card_allocations = quotation.get("commera_gift_card_allocations")
	sales_order.commera_gift_card_amount = flt(
		quotation.get("commera_gift_card_amount"), get_doc_precision(sales_order)
	)


def is_card_currently_spendable(card, precision: int = 2) -> bool:
	if not card or card.status != STATUS_ACTIVE:
		return False
	if card.expires_on and getdate(card.expires_on) < getdate(today()):
		return False
	return get_spendable_balance(card, precision) > 0


def get_ineligible_card_reason(card, currency: str | None, precision: int = 2) -> str | None:
	if not card or not is_card_currently_spendable(card, precision):
		return _("Gift card is no longer available.")
	if currency and card.currency != currency:
		return _("Gift card currency {0} does not match {1}.").format(card.currency, currency)
	return None


def read_cards_for_allocation(card_ids: list[str]) -> dict[str, frappe._dict]:
	if not card_ids:
		return {}
	rows = frappe.get_all(
		GIFT_CARD_DOCTYPE,
		filters={"name": ("in", card_ids)},
		fields=list(CARD_ALLOCATION_FIELDS),
	)
	return {cstr(row.name): row for row in rows}


def build_dropped_entry(card_id: str, card, reason: str) -> dict:
	last_characters = cstr(card.last_characters) if card else ""
	return {
		"gift_card": card_id,
		"masked_code": mask_gift_card_code(last_characters),
		"last_characters": last_characters,
		"reason": reason,
		"removed": True,
	}


def set_quotation_gift_card_fields(quotation, allocations: list[dict], dropped: list[dict]) -> None:
	precision = get_doc_precision(quotation)
	quotation.commera_gift_card_allocations = (
		frappe.as_json(allocations, indent=None) if allocations else None
	)
	quotation.commera_gift_card_amount = flt(
		sum(flt(row["amount"], precision) for row in allocations), precision
	)
	quotation.flags.dropped_gift_cards = dropped


def get_currency_precision(currency: str | None = None) -> int:
	field_precision = cint(frappe.get_precision(GIFT_CARD_DOCTYPE, "balance", currency))
	if currency:
		return max(field_precision or 2, cint(get_minor_unit_exponent(currency)))
	return field_precision or 2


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


def get_order_payment_breakdown(sales_order, *, invoice=None) -> dict:
	"""Return masked gift card and gateway payment lines for order emails and PDF invoices."""
	from commera.gift_cards.accounting import GIFT_CARD_PAYMENT_MODE
	from commera.orders.payments import describe_payment_method, read_order_payments_detail

	empty = {
		"has_gift_cards": False,
		"gift_cards": [],
		"gift_card_total": 0.0,
		"gateway_payments": [],
		"gateway_total": 0.0,
		"remaining_due": 0.0,
	}
	if not sales_order:
		return empty

	precision = get_doc_precision(sales_order)
	allocations = [
		row for row in get_gift_card_allocations(sales_order) if flt(row.get("amount"), precision) > 0
	]
	if not allocations and flt(sales_order.get("commera_gift_card_amount"), precision) <= 0:
		return empty

	gift_cards = []
	for row in allocations:
		masked = cstr(row.get("masked_code")) or mask_gift_card_code(row.get("last_characters"))
		gift_cards.append(
			{
				"gift_card": cstr(row.get("gift_card")),
				"masked_code": masked,
				"last_characters": cstr(row.get("last_characters")),
				"label": _("Gift card ({0})").format(masked),
				"amount": flt(row.get("amount"), precision),
			}
		)
	gift_card_total = flt(
		sum(row["amount"] for row in gift_cards) or sales_order.get("commera_gift_card_amount"),
		precision,
	)

	order_total = flt(get_charge_amount(invoice or sales_order), precision)
	gateway_payments = []
	if getattr(sales_order, "doctype", None) == "Sales Order" and sales_order.get("name"):
		for row in read_order_payments_detail(sales_order.name):
			if row.get("method") == GIFT_CARD_PAYMENT_MODE or flt(row.get("amount"), precision) <= 0:
				continue
			gateway_payments.append({"label": cstr(row["method"]), "amount": flt(row["amount"], precision)})

	payment_mode = cstr(sales_order.get("custom_ecommerce_payment_mode")).strip()
	if (
		not gateway_payments
		and payment_mode
		and payment_mode not in (GIFT_CARD_PAYMENT_MODE, "COD")
		and flt(order_total - gift_card_total, precision) > 0
	):
		gateway_payments.append(
			{
				"label": describe_payment_method(payment_mode) or payment_mode,
				"amount": flt(order_total - gift_card_total, precision),
			}
		)

	gateway_total = flt(sum(row["amount"] for row in gateway_payments), precision)
	if invoice is not None:
		remaining_due = max(flt(invoice.outstanding_amount, precision), 0.0)
	else:
		remaining_due = max(flt(order_total - gift_card_total - gateway_total, precision), 0.0)

	return {
		"has_gift_cards": True,
		"gift_cards": gift_cards,
		"gift_card_total": gift_card_total,
		"gateway_payments": gateway_payments,
		"gateway_total": gateway_total,
		"remaining_due": remaining_due,
	}


def get_refund_payment_method_details(payment_entry_name: str | None) -> dict:
	"""Return method label and gift card flag for a refund Payment Entry."""
	from commera.gift_cards.accounting import GIFT_CARD_PAYMENT_MODE
	from commera.gift_cards.queries import TRANSACTION_DOCTYPE

	if not payment_entry_name:
		return {"method": None, "is_gift_card": False, "masked_code": None}
	entry = frappe.db.get_value(
		"Payment Entry", payment_entry_name, ["posting_date", "mode_of_payment"], as_dict=True
	)
	if not entry:
		return {"method": None, "is_gift_card": False, "masked_code": None}
	if entry.mode_of_payment != GIFT_CARD_PAYMENT_MODE:
		return {
			"method": entry.mode_of_payment,
			"is_gift_card": False,
			"masked_code": None,
			"posting_date": entry.posting_date,
		}
	card_name = frappe.db.get_value(
		TRANSACTION_DOCTYPE,
		{"payment_entry": payment_entry_name, "transaction_type": ("in", ["Refund", "Issue"])},
		"gift_card",
	)
	last_characters = (
		frappe.db.get_value(GIFT_CARD_DOCTYPE, card_name, "last_characters") if card_name else None
	)
	masked = mask_gift_card_code(last_characters) if last_characters else None
	label = _("Gift card ({0})").format(masked) if masked else _("Gift Card")
	return {
		"method": label,
		"is_gift_card": True,
		"masked_code": masked,
		"posting_date": entry.posting_date,
	}
