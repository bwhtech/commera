# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

"""Split-tender gift card refunds, refund-as-new-gift-card issuance, and purchased-card refund guards."""

from __future__ import annotations

import frappe
from frappe import _
from frappe.query_builder.functions import Abs, Sum
from frappe.utils.data import cint, cstr, flt, fmt_money, now_datetime

from commera.cart_charges import get_charge_amount
from commera.core import latest_committed_reads, system_user_session
from commera.gift_cards.accounting import GIFT_CARD_PAYMENT_MODE, ensure_gift_card_accounting
from commera.gift_cards.adjustments import credit_gift_card
from commera.gift_cards.codes import mask_gift_card_code
from commera.gift_cards.emails import EMAIL_ISSUED, send_gift_card_email
from commera.gift_cards.events import fire_gift_card_event
from commera.gift_cards.gl import cancel_discounted_gift_card_invoice_gl
from commera.gift_cards.ledger import STATUS_DISABLED, append_transaction, lock_gift_card
from commera.gift_cards.queries import GIFT_CARD_DOCTYPE, TRANSACTION_DOCTYPE
from commera.gift_cards.service import issue_gift_card
from commera.gift_cards.settings import is_gift_cards_enabled
from commera.notifications import get_order_recipient
from commera.orders.payments import REFUND_ORDER_REMARK_PREFIX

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
		fields=["name", "last_characters", "status", "currency"],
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
			"currency": cstr(card.currency),
		}
	return result


def parse_sales_order_items(sales_order_items: list[str] | str | None) -> list[str] | None:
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


def get_used_gift_card_names(card_names: list[str]) -> set[str]:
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


def get_order_purchased_gift_card_context(
	order_id: str,
	total_refundable: float,
	*,
	currency: str | None = None,
) -> dict:
	"""Return active purchased gift cards and non-gift-card refundable cap for `order_id`."""
	precision = frappe.get_precision("Sales Order", "grand_total", currency) or 2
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
			"status": ("!=", STATUS_DISABLED),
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

	used_cards = get_used_gift_card_names([cstr(row.name) for row in active_cards])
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

	# Include any active purchased cards whose sales_order_item was blank (legacy or manual link).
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


def resolve_and_lock_purchased_gift_cards_for_refund(
	order_id: str,
	target_amount: float,
	total_refundable: float,
	*,
	currency: str | None = None,
	sales_order_items: list[str] | str | None = None,
) -> list[frappe._dict]:
	"""Decide which purchased gift cards a refund targets, then lock and verify them untouched."""
	parsed_items = parse_sales_order_items(sales_order_items)
	context = get_order_purchased_gift_card_context(order_id, total_refundable, currency=currency)
	if not context["cards"]:
		return []

	precision = frappe.get_precision("Sales Order", "grand_total", currency) or 2
	requested = flt(target_amount, precision)
	refundable = flt(total_refundable, precision)
	non_gift_card_cap = flt(context["non_gift_card_refundable"], precision)

	if parsed_items is not None:
		selected_details = set(parsed_items)
		selected_gift_card_paid = flt(
			sum(
				amount
				for detail, amount in context["line_paid_by_detail"].items()
				if detail in selected_details
			),
			precision,
		)
		allowed_cap = flt(non_gift_card_cap + selected_gift_card_paid, precision)
		if requested > allowed_cap:
			frappe.throw(
				_(
					"Refund amount exceeds the {0} refundable without disabling additional purchased gift cards. Include the purchased gift card item(s) to refund more."
				).format(fmt_money(allowed_cap, currency=currency))
			)
		target_details = [detail for detail in selected_details if detail in context["line_paid_by_detail"]]
		if not target_details:
			return []
		return validate_and_lock_purchased_gift_cards(order_id, sales_order_items=target_details)

	if not context["is_mixed_order"]:
		return validate_and_lock_purchased_gift_cards(order_id)

	is_full_refund = requested >= refundable
	exceeds_non_gift_card = requested > non_gift_card_cap
	if not is_full_refund and not exceeds_non_gift_card:
		return []
	return validate_and_lock_purchased_gift_cards(order_id)


def assert_purchased_cards_untouched(cards: list) -> None:
	if not cards:
		return
	card_names = [cstr(row.name) for row in cards]
	used_cards = get_used_gift_card_names(card_names)
	for row in cards:
		spent = max(flt(flt(row.initial_value) - flt(row.balance), 2), 0.0)
		reserved = flt(row.reserved_amount, 2)
		has_debit = cstr(row.name) in used_cards
		if spent <= 0 and reserved <= 0 and not has_debit:
			continue
		masked = mask_gift_card_code(row.last_characters)
		if spent > 0 and reserved > 0:
			frappe.throw(
				_(
					"Cannot refund this order automatically because gift card {0} has {1} spent and {2} reserved."
				).format(
					masked,
					fmt_money(spent, currency=row.currency),
					fmt_money(reserved, currency=row.currency),
				)
			)
		if spent > 0:
			frappe.throw(
				_(
					"Cannot refund this order automatically because gift card {0} has {1} already spent."
				).format(masked, fmt_money(spent, currency=row.currency))
			)
		if reserved > 0:
			frappe.throw(
				_(
					"Cannot refund this order automatically because gift card {0} has {1} reserved in an active checkout."
				).format(masked, fmt_money(reserved, currency=row.currency))
			)
		frappe.throw(
			_("Cannot refund this order automatically because gift card {0} has already been used.").format(
				masked
			)
		)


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
			& (card.status != STATUS_DISABLED)
		)
		.orderby(card.name)
	)
	if sales_order_items:
		query = query.where(card.sales_order_item.isin([cstr(row) for row in sales_order_items]))

	with latest_committed_reads():
		cards = query.for_update().run(as_dict=True)
	if not cards:
		return []

	assert_purchased_cards_untouched(cards)
	return cards


def disable_purchased_gift_cards_for_refund(
	order_id: str,
	cards: list[frappe._dict],
	*,
	reverse_invoice_gl: bool = False,
) -> tuple[list[str], str | None]:
	"""Re-lock and re-verify purchased gift cards after commit, then disable and reverse liability GL."""
	if not cards:
		return [], None

	card_names = sorted({cstr(row.name) for row in cards if row.get("name")})
	locked_cards = []
	for card_name in card_names:
		fresh_card = lock_gift_card(card_name)
		if fresh_card.status != STATUS_DISABLED:
			locked_cards.append(fresh_card)

	if not locked_cards:
		return [], None

	assert_purchased_cards_untouched(locked_cards)

	disabled: list[str] = []
	now = now_datetime()
	for card in locked_cards:
		remaining = flt(card.balance, 2)
		frappe.db.set_value(
			GIFT_CARD_DOCTYPE,
			card.name,
			{
				"status": STATUS_DISABLED,
				"disabled_at": now,
				"frozen_at": None,
				"status_reason": PURCHASE_REFUND_REASON,
				"balance": 0.0,
			},
		)
		transaction = append_transaction(
			card.name,
			card.currency,
			transaction_type="Disable",
			amount=-remaining,
			balance_after=0.0,
			reference_doctype="Sales Order",
			reference_name=order_id,
			idempotency_key=f"refund-disable:{order_id}:{card.name}",
			note=PURCHASE_REFUND_REASON,
		)
		fire_gift_card_event(
			"gift_card_disabled",
			card.name,
			remaining_balance=remaining,
			reason=PURCHASE_REFUND_REASON,
			sales_order=order_id,
			transaction=transaction.name,
			note=PURCHASE_REFUND_REASON,
		)
		disabled.append(cstr(card.name))

	credit_note_name = None
	if reverse_invoice_gl and disabled:
		credit_note_name = reverse_purchased_gift_card_invoices(order_id, locked_cards)
	return disabled, credit_note_name


def reverse_purchased_gift_card_invoices(order_id: str, cards: list) -> str | None:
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
			if created := reverse_single_purchased_gift_card_invoice(
				invoice_name, sales_order_details, disabled_counts_by_detail
			):
				credit_note_name = created
	return credit_note_name


def get_returned_invoice_item_quantities(
	invoice_name: str,
) -> tuple[dict[str, float], dict[str, float], dict[str, float]]:
	"""Return already-returned quantities on submitted return invoices against `invoice_name`."""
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


def reverse_single_purchased_gift_card_invoice(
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

	by_invoice_item, by_sales_order_detail, by_item_code = get_returned_invoice_item_quantities(invoice.name)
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
	return credit_note.name


def create_monetary_credit_note(order, amount: float) -> str | None:
	"""Create a submitted return Sales Invoice (Credit Note) matching `amount` without restocking goods."""
	invoice_names = sorted(
		set(
			frappe.get_all(
				"Sales Invoice Item",
				filters={"sales_order": order.name, "docstatus": 1},
				pluck="parent",
			)
		)
	)
	submitted_invoices = [
		row.name
		for row in frappe.get_all(
			"Sales Invoice",
			filters={"name": ("in", invoice_names or [""]), "docstatus": 1, "is_return": 0},
			fields=["name"],
			order_by="creation desc",
		)
	]
	if not submitted_invoices:
		return None

	invoice = frappe.get_doc("Sales Invoice", submitted_invoices[0])
	precision = invoice.precision("grand_total")
	target = flt(amount, precision)
	original_total = abs(flt(get_charge_amount(invoice), precision))
	has_prior_returns = bool(
		frappe.db.exists("Sales Invoice", {"return_against": invoice.name, "docstatus": 1, "is_return": 1})
	)

	with system_user_session():
		if not has_prior_returns and flt(target, precision) >= flt(original_total, precision):
			credit_note = make_sales_return(invoice.name)
			credit_note.update_stock = 0
			credit_note.flags.ignore_permissions = True
			credit_note.insert()
			credit_note.submit()
			return credit_note.name

		if not has_prior_returns and original_total > 0:
			credit_note = build_partial_return_invoice(invoice, target, original_total, precision)
			credit_note.flags.ignore_permissions = True
			credit_note.insert()
			credit_note.submit()
			return credit_note.name

		# Prefer a non-gift-card line so monetary credit notes never debit Gift Card Liability.
		template_item = next(
			(row for row in invoice.items if not cint(row.get("commera_is_gift_card"))),
			invoice.items[0],
		)
		standalone = frappe.get_doc(
			{
				"doctype": "Sales Invoice",
				"is_return": 1,
				"update_stock": 0,
				"customer": invoice.customer,
				"company": invoice.company,
				"currency": invoice.currency,
				"conversion_rate": invoice.conversion_rate,
				"selling_price_list": invoice.selling_price_list,
				"price_list_currency": invoice.price_list_currency,
				"plc_conversion_rate": invoice.plc_conversion_rate,
				"debit_to": invoice.debit_to,
				"disable_rounded_total": 1,
				"ignore_pricing_rule": 1,
				"items": [
					{
						"item_code": template_item.item_code,
						"item_name": template_item.item_name,
						"description": _("Refund credit for order {0}").format(order.name),
						"uom": template_item.uom,
						"qty": -1,
						"rate": target,
						"income_account": template_item.income_account,
						"cost_center": template_item.cost_center,
						"sales_order": order.name,
					}
				],
			}
		)
		standalone.flags.ignore_permissions = True
		standalone.insert()
		standalone.submit()
		return standalone.name


def build_partial_return_invoice(invoice, target: float, original_total: float, precision: int):
	credit_note = make_sales_return(invoice.name)
	credit_note.update_stock = 0
	credit_note.ignore_pricing_rule = 1
	credit_note.disable_rounded_total = 1
	credit_note.discount_amount = 0
	credit_note.additional_discount_percentage = 0
	ratio = flt(target / original_total, 8)
	for row in credit_note.items:
		new_rate = flt(flt(row.rate) * ratio, 6)
		row.price_list_rate = new_rate
		row.rate = new_rate
		row.discount_percentage = 0
		row.discount_amount = 0
	for tax in credit_note.taxes:
		if tax.charge_type == "Actual":
			tax.tax_amount = flt(flt(tax.tax_amount) * ratio, precision)
	credit_note.calculate_taxes_and_totals()
	delta = flt(abs(flt(credit_note.grand_total, precision)) - target, precision)
	if delta:
		credit_note.apply_discount_on = "Grand Total"
		credit_note.discount_amount = -delta
		credit_note.calculate_taxes_and_totals()
	return credit_note


def submit_gift_card_refund_leg(
	order_id: str,
	capture_doc,
	gift_card_name: str,
	refund_amount: float,
	conversion: float,
) -> dict:
	"""Re-lock the gift card after any gateway commit, submit Pay PE, and credit balance atomically."""
	from commera import telemetry
	from commera.plugin_events import fire_order_refunded

	paid_amount = flt(refund_amount * conversion, 2)
	with system_user_session():
		locked_card = lock_gift_card(gift_card_name)
		if locked_card.status == STATUS_DISABLED:
			frappe.throw(_("Cannot credit a disabled gift card."))

		payment_entry = frappe.get_doc(
			{
				"doctype": "Payment Entry",
				"payment_type": "Pay",
				"mode_of_payment": GIFT_CARD_PAYMENT_MODE,
				"party_type": capture_doc.party_type,
				"party": capture_doc.party,
				"company": capture_doc.company,
				"paid_from": capture_doc.paid_to,
				"paid_to": capture_doc.paid_from,
				"paid_amount": paid_amount,
				"received_amount": paid_amount,
				"reference_no": capture_doc.reference_no,
				"reference_date": frappe.utils.nowdate(),
				"custom_remarks": 1,
				"remarks": f"{REFUND_ORDER_REMARK_PREFIX}{order_id}",
			}
		)
		payment_entry.insert(ignore_permissions=True)
		payment_entry.submit()

		credited = credit_gift_card(
			gift_card_name,
			flt(refund_amount, 2),
			transaction_type="Refund",
			reference_doctype="Sales Order",
			reference_name=order_id,
			payment_entry=payment_entry.name,
			post_gl=0,
			idempotency_key=f"refund:{order_id}:{payment_entry.name}:{gift_card_name}",
			note=_("Refund for order {0}").format(order_id),
		)

	order = frappe.db.get_value(
		"Sales Order", order_id, ["name", "currency", "conversion_rate"], as_dict=True
	)
	order.refunded_amount = payment_entry.received_amount
	fire_order_refunded(payment_entry, [order])
	telemetry.capture("refund_issued")
	return {
		"gift_card": gift_card_name,
		"masked_code": credited["gift_card"]["masked_code"],
		"amount": flt(refund_amount, 2),
		"payment_entry": payment_entry.name,
		"transaction": credited["transaction"]["name"],
	}


def execute_refund_as_new_gift_card(
	order,
	refund_status: dict,
	target_amount: float,
	*,
	create_credit_note: bool = True,
	credit_note_amount: float | None = None,
) -> dict:
	"""Issue a new active refund gift card, email the shopper, and book Credit Note + Gift Card Pay PE."""
	from commera import telemetry
	from commera.plugin_events import fire_order_refunded

	if not is_gift_cards_enabled():
		frappe.throw(_("Enable gift cards in settings before refunding as a gift card."))

	precision = frappe.get_precision("Sales Order", "grand_total", order.currency)
	amount = flt(target_amount, precision)
	accounts = ensure_gift_card_accounting(order.company)
	liability_account = accounts["liability_account"]
	recipient_email = get_order_recipient(order)

	payment_entries: list[str] = []
	credit_note_name = None

	with system_user_session():
		note_amount = flt(credit_note_amount if credit_note_amount is not None else amount, precision)
		if create_credit_note and note_amount > 0:
			credit_note_name = create_monetary_credit_note(order, note_amount)

		issued = issue_gift_card(
			initial_value=amount,
			currency=order.currency,
			company=order.company,
			source="Refund",
			customer=order.customer,
			purchaser_email=recipient_email,
			sales_order=order.name,
			note=_("Refund issued for order {0}").format(order.name),
			post_gl=0,
		)
		card_name = issued["gift_card"]["name"]

		# Allocate Pay PE(s) across refundable receipt references so per-group refund caps stay exact.
		tender_payment_entry_names = sorted({cstr(t["payment_entry"]) for t in refund_status["tenders"]})
		captures_by_name = {
			cstr(row.name): row
			for row in frappe.db.get_values(
				"Payment Entry",
				{"name": ("in", tender_payment_entry_names or [""])},
				[
					"name",
					"party_type",
					"party",
					"company",
					"paid_from",
					"paid_to",
					"reference_no",
					"paid_from_account_currency",
					"paid_to_account_currency",
				],
				as_dict=True,
				for_update=True,
			)
		}
		remaining = amount
		for tender in refund_status["tenders"]:
			if remaining <= 0:
				break
			share = min(remaining, flt(tender["refundable"], precision))
			if share <= 0:
				continue
			capture = captures_by_name[cstr(tender["payment_entry"])]
			if capture.paid_from_account_currency != capture.paid_to_account_currency:
				frappe.throw(_("This payment crossed currencies; refund it from the accounts desk instead."))
			payment_entry_amount = flt(share * tender["conversion"], precision)
			payment_entry = frappe.get_doc(
				{
					"doctype": "Payment Entry",
					"payment_type": "Pay",
					"mode_of_payment": GIFT_CARD_PAYMENT_MODE,
					"party_type": capture.party_type,
					"party": capture.party,
					"company": capture.company,
					"paid_from": liability_account,
					"paid_to": capture.paid_from,
					"paid_amount": payment_entry_amount,
					"received_amount": payment_entry_amount,
					"reference_no": capture.reference_no,
					"reference_date": frappe.utils.nowdate(),
					"custom_remarks": 1,
					"remarks": f"{REFUND_ORDER_REMARK_PREFIX}{order.name}",
				}
			)
			payment_entry.insert(ignore_permissions=True)
			payment_entry.submit()
			payment_entries.append(payment_entry.name)
			remaining = flt(remaining - share, precision)

			order_stub = frappe._dict(
				name=order.name,
				currency=order.currency,
				conversion_rate=order.conversion_rate,
				refunded_amount=payment_entry.received_amount,
			)
			fire_order_refunded(payment_entry, [order_stub])

		if payment_entries:
			issue_transaction = frappe.db.get_value(
				TRANSACTION_DOCTYPE,
				{"gift_card": card_name, "transaction_type": "Issue"},
				"name",
			)
			if issue_transaction:
				frappe.db.set_value(
					TRANSACTION_DOCTYPE,
					issue_transaction,
					"payment_entry",
					payment_entries[0],
					update_modified=False,
				)

		if recipient_email:
			from commera.gift_cards.emails import mark_notification_queued

			card_doc = frappe.get_doc(GIFT_CARD_DOCTYPE, card_name)
			if send_gift_card_email(
				EMAIL_ISSUED,
				card_doc,
				recipient_email,
				include_secret_code=True,
				language=order.language,
				message_id=f"gc-refund-issued:{card_name}@{frappe.local.site}",
			):
				mark_notification_queued(card_doc)

	telemetry.capture("refund_issued")
	return {
		"payment_entry": payment_entries[0] if payment_entries else None,
		"payment_entries": payment_entries,
		"gateway_payment_entry": None,
		"gift_card_refunds": [],
		"issued_gift_card": issued["gift_card"],
		"credit_note": credit_note_name,
		"disabled_purchased_cards": [],
		"total_refunded": amount,
	}
