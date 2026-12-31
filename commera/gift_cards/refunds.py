# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

"""Gift card domain operations for order refunds: receipt lookup, purchased-card guards, credit, and issue."""

from __future__ import annotations

from collections.abc import Callable

import frappe
from frappe import _
from frappe.query_builder.functions import Abs, Sum
from frappe.utils.data import cint, cstr, flt, fmt_money

from commera.emails.notifications import get_order_recipient
from commera.gift_cards import ledger
from commera.gift_cards.accounting import GIFT_CARD_PAYMENT_MODE
from commera.gift_cards.codes import mask_gift_card_code
from commera.gift_cards.gl import (
	cancel_discounted_gift_card_invoice_gl,
	reverse_returned_gift_card_discount,
)
from commera.gift_cards.queries import GIFT_CARD_DOCTYPE, TRANSACTION_DOCTYPE
from commera.gift_cards.settings import is_gift_cards_enabled
from commera.platform.db import latest_committed_reads
from commera.platform.session import system_user_session

try:
	from erpnext.accounts.doctype.sales_invoice.mapper import make_sales_return
except ImportError:
	from erpnext.accounts.doctype.sales_invoice.sales_invoice import make_sales_return

PURCHASE_REFUND_REASON = "Purchase order refunded"


def read_order_gift_card_capture_entries(order_id: str, *, for_update: bool = False) -> set[str]:
	"""Return submitted Receive Payment Entry names recorded on Redeem transactions for `order_id`."""
	transaction = frappe.qb.DocType(TRANSACTION_DOCTYPE)
	query = (
		frappe.qb.from_(transaction)
		.select(transaction.payment_entry)
		.where(
			(transaction.reference_doctype == "Sales Order")
			& (transaction.reference_name == cstr(order_id))
			& (transaction.transaction_type == "Redeem")
			& transaction.payment_entry.notnull()
			& (transaction.payment_entry != "")
		)
	)
	if for_update:
		query = query.for_update()
	return {cstr(name) for name in query.run(pluck=True) if name}


def read_gift_card_receipt_map(payments: list[dict]) -> dict[str, dict]:
	"""Map Gift Card Receive Payment Entry names to masked card metadata in two batch queries."""
	gift_card_entries = [
		row["entry"]
		for row in payments
		if row.get("entry") and row["entry"].get("mode_of_payment") == GIFT_CARD_PAYMENT_MODE
	]
	if not gift_card_entries:
		return {}

	payment_entry_names = [cstr(entry.get("entry_name") or entry.get("name")) for entry in gift_card_entries]
	reference_numbers = [
		cstr(entry.get("reference_no")) for entry in gift_card_entries if entry.get("reference_no")
	]

	transaction = frappe.qb.DocType(TRANSACTION_DOCTYPE)
	condition = transaction.payment_entry.isin(payment_entry_names)
	if reference_numbers:
		condition = condition | transaction.name.isin(reference_numbers)
	transaction_rows = (
		frappe.qb.from_(transaction)
		.select(transaction.name, transaction.gift_card, transaction.payment_entry)
		.where((transaction.transaction_type == "Redeem") & condition)
		.run(as_dict=True)
	)
	if not transaction_rows:
		return {}

	transactions_by_payment_entry = {
		cstr(row.payment_entry): row for row in transaction_rows if row.payment_entry
	}
	transactions_by_name = {cstr(row.name): row for row in transaction_rows}
	card_names = list({cstr(row.gift_card) for row in transaction_rows if row.gift_card})
	card_rows = frappe.get_all(
		GIFT_CARD_DOCTYPE,
		filters={"name": ("in", card_names)},
		fields=["name", "last_characters", "status", "currency", "expires_on"],
	)
	cards_by_name = {cstr(row.name): row for row in card_rows}

	result: dict[str, dict] = {}
	for entry in gift_card_entries:
		payment_entry_name = cstr(entry.get("entry_name") or entry.get("name"))
		matched_transaction = transactions_by_payment_entry.get(
			payment_entry_name
		) or transactions_by_name.get(cstr(entry.get("reference_no")))
		if not matched_transaction:
			continue
		card = cards_by_name.get(cstr(matched_transaction.gift_card))
		if not card:
			continue
		result[payment_entry_name] = {
			"gift_card": cstr(card.name),
			"masked_code": mask_gift_card_code(card.last_characters),
			"last_characters": cstr(card.last_characters),
			"status": cstr(card.status),
			"is_expired": ledger.is_expired(card),
			"currency": cstr(card.currency),
		}
	return result


def get_order_purchased_gift_card_context(
	order_id: str,
	total_refundable: float,
	*,
	currency: str | None = None,
) -> dict:
	"""Return active purchased gift cards and non-gift-card refundable cap for `order_id`."""
	precision = ledger.get_currency_precision(currency)
	item_rows = frappe.get_all(
		"Sales Order Item",
		filters={"parent": cstr(order_id)},
		fields=["name", "item_code", "item_name", "qty", "net_amount", "amount", "commera_is_gift_card"],
		order_by="idx asc",
	)
	has_gift_card_lines = any(cint(row.commera_is_gift_card) for row in item_rows)
	has_non_gift_card_lines = any(not cint(row.commera_is_gift_card) for row in item_rows)
	is_mixed_order = bool(has_gift_card_lines and has_non_gift_card_lines)

	active_cards = frappe.get_all(
		GIFT_CARD_DOCTYPE,
		filters={
			"sales_order": cstr(order_id),
			"source": "Purchased",
			"status": ("!=", ledger.STATUS_DISABLED),
		},
		fields=[
			"name",
			"last_characters",
			"status",
			"currency",
			"initial_value",
			"balance",
			"reserved_amount",
			"sales_order_item",
		],
		order_by="name asc",
	)
	if not active_cards:
		return {
			"is_mixed_order": is_mixed_order,
			"non_gift_card_refundable": flt(total_refundable, precision),
			"active_gift_card_paid_total": 0.0,
			"purchased_gift_cards": [],
			"line_paid_by_detail": {},
			"cards": [],
		}

	used_cards = _get_used_gift_card_names([cstr(row.name) for row in active_cards])
	line_taxes = _get_line_taxes(order_id)
	if not has_non_gift_card_lines:
		# A rounded-up total would otherwise leave small change to refund on a used card.
		rounding = flt(frappe.db.get_value("Sales Order", order_id, "rounding_adjustment"))
		last_line = cstr(item_rows[-1].name)
		line_taxes[last_line] = line_taxes.get(last_line, 0.0) + max(rounding, 0.0)
	cards_by_detail: dict[str, list] = {}
	for card in active_cards:
		cards_by_detail.setdefault(cstr(card.sales_order_item), []).append(card)

	line_paid_by_detail: dict[str, float] = {}
	purchased_summary: list[dict] = []
	for item_row in item_rows:
		detail = cstr(item_row.name)
		row_cards = cards_by_detail.get(detail)
		if not row_cards:
			continue
		row_paid = flt(item_row.net_amount) if flt(item_row.net_amount) > 0 else flt(item_row.amount)
		# Tax charged on a gift card is refunded only with the card, never on its own.
		row_paid += line_taxes.get(detail, 0.0)
		row_qty = flt(item_row.qty) or len(row_cards) or 1
		active_line_paid = flt(row_paid * (len(row_cards) / row_qty), precision)
		line_paid_by_detail[detail] = active_line_paid

		spent_total = flt(
			sum(max(flt(card.initial_value) - flt(card.balance), 0.0) for card in row_cards), precision
		)
		reserved_total = flt(sum(flt(card.reserved_amount) for card in row_cards), precision)
		is_used = (
			spent_total > 0 or reserved_total > 0 or any(cstr(card.name) in used_cards for card in row_cards)
		)
		purchased_summary.append(
			{
				"sales_order_item": detail,
				"item_code": item_row.item_code,
				"title": item_row.item_name or item_row.item_code,
				"amount": active_line_paid,
				"card_count": len(row_cards),
				"cards": [
					{
						"gift_card": cstr(card.name),
						"masked_code": mask_gift_card_code(card.last_characters),
						"status": cstr(card.status),
					}
					for card in row_cards
				],
				"is_used": is_used,
				"spent": spent_total,
				"reserved": reserved_total,
			}
		)

	if orphan_cards := cards_by_detail.get(""):
		orphan_total = flt(sum(flt(card.initial_value) for card in orphan_cards), precision)
		line_paid_by_detail[""] = orphan_total

	active_gift_card_paid_total = flt(sum(line_paid_by_detail.values()), precision)
	non_gift_card_refundable = max(
		flt(flt(total_refundable, precision) - active_gift_card_paid_total, precision), 0.0
	)
	return {
		"is_mixed_order": is_mixed_order,
		"non_gift_card_refundable": non_gift_card_refundable,
		"active_gift_card_paid_total": active_gift_card_paid_total,
		"purchased_gift_cards": purchased_summary,
		"line_paid_by_detail": line_paid_by_detail,
		"cards": active_cards,
	}


def _get_line_taxes(order_id: str) -> dict[str, float]:
	"""Tax on each order line in the order's currency, without shipping and other fixed charges."""
	detail = frappe.qb.DocType("Item Wise Tax Detail")
	tax = frappe.qb.DocType("Sales Taxes and Charges")
	order = frappe.qb.DocType("Sales Order")
	rows = (
		frappe.qb.from_(detail)
		.inner_join(tax)
		.on(detail.tax_row == tax.name)
		.inner_join(order)
		.on(detail.parent == order.name)
		.select(detail.item_row, Sum(detail.amount), order.conversion_rate)
		.where(
			(detail.parenttype == "Sales Order")
			& (detail.parent == cstr(order_id))
			& tax.charge_type.isin(["On Net Total", "On Item Quantity"])
		)
		.groupby(detail.item_row, order.conversion_rate)
		.run()
	)
	return {cstr(item_row): flt(amount) / (flt(rate) or 1.0) for item_row, amount, rate in rows}


def get_used_gift_cards_refusal(context: dict) -> str | None:
	"""Why nothing on the order can be refunded: all that is left was paid for gift cards already used."""
	purchased = context["purchased_gift_cards"]
	if (
		not purchased
		or context["non_gift_card_refundable"] > 0
		or any(not line["is_used"] for line in purchased)
	):
		return None
	used_cards = _get_used_gift_card_names([cstr(card.name) for card in context["cards"]])
	messages = (
		_get_used_card_message(card, has_debit=cstr(card.name) in used_cards) for card in context["cards"]
	)
	return next((message for message in messages if message), None)


def _format_refund_cap_error(formatted_cap: str, *, untargeted_items: int, untargeted_cards: int) -> str:
	if untargeted_items == 1 and untargeted_cards == 1:
		return _(
			"Refund amount exceeds the {0} refundable without disabling an additional purchased gift card. Include the purchased gift card item to refund more."
		).format(formatted_cap)
	if untargeted_items == 1:
		return _(
			"Refund amount exceeds the {0} refundable without disabling additional purchased gift cards. Include the purchased gift card item to refund more."
		).format(formatted_cap)
	return _(
		"Refund amount exceeds the {0} refundable without disabling additional purchased gift cards. Include the purchased gift card items to refund more."
	).format(formatted_cap)


def resolve_and_lock_purchased_gift_cards_for_refund(
	order_id: str,
	target_amount: float,
	total_refundable: float,
	*,
	currency: str | None = None,
	sales_order_items: list[str] | str | None = None,
) -> list[frappe._dict]:
	"""Decide which purchased gift cards a refund targets, then lock and verify them untouched."""
	parsed_items = _parse_sales_order_items(sales_order_items)
	context = get_order_purchased_gift_card_context(order_id, total_refundable, currency=currency)
	if not context["cards"]:
		return []

	precision = ledger.get_currency_precision(currency)
	requested = flt(target_amount, precision)
	refundable = flt(total_refundable, precision)
	non_gift_card_cap = flt(context["non_gift_card_refundable"], precision)

	line_paid_by_detail = context["line_paid_by_detail"]
	target_details = None
	targeted_paid_total = flt(context["active_gift_card_paid_total"], precision)

	if parsed_items is not None:
		target_details = [detail for detail in dict.fromkeys(parsed_items) if detail in line_paid_by_detail]
		targeted_paid_total = flt(sum(line_paid_by_detail[detail] for detail in target_details), precision)
		allowed_cap = flt(non_gift_card_cap + targeted_paid_total, precision)
		if requested > allowed_cap:
			untargeted_items = len(line_paid_by_detail) - len(target_details)
			target_detail_set = set(target_details)
			untargeted_cards = sum(
				1 for card in context["cards"] if cstr(card.sales_order_item) not in target_detail_set
			)
			frappe.throw(
				_format_refund_cap_error(
					fmt_money(allowed_cap, precision=precision, currency=currency),
					untargeted_items=untargeted_items,
					untargeted_cards=untargeted_cards,
				)
			)
		if not target_details:
			return []
	elif context["is_mixed_order"] and requested < refundable and requested <= non_gift_card_cap:
		return []

	cards = validate_and_lock_purchased_gift_cards(order_id, sales_order_items=target_details)
	# Earlier refunds may leave less than the cards cost, so refunding all that is left stays allowed.
	minimum_refund = min(targeted_paid_total, refundable)
	if cards and requested < minimum_refund:
		frappe.throw(
			_("Refund at least {0} to cover the purchased gift cards that this refund disables.").format(
				fmt_money(minimum_refund, precision=precision, currency=currency)
			)
		)
	return cards


def validate_and_lock_purchased_gift_cards(
	order_id: str,
	sales_order_items: list[str] | None = None,
) -> list[frappe._dict]:
	"""Lock purchased gift cards on `order_id` and block automatic refund if any were used or held."""
	card = frappe.qb.DocType(GIFT_CARD_DOCTYPE)
	query = (
		frappe.qb.from_(card)
		.select(
			card.name,
			card.last_characters,
			card.status,
			card.currency,
			card.initial_value,
			card.balance,
			card.reserved_amount,
			card.sales_order_item,
		)
		.where(
			(card.sales_order == cstr(order_id))
			& (card.source == "Purchased")
			& (card.status != ledger.STATUS_DISABLED)
		)
		.orderby(card.name)
	)
	if sales_order_items:
		query = query.where(card.sales_order_item.isin([cstr(row) for row in sales_order_items]))

	with latest_committed_reads():
		cards = query.for_update().run(as_dict=True)
	if not cards:
		return []

	_assert_purchased_cards_untouched(cards)
	return cards


def revoke_purchased_gift_cards_for_refund(
	order_id: str,
	cards: list[frappe._dict],
	*,
	reverse_invoice_gl: bool = False,
) -> tuple[list[str], str | None]:
	"""Revoke untouched purchased gift cards through ledger.revoke and optionally reverse invoice GL."""
	card_names = [cstr(row.name) for row in (cards or []) if row.get("name")]
	if not card_names:
		return [], None

	# Verify detailed shopper-facing untouched error messages before delegating revocation to ledger.
	locked_preview = list(ledger.lock_cards(card_names, require_all=False).values())
	active_preview = [card for card in locked_preview if card.status != ledger.STATUS_DISABLED]
	if not active_preview:
		return [], None
	_assert_purchased_cards_untouched(active_preview)

	revoked_cards = ledger.revoke(card_names, sales_order=order_id, reason=PURCHASE_REFUND_REASON)
	disabled = [cstr(card.name) for card in revoked_cards]
	credit_note_name = None
	if reverse_invoice_gl and disabled:
		credit_note_name = _reverse_purchased_gift_card_invoices(order_id, revoked_cards)
	return disabled, credit_note_name


def credit_gift_card_for_refund(
	order_id: str,
	gift_card_name: str,
	refund_amount: float,
	*,
	submit_payment_entry: Callable[[], str],
) -> dict:
	"""Lock the gift card, submit the caller-owned Pay PE, and credit the card balance atomically."""
	with system_user_session():
		locked_card = ledger.lock_card(gift_card_name)
		if locked_card.status == ledger.STATUS_DISABLED:
			frappe.throw(_("Cannot credit a disabled gift card."))
		if ledger.is_expired(locked_card):
			frappe.throw(get_expired_card_refund_message(locked_card.last_characters))
		amount = flt(refund_amount, ledger.get_currency_precision(locked_card.currency))
		payment_entry_name = submit_payment_entry()
		credited = ledger.credit(
			gift_card_name,
			amount,
			transaction_type="Refund",
			reference_doctype="Sales Order",
			reference_name=order_id,
			payment_entry=payment_entry_name,
			post_gl=0,
			idempotency_key=f"refund:{order_id}:{payment_entry_name}:{gift_card_name}",
			note=_("Refund for order {0}").format(order_id),
		)

	return {
		"gift_card": gift_card_name,
		"masked_code": credited["gift_card"]["masked_code"],
		"amount": amount,
		"payment_entry": payment_entry_name,
		"transaction": credited["transaction"]["name"],
	}


def get_expired_card_refund_message(last_characters: str | None) -> str:
	return _("Gift card {0} has expired. Refund its amount as a new gift card instead.").format(
		mask_gift_card_code(last_characters)
	)


def issue_refund_gift_card(order, amount: float, *, payment_entry: str | None = None) -> dict:
	"""Issue an active Refund gift card and send the shopper email through ledger.issue."""
	if not is_gift_cards_enabled():
		frappe.throw(_("Enable gift cards in settings before refunding as a gift card."))
	recipient_email = get_order_recipient(order)
	with system_user_session():
		issued = ledger.issue(
			initial_value=amount,
			currency=order.currency,
			company=order.company,
			source="Refund",
			customer=order.customer,
			purchaser_email=recipient_email,
			sales_order=order.name,
			payment_entry=payment_entry,
			note=_("Refund issued for order {0}").format(order.name),
			post_gl=0,
			send_email=bool(recipient_email),
			email_language=order.language,
		)
	return issued["gift_card"]


def _parse_sales_order_items(sales_order_items: list[str] | str | None) -> list[str] | None:
	if sales_order_items is None:
		return None
	if isinstance(sales_order_items, str):
		text = sales_order_items.strip()
		if not text:
			return None
		parsed = frappe.parse_json(text)
	else:
		parsed = sales_order_items
	if not isinstance(parsed, list | tuple | set):
		frappe.throw(_("Sales order items filter must be a list of item row IDs."))
	return [cstr(item).strip() for item in parsed if cstr(item).strip()]


def _get_used_gift_card_names(card_names: list[str]) -> set[str]:
	if not card_names:
		return set()
	transaction = frappe.qb.DocType(TRANSACTION_DOCTYPE)
	return set(
		frappe.qb.from_(transaction)
		.select(transaction.gift_card)
		.where(
			transaction.gift_card.isin(card_names) & transaction.transaction_type.isin(["Redeem", "Debit"])
		)
		.run(pluck=True)
	)


def _assert_purchased_cards_untouched(cards: list) -> None:
	if not cards:
		return
	used_cards = _get_used_gift_card_names([cstr(row.name) for row in cards])
	for row in cards:
		if message := _get_used_card_message(row, has_debit=cstr(row.name) in used_cards):
			frappe.throw(message)


def _get_used_card_message(card, *, has_debit: bool = False) -> str | None:
	precision = ledger.get_currency_precision(card.currency)
	spent = max(flt(flt(card.initial_value) - flt(card.balance), precision), 0.0)
	reserved = flt(card.reserved_amount, precision)
	masked = mask_gift_card_code(card.last_characters)
	spent_label = fmt_money(spent, precision=precision, currency=card.currency)
	reserved_label = fmt_money(reserved, precision=precision, currency=card.currency)
	if spent > 0 and reserved > 0:
		return _(
			"Cannot refund this order automatically because gift card {0} has {1} spent and {2} reserved."
		).format(masked, spent_label, reserved_label)
	if spent > 0:
		return _(
			"Cannot refund this order automatically because gift card {0} has {1} already spent."
		).format(masked, spent_label)
	if reserved > 0:
		return _(
			"Cannot refund this order automatically because gift card {0} has {1} reserved in an active checkout."
		).format(masked, reserved_label)
	if has_debit:
		return _(
			"Cannot refund this order automatically because gift card {0} has already been used."
		).format(masked)
	return None


def _reverse_purchased_gift_card_invoices(order_id: str, cards: list) -> str | None:
	sales_order_details = {cstr(row.sales_order_item) for row in cards if row.get("sales_order_item")}
	disabled_counts_by_detail: dict[str, int] = {}
	for row in cards:
		if detail := cstr(row.get("sales_order_item")):
			disabled_counts_by_detail[detail] = disabled_counts_by_detail.get(detail, 0) + 1

	invoice_names = sorted(
		set(
			frappe.get_all(
				"Sales Invoice Item",
				filters={"sales_order": order_id, "docstatus": 1},
				pluck="parent",
			)
		)
	)
	if not invoice_names:
		return None

	candidate_invoices = frappe.get_all(
		"Sales Invoice",
		filters={"name": ("in", invoice_names), "docstatus": 1, "is_return": 0},
		pluck="name",
		order_by="creation asc",
	)
	credit_note_name = None
	with system_user_session():
		for invoice_name in candidate_invoices:
			if created := _reverse_single_purchased_gift_card_invoice(
				invoice_name, sales_order_details, disabled_counts_by_detail
			):
				credit_note_name = created
	return credit_note_name


def _get_returned_invoice_item_quantities(
	invoice_name: str,
) -> tuple[dict[str, float], dict[str, float], dict[str, float]]:
	return_invoice = frappe.qb.DocType("Sales Invoice")
	return_item = frappe.qb.DocType("Sales Invoice Item")
	rows = (
		frappe.qb.from_(return_item)
		.inner_join(return_invoice)
		.on(return_invoice.name == return_item.parent)
		.select(
			return_item.sales_invoice_item,
			return_item.so_detail,
			return_item.item_code,
			Sum(Abs(return_item.qty)).as_("returned_qty"),
		)
		.where(
			(return_invoice.return_against == invoice_name)
			& (return_invoice.docstatus == 1)
			& (return_invoice.is_return == 1)
		)
		.groupby(return_item.sales_invoice_item, return_item.so_detail, return_item.item_code)
		.run(as_dict=True)
	)
	by_invoice_item: dict[str, float] = {}
	by_sales_order_detail: dict[str, float] = {}
	by_item_code: dict[str, float] = {}
	for row in rows:
		returned = flt(row.returned_qty)
		if row.sales_invoice_item:
			key = cstr(row.sales_invoice_item)
			by_invoice_item[key] = flt(by_invoice_item.get(key, 0.0) + returned)
		elif row.so_detail:
			key = cstr(row.so_detail)
			by_sales_order_detail[key] = flt(by_sales_order_detail.get(key, 0.0) + returned)
		elif row.item_code:
			key = cstr(row.item_code)
			by_item_code[key] = flt(by_item_code.get(key, 0.0) + returned)
	return by_invoice_item, by_sales_order_detail, by_item_code


def _reverse_single_purchased_gift_card_invoice(
	invoice_name: str,
	sales_order_details: set[str],
	disabled_counts_by_detail: dict[str, int] | None = None,
) -> str | None:
	invoice = frappe.get_doc("Sales Invoice", invoice_name)
	all_gift_card_rows = [row for row in invoice.items if cint(row.get("commera_is_gift_card"))]
	matching_rows = [
		row
		for row in all_gift_card_rows
		if not sales_order_details or cstr(row.so_detail) in sales_order_details
	]
	if not matching_rows:
		return None

	by_invoice_item, by_sales_order_detail, by_item_code = _get_returned_invoice_item_quantities(invoice.name)
	qty_to_return_by_item: dict[str, float] = {}
	remaining_gift_card_qty_after = 0.0

	for row in all_gift_card_rows:
		already_returned = flt(by_invoice_item.get(cstr(row.name), 0.0))
		if not already_returned and row.so_detail:
			already_returned = flt(by_sales_order_detail.get(cstr(row.so_detail), 0.0))
		if not already_returned:
			already_returned = flt(by_item_code.get(cstr(row.item_code), 0.0))
		unreturned = max(flt(flt(row.qty) - already_returned), 0.0)

		if row in matching_rows and unreturned > 0:
			cap = (
				flt(disabled_counts_by_detail.get(cstr(row.so_detail), unreturned))
				if disabled_counts_by_detail and row.so_detail
				else unreturned
			)
			returning_now = min(unreturned, cap)
			if returning_now > 0:
				qty_to_return_by_item[cstr(row.name)] = returning_now
				unreturned = max(flt(unreturned - returning_now), 0.0)
		remaining_gift_card_qty_after += unreturned

	if not qty_to_return_by_item:
		if remaining_gift_card_qty_after <= 0:
			cancel_discounted_gift_card_invoice_gl(invoice)
		return None

	credit_note = make_sales_return(invoice.name)
	credit_note.update_stock = 0
	is_partial_gift_card_return = len(qty_to_return_by_item) < len(invoice.items) or any(
		not cint(row.get("commera_is_gift_card")) for row in invoice.items
	)
	credit_note.items = [
		row for row in credit_note.items if cstr(row.sales_invoice_item) in qty_to_return_by_item
	]
	if not credit_note.items:
		return None

	for index, row in enumerate(credit_note.items, start=1):
		row.idx = index
		target_qty = qty_to_return_by_item[cstr(row.sales_invoice_item)]
		row.qty = -abs(flt(target_qty))
	if is_partial_gift_card_return:
		# Gift cards carry no shipping, COD fees, or order-level discounts; strip those on mixed returns.
		credit_note.taxes = [row for row in credit_note.taxes if row.charge_type != "Actual"]
		credit_note.discount_amount = 0
		credit_note.additional_discount_percentage = 0
	credit_note.calculate_taxes_and_totals()
	credit_note.flags.ignore_permissions = True
	credit_note.insert()
	credit_note.submit()
	if remaining_gift_card_qty_after <= 0:
		cancel_discounted_gift_card_invoice_gl(invoice)
	else:
		reverse_returned_gift_card_discount(invoice, credit_note)
	return credit_note.name
