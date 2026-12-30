# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

"""Read queries, masked serializers, and liability summaries for Commera Gift Cards."""

from __future__ import annotations

import frappe
from bwh_payments_core.currency import get_minor_unit_exponent
from frappe import _
from frappe.query_builder import Case
from frappe.query_builder.functions import Abs, Count, Sum
from frappe.utils.data import add_days, cint, cstr, flt, now_datetime

from commera.gift_cards.codes import mask_gift_card_code
from commera.platform.store_config import get_store_company, get_store_currency

GIFT_CARD_DOCTYPE = "Commera Gift Card"
TRANSACTION_DOCTYPE = "Commera Gift Card Transaction"

PAGE_LENGTH = 20
MAX_PAGE_LENGTH = 100

CARD_SORT_FIELDS = {
	"created": "creation",
	"balance": "balance",
	"initial_value": "initial_value",
	"expires_on": "expires_on",
	"status": "status",
}
TAB_TO_STATUS = {
	"active": "Active",
	"scheduled": "Scheduled",
	"frozen": "Frozen",
	"exhausted": "Exhausted",
	"expired": "Expired",
	"disabled": "Disabled",
}
# Secret columns (code_hash, code_secret, public_token) are intentionally excluded from every read query.
SAFE_CARD_FIELDS = (
	"name",
	"last_characters",
	"status",
	"source",
	"company",
	"currency",
	"initial_value",
	"balance",
	"reserved_amount",
	"expires_on",
	"frozen_at",
	"disabled_at",
	"status_reason",
	"customer",
	"purchaser_email",
	"send_to_recipient",
	"recipient_name",
	"recipient_email",
	"recipient_message",
	"send_on",
	"recipient_timezone_offset",
	"scheduled_send_at",
	"notification_sent_at",
	"notification_delivered_at",
	"notification_delivery_state",
	"template_suffix",
	"sales_order",
	"sales_order_item",
	"item_code",
	"unit_index",
	"issue_journal_entry",
	"breakage_journal_entry",
	"note",
	"creation",
	"modified",
)
TRANSACTION_FIELDS = (
	"name",
	"gift_card",
	"transaction_type",
	"amount",
	"balance_after",
	"currency",
	"reference_doctype",
	"reference_name",
	"payment_entry",
	"journal_entry",
	"idempotency_key",
	"note",
	"processed_at",
	"creation",
)


def get_currency_precision(currency: str | None = None) -> int:
	"""Decimals to keep for a gift card amount: never fewer than the currency's own minor unit."""
	field_precision = cint(frappe.get_precision(GIFT_CARD_DOCTYPE, "balance", currency)) or 2
	return max(field_precision, cint(get_minor_unit_exponent(currency))) if currency else field_precision


def list_gift_cards(
	*,
	tab: str = "all",
	search: str | None = None,
	start: int = 0,
	page_length: int = PAGE_LENGTH,
	sort_by: str = "created",
	sort_order: str = "desc",
	customer: str | None = None,
	source: str | None = None,
	currency: str | None = None,
) -> dict:
	if sort_by not in CARD_SORT_FIELDS:
		frappe.throw(_("Cannot sort gift cards by {0}.").format(sort_by))

	card = frappe.qb.DocType(GIFT_CARD_DOCTYPE)
	narrowing = build_narrowing_condition(
		card, search=search, customer=customer, source=source, currency=currency
	)
	condition = combine_conditions(narrowing, build_tab_condition(card, tab))

	query = frappe.qb.from_(card).select(*(card[field] for field in SAFE_CARD_FIELDS))
	count_query = frappe.qb.from_(card).select(Count(card.name))
	if condition is not None:
		query = query.where(condition)
		count_query = count_query.where(condition)

	order = frappe.qb.asc if sort_order == "asc" else frappe.qb.desc
	if sort_by == "expires_on":
		# MariaDB treats NULL as the lowest value and PostgreSQL as the highest.
		query = query.orderby(card.expires_on.notnull(), order=order)
	query = query.orderby(card[CARD_SORT_FIELDS[sort_by]], order=order)
	if sort_by != "created":
		query = query.orderby(card.creation, order=order)

	limit = min(cint(page_length) or PAGE_LENGTH, MAX_PAGE_LENGTH)
	rows = query.limit(limit).offset(max(cint(start), 0)).run(as_dict=True)
	customer_names = get_customer_names([row.customer for row in rows if row.customer])
	payload = {
		"gift_cards": [
			serialize_gift_card(row, customer_name=customer_names.get(row.customer)) for row in rows
		],
		"total": cint(count_query.run()[0][0]),
		"tab_counts": count_card_tabs(card, narrowing),
		"summary": get_liability_summary(),
	}
	if customer:
		payload["customer_active_balances"] = get_customer_active_balances(customer)
	return payload


def get_customer_active_balances(customer: str) -> list[dict]:
	card = frappe.qb.DocType(GIFT_CARD_DOCTYPE)
	rows = (
		frappe.qb.from_(card)
		.select(card.currency, Sum(card.balance).as_("amount"))
		.where((card.customer == customer) & card.status.isin(["Active", "Scheduled"]) & (card.balance > 0))
		.groupby(card.currency)
		.orderby(card.currency, order=frappe.qb.asc)
		.run(as_dict=True)
	)
	return list_currency_amounts((row.currency, row.amount) for row in rows)


def list_currency_amounts(rows) -> list[dict]:
	"""Positive `(currency, amount)` pairs, each rounded in its own currency."""
	amounts = [
		{"currency": cstr(currency), "amount": flt(amount, get_currency_precision(currency))}
		for currency, amount in rows
	]
	return [row for row in amounts if row["amount"] > 0]


def get_gift_card_detail(name: str) -> dict:
	from commera.gift_cards import ledger
	from commera.gift_cards.emails import (
		can_edit_gift_card_recipient,
		get_card_delivery_status,
		get_customer_email_for_card,
	)

	row = frappe.db.get_value(GIFT_CARD_DOCTYPE, name, SAFE_CARD_FIELDS, as_dict=True)
	if not row:
		frappe.throw(_("Gift card {0} not found.").format(name), frappe.DoesNotExistError)
	customer_name = frappe.db.get_value("Customer", row.customer, "customer_name") if row.customer else None
	transactions = frappe.get_all(
		TRANSACTION_DOCTYPE,
		filters={"gift_card": name},
		fields=list(TRANSACTION_FIELDS),
		order_by="processed_at asc, creation asc",
	)
	payload = serialize_gift_card(
		row,
		customer_name=customer_name,
		transactions=[serialize_transaction(transaction) for transaction in transactions],
	)
	delivery_status = get_card_delivery_status(row)
	can_edit_recipient = can_edit_gift_card_recipient(row, delivery_status=delivery_status)
	status = cstr(row.status)
	expired = ledger.is_expired(row)
	precision = get_currency_precision(row.currency)
	balance = flt(row.balance, precision)
	reserved = flt(row.reserved_amount, precision)
	available = max(flt(balance - reserved, precision), 0.0)
	has_customer_email = bool(get_customer_email_for_card(row))
	payload["delivery_status"] = delivery_status
	payload["can_edit_recipient"] = can_edit_recipient
	payload["capabilities"] = {
		"can_edit_card": status != ledger.STATUS_DISABLED,
		"can_edit_recipient": can_edit_recipient,
		"can_resend_recipient": status not in (ledger.STATUS_DISABLED, ledger.STATUS_SCHEDULED)
		and bool(cstr(row.recipient_email).strip()),
		"can_resend_customer": status != ledger.STATUS_DISABLED and has_customer_email,
		"can_credit": status != ledger.STATUS_DISABLED and not expired,
		"can_debit": status == ledger.STATUS_ACTIVE and not expired and available > 0,
		"can_freeze": status == ledger.STATUS_ACTIVE,
		"can_unfreeze": status == ledger.STATUS_FROZEN,
		"can_disable": status != ledger.STATUS_DISABLED and reserved == 0,
		"can_recognize_breakage": status in (ledger.STATUS_EXPIRED, ledger.STATUS_DISABLED)
		and balance > 0
		and reserved == 0
		and not cstr(row.breakage_journal_entry).strip(),
	}
	return payload


def serialize_gift_card(
	row,
	*,
	customer_name: str | None = None,
	transactions: list[dict] | None = None,
) -> dict:
	precision = get_currency_precision(row.get("currency"))
	balance = flt(row.get("balance"), precision)
	reserved_amount = flt(row.get("reserved_amount"), precision)
	payload = {field: row.get(field) for field in SAFE_CARD_FIELDS}
	payload["initial_value"] = flt(row.get("initial_value"), precision)
	payload["balance"] = balance
	payload["reserved_amount"] = reserved_amount
	payload["available_balance"] = max(flt(balance - reserved_amount, precision), 0.0)
	payload["send_to_recipient"] = cint(row.get("send_to_recipient"))
	payload["masked_code"] = mask_gift_card_code(row.get("last_characters"))
	payload["customer_name"] = customer_name or ""
	if transactions is not None:
		payload["transactions"] = transactions
	return payload


def serialize_transaction(row) -> dict:
	payload = {field: row.get(field) for field in TRANSACTION_FIELDS}
	precision = get_currency_precision(row.get("currency"))
	payload["amount"] = flt(row.get("amount"), precision)
	payload["balance_after"] = flt(row.get("balance_after"), precision)
	return payload


def get_liability_summary() -> dict:
	from commera.gift_cards.gl import summarize_reporting_amounts

	card = frappe.qb.DocType(GIFT_CARD_DOCTYPE)
	transaction = frappe.qb.DocType(TRANSACTION_DOCTYPE)
	since = add_days(now_datetime(), -30)
	company = get_store_company()
	store_currency = get_store_currency(company) if company else ""

	card_stats = (
		frappe.qb.from_(card)
		.select(
			card.currency,
			Sum(Case().when(card.balance > 0, card.balance).else_(0)).as_("outstanding_liability"),
			Sum(Case().when(card.status == "Active", 1).else_(0)).as_("active_count"),
		)
		.groupby(card.currency)
		.orderby(card.currency, order=frappe.qb.asc)
		.run(as_dict=True)
	)
	sold_rows = (
		frappe.qb.from_(transaction)
		.inner_join(card)
		.on(card.name == transaction.gift_card)
		.select(transaction.currency, Sum(transaction.amount).as_("total"))
		.where(
			(transaction.transaction_type == "Issue")
			& (card.source == "Purchased")
			& (transaction.processed_at >= since)
		)
		.groupby(transaction.currency)
		.run(as_dict=True)
	)
	redeemed_rows = (
		frappe.qb.from_(transaction)
		.select(transaction.currency, Sum(Abs(transaction.amount)).as_("total"))
		.where((transaction.transaction_type == "Redeem") & (transaction.processed_at >= since))
		.groupby(transaction.currency)
		.run(as_dict=True)
	)

	liability_rows = [(row.currency, row.outstanding_liability) for row in card_stats]
	outstanding = summarize_reporting_amounts(liability_rows, store_currency)
	sold = summarize_reporting_amounts([(row.currency, row.total) for row in sold_rows], store_currency)
	redeemed = summarize_reporting_amounts(
		[(row.currency, row.total) for row in redeemed_rows], store_currency
	)
	return {
		"outstanding_liability": outstanding["amount"],
		"outstanding_by_currency": list_currency_amounts(liability_rows),
		"active_count": sum(cint(row.active_count) for row in card_stats),
		"sold_30d": sold["amount"],
		"redeemed_30d": redeemed["amount"],
		"currency": store_currency,
		**merge_unconverted(outstanding_liability=outstanding, sold_30d=sold, redeemed_30d=redeemed),
	}


def merge_unconverted(**summaries: dict) -> dict:
	"""Currencies left out of any figure, their outstanding totals, and the totals behind each figure."""
	currencies = {
		currency for summary in summaries.values() for currency in summary["unconverted_currencies"]
	}
	return {
		"unconverted_currencies": sorted(currencies),
		"unconverted_totals": summaries["outstanding_liability"]["unconverted_totals"],
		"unconverted_by_metric": {
			metric: summary["unconverted_totals"]
			for metric, summary in summaries.items()
			if summary["unconverted_totals"]
		},
	}


def build_narrowing_condition(
	card,
	*,
	search: str | None = None,
	customer: str | None = None,
	source: str | None = None,
	currency: str | None = None,
):
	condition = None
	if customer:
		condition = combine_conditions(condition, card.customer == customer)
	if source:
		condition = combine_conditions(condition, card.source == source)
	if currency:
		condition = combine_conditions(condition, card.currency == currency)
	if text := cstr(search).strip():
		pattern = f"%{text}%"
		matching_customers = frappe.get_all(
			"Customer",
			or_filters={
				"name": ("like", pattern),
				"customer_name": ("like", pattern),
				"email_id": ("like", pattern),
			},
			pluck="name",
			limit=100,
		)
		search_condition = (
			card.name.like(pattern)
			| card.last_characters.like(pattern)
			| card.purchaser_email.like(pattern)
			| card.recipient_email.like(pattern)
			| card.recipient_name.like(pattern)
			| card.sales_order.like(pattern)
		)
		if matching_customers:
			search_condition = search_condition | card.customer.isin(matching_customers)
		condition = combine_conditions(condition, search_condition)
	return condition


def build_tab_condition(card, tab: str):
	status = TAB_TO_STATUS.get(cstr(tab).strip().lower())
	return card.status == status if status else None


def count_card_tabs(card, narrowing) -> dict:
	columns = [Count(card.name).as_("all")]
	for tab, status in TAB_TO_STATUS.items():
		columns.append(Sum(Case().when(card.status == status, 1).else_(0)).as_(tab))
	query = frappe.qb.from_(card).select(*columns)
	if narrowing is not None:
		query = query.where(narrowing)
	row = query.run(as_dict=True)[0]
	return {key: cint(row.get(key)) for key in ("all", *TAB_TO_STATUS)}


def combine_conditions(first, second):
	if first is None:
		return second
	if second is None:
		return first
	return first & second


def get_customer_names(customers: list[str]) -> dict[str, str]:
	if not customers:
		return {}
	rows = frappe.get_all(
		"Customer",
		filters={"name": ("in", list(set(customers)))},
		fields=["name", "customer_name"],
	)
	return {row.name: row.customer_name for row in rows}
