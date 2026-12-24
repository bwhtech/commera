# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

"""Headless Storefront SDK helpers for gift card balance checks, shopper wallet, and tokenized card views."""

from __future__ import annotations

from urllib.parse import quote

import frappe
from frappe import _
from frappe.query_builder import DocType
from frappe.query_builder.functions import Lower
from frappe.utils.data import cint, cstr, flt, getdate, today
from pypika import Order

from commera.core import get_party
from commera.gift_cards.accounting import SETTINGS_DOCTYPE
from commera.gift_cards.codes import (
	find_gift_card_by_code,
	get_gift_card_secret_code,
	mask_gift_card_code,
)
from commera.gift_cards.ledger import (
	STATUS_ACTIVE,
	STATUS_DISABLED,
	STATUS_EXPIRED,
	STATUS_FROZEN,
	STATUS_SCHEDULED,
)
from commera.gift_cards.qr import render_qr_svg
from commera.gift_cards.queries import GIFT_CARD_DOCTYPE, TRANSACTION_DOCTYPE
from commera.gift_cards.redemption import (
	GiftCardRedemptionError,
	get_spendable_balance,
	throw_invalid_gift_card,
)
from commera.sdk import format as format_sdk
from commera.sdk.account import get_shopper
from commera.sdk.lines import LineProducts
from commera.sdk.types import (
	GiftCardBalance,
	GiftCardCustomerView,
	GiftCardProductView,
	GiftCardView,
	ShopperGiftCard,
	ShopperGiftCardTransaction,
)

__all__ = ["check_balance", "get_card_view", "list_my_gift_cards"]

UNAVAILABLE_BALANCE_STATUSES = frozenset({STATUS_DISABLED, STATUS_FROZEN, STATUS_SCHEDULED})
RECENT_TRANSACTIONS_PER_CARD = 20
BALANCE_FIELDS = (
	"name",
	"last_characters",
	"status",
	"balance",
	"reserved_amount",
	"initial_value",
	"currency",
	"expires_on",
)
SHOPPER_CARD_FIELDS = (
	"name",
	"last_characters",
	"public_token",
	"status",
	"currency",
	"initial_value",
	"balance",
	"reserved_amount",
	"expires_on",
	"sales_order",
	"recipient_name",
	"recipient_email",
)
SHOPPER_TRANSACTION_FIELDS = (
	"name",
	"gift_card",
	"transaction_type",
	"amount",
	"balance_after",
	"currency",
	"reference_doctype",
	"reference_name",
	"processed_at",
)
CARD_VIEW_FIELDS = (
	"name",
	"last_characters",
	"public_token",
	"status",
	"currency",
	"initial_value",
	"balance",
	"reserved_amount",
	"expires_on",
	"send_on",
	"customer",
	"item_code",
	"recipient_name",
	"recipient_email",
	"recipient_message",
	"template_suffix",
)


def check_balance(code: str) -> GiftCardBalance:
	"""Return masked balance details when public balance lookup is enabled; never enumerate unavailable cards."""
	settings = frappe.get_cached_doc(SETTINGS_DOCTYPE)
	if not cint(settings.enabled) or not cint(settings.enable_public_balance_checker):
		frappe.throw(_("Gift card balance lookup is not enabled for this store."), GiftCardRedemptionError)

	card_name = find_gift_card_by_code(code)
	if not card_name:
		throw_invalid_gift_card()

	card = frappe.db.get_value(GIFT_CARD_DOCTYPE, card_name, BALANCE_FIELDS, as_dict=True)
	if not card or card.status in UNAVAILABLE_BALANCE_STATUSES:
		throw_invalid_gift_card()

	status = get_effective_status(card)
	balance = get_spendable_balance(card)
	initial_value = flt(card.initial_value, 2)
	last_characters = cstr(card.last_characters)
	return {
		"masked_code": mask_gift_card_code(last_characters),
		"last_characters": last_characters,
		"balance": balance,
		"initial_value": initial_value,
		"currency": card.currency,
		"status": status,
		"expires_on": cstr(card.expires_on) if card.expires_on else None,
		"formatted_expires_on": format_sdk.date(card.expires_on, "long") if card.expires_on else None,
		"formatted_balance": format_sdk.money(balance, card.currency),
		"formatted_initial_value": format_sdk.money(initial_value, card.currency),
	}


def list_my_gift_cards() -> list[ShopperGiftCard]:
	"""Return gift cards owned by or delivered to the signed-in shopper, with live balances and recent ledger rows."""
	user = get_shopper()
	card = DocType(GIFT_CARD_DOCTYPE)
	condition = get_shopper_gift_card_condition(card, user)
	if condition is None:
		return []
	rows = (
		frappe.qb.from_(card)
		.select(*(card[field] for field in SHOPPER_CARD_FIELDS))
		.where(condition)
		.orderby(card.creation, order=Order.desc)
		.run(as_dict=True)
	)
	if not rows:
		return []

	transactions_by_card = read_recent_transactions([cstr(row.name) for row in rows])
	return [serialize_shopper_gift_card(row, transactions_by_card.get(cstr(row.name), [])) for row in rows]


def get_card_view(token: str) -> GiftCardView:
	"""Build the tokenized gift card presentation payload reused by headless clients and /gift-cards/<token>."""
	clean_token = cstr(token).strip()
	if not clean_token:
		frappe.throw(_("Gift card not found."), frappe.DoesNotExistError)

	card = frappe.db.get_value(
		GIFT_CARD_DOCTYPE, {"public_token": clean_token}, CARD_VIEW_FIELDS, as_dict=True
	)
	if not card:
		frappe.throw(_("Gift card not found."), frappe.DoesNotExistError)

	scheduled = card.status == STATUS_SCHEDULED
	frozen = card.status == STATUS_FROZEN
	disabled = card.status == STATUS_DISABLED
	expired = card.status == STATUS_EXPIRED or is_past_expiry(card.expires_on)
	enabled = not (disabled or frozen or scheduled)
	status = get_effective_status(card)
	balance = get_spendable_balance(card)
	initial_value = flt(card.initial_value, 2)
	last_four = cstr(card.last_characters)[-4:]
	redeemable = bool(enabled and not expired and balance > 0)
	code = get_gift_card_secret_code(card.name) if redeemable else None
	qr_identifier = code
	qr_svg = render_qr_svg(qr_identifier) if qr_identifier else None

	return {
		"code": code,
		"last_four_characters": last_four,
		"masked_code": mask_gift_card_code(last_four),
		"balance": balance,
		"initial_value": initial_value,
		"currency": cstr(card.currency),
		"formatted_balance": format_sdk.money(balance, card.currency),
		"formatted_initial_value": format_sdk.money(initial_value, card.currency),
		"status": status,
		"enabled": enabled,
		"redeemable": redeemable,
		"expired": expired,
		"frozen": frozen,
		"scheduled": scheduled,
		"expires_on": cstr(card.expires_on) if card.expires_on else None,
		"formatted_expires_on": format_sdk.date(card.expires_on, "long") if card.expires_on else None,
		"send_on": cstr(card.send_on) if card.send_on else None,
		"formatted_send_on": format_sdk.date(card.send_on, "long") if card.send_on else "",
		"recipient": {
			"name": card.recipient_name or None,
			"email": card.recipient_email or None,
			"message": card.recipient_message or None,
		},
		"customer": get_customer_display(card.customer),
		"product": get_product_display(card.item_code),
		"qr_identifier": qr_identifier,
		"qr_svg": qr_svg,
		"pass_url": None,
		"template_suffix": cstr(card.template_suffix).strip() or None,
		"url": format_sdk.url(f"/gift-cards/{quote(clean_token)}"),
		"shop_url": format_sdk.url("/"),
	}


def get_customer_display(customer: str | None) -> GiftCardCustomerView | None:
	if not customer:
		return None
	customer_name = frappe.db.get_value("Customer", customer, "customer_name")
	clean_name = cstr(customer_name).strip()
	return {"name": clean_name} if clean_name else None


def get_product_display(item_code: str | None) -> GiftCardProductView | None:
	code = cstr(item_code).strip()
	if not code:
		return None
	line_products = LineProducts([code])
	if cart_product := line_products.get_cart_products().get(code):
		return {
			"handle": cart_product["handle"],
			"title": cart_product["title"],
			"variant_title": cart_product["variant_title"] or None,
			"image": cart_product["image"],
		}
	return {
		"handle": None,
		"title": line_products.get_label(code),
		"variant_title": None,
		"image": None,
	}


def get_shopper_gift_card_condition(card, user: str):
	email = cstr(frappe.db.get_value("User", user, "email")).strip().lower()
	party = get_party(user, create=False)
	not_gifted_elsewhere = card.send_to_recipient == 0
	if email:
		not_gifted_elsewhere = not_gifted_elsewhere | (Lower(card.recipient_email) == email)

	condition = None
	if party:
		condition = (card.customer == party.name) & not_gifted_elsewhere
	if email:
		purchaser_condition = (card.send_to_recipient == 0) & (Lower(card.purchaser_email) == email)
		recipient_condition = (Lower(card.recipient_email) == email) & (card.status != STATUS_SCHEDULED)
		email_condition = purchaser_condition | recipient_condition
		condition = email_condition if condition is None else (condition | email_condition)
	return condition


def read_recent_transactions(card_names: list[str]) -> dict[str, list[ShopperGiftCardTransaction]]:
	rows = frappe.get_all(
		TRANSACTION_DOCTYPE,
		filters={"gift_card": ("in", card_names)},
		fields=list(SHOPPER_TRANSACTION_FIELDS),
		order_by="processed_at desc, creation desc, name desc",
	)
	grouped: dict[str, list[ShopperGiftCardTransaction]] = {}
	for row in rows:
		bucket = grouped.setdefault(cstr(row.gift_card), [])
		if len(bucket) >= RECENT_TRANSACTIONS_PER_CARD:
			continue
		amount = flt(row.amount, 2)
		balance_after = flt(row.balance_after, 2)
		bucket.append(
			{
				"name": cstr(row.name),
				"transaction_type": cstr(row.transaction_type),
				"amount": amount,
				"formatted_amount": format_sdk.money(amount, row.currency),
				"balance_after": balance_after,
				"formatted_balance_after": format_sdk.money(balance_after, row.currency),
				"currency": cstr(row.currency),
				"reference_doctype": row.reference_doctype or None,
				"reference_name": row.reference_name or None,
				"processed_at": cstr(row.processed_at) if row.processed_at else None,
			}
		)
	return grouped


def serialize_shopper_gift_card(row, transactions: list[ShopperGiftCardTransaction]) -> ShopperGiftCard:
	balance = flt(row.balance, 2)
	reserved_amount = flt(row.reserved_amount, 2)
	available_balance = get_spendable_balance(row)
	initial_value = flt(row.initial_value, 2)
	last_characters = cstr(row.last_characters)
	return {
		"name": cstr(row.name),
		"masked_code": mask_gift_card_code(last_characters),
		"last_characters": last_characters,
		"status": get_effective_status(row),
		"currency": cstr(row.currency),
		"initial_value": initial_value,
		"balance": balance,
		"reserved_amount": reserved_amount,
		"available_balance": available_balance,
		"formatted_balance": format_sdk.money(available_balance, row.currency),
		"formatted_initial_value": format_sdk.money(initial_value, row.currency),
		"expires_on": cstr(row.expires_on) if row.expires_on else None,
		"formatted_expires_on": format_sdk.date(row.expires_on, "long") if row.expires_on else None,
		"sales_order": row.sales_order or None,
		"recipient_name": row.recipient_name or None,
		"recipient_email": row.recipient_email or None,
		"url": format_sdk.url(f"/gift-cards/{quote(cstr(row.public_token))}"),
		"transactions": transactions,
	}


def get_effective_status(card) -> str:
	if card.status == STATUS_ACTIVE and is_past_expiry(card.expires_on):
		return STATUS_EXPIRED
	return cstr(card.status)


def is_past_expiry(expires_on) -> bool:
	return bool(expires_on and getdate(expires_on) < getdate(today()))
