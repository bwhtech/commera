# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

"""ERPNext Journal Entry and Payment Entry helpers for gift cards."""

from __future__ import annotations

import frappe
from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry
from frappe import _
from frappe.query_builder.functions import Sum
from frappe.utils.data import cint, cstr, flt, getdate

from commera.gift_cards.accounting import (
	GIFT_CARD_PAYMENT_MODE,
	resolve_company_accounts,
)
from commera.gift_cards.queries import get_currency_precision
from commera.platform.session import system_user_session
from commera.platform.store_config import get_store_company


def post_manual_issue_journal_entry(
	gift_card,
	amount: float,
	*,
	expense_account: str | None = None,
	note: str | None = None,
) -> str:
	"""Debit Promotional Expense (or supplied offset) and credit Gift Card Liability."""
	accounts = resolve_company_accounts(gift_card.company)
	debit_account = expense_account or accounts["promotional_expense_account"]
	credit_account = accounts["liability_account"]
	remark = build_journal_remark(f"Gift card {gift_card.name} issued", note)
	return submit_two_line_journal_entry(
		gift_card.company,
		debit_account=debit_account,
		credit_account=credit_account,
		amount=flt(amount),
		remark=remark,
		currency=gift_card.currency,
	)


def post_batch_issue_journal_entry(
	company: str,
	amount: float,
	card_count: int,
	*,
	currency: str | None = None,
	offset_account: str | None = None,
	prefix: str = "Bulk gift card batch",
	note: str | None = None,
) -> str:
	"""Post a single batched Journal Entry crediting Gift Card Liability for bulk issue or import."""
	accounts = resolve_company_accounts(company)
	debit_account = offset_account or accounts["promotional_expense_account"]
	credit_account = accounts["liability_account"]
	label = f"{prefix} ({card_count} card{'s' if card_count != 1 else ''})"
	return submit_two_line_journal_entry(
		company,
		debit_account=debit_account,
		credit_account=credit_account,
		amount=flt(amount),
		remark=build_journal_remark(label, note),
		currency=currency,
	)


def post_adjustment_journal_entry(
	gift_card,
	signed_amount: float,
	*,
	offset_account: str | None = None,
	note: str | None = None,
) -> str:
	"""Post GL adjustment for manual credit (positive) or manual debit (negative)."""
	accounts = resolve_company_accounts(gift_card.company)
	offset = offset_account or accounts["promotional_expense_account"]
	liability = accounts["liability_account"]
	absolute_amount = abs(flt(signed_amount))
	if flt(signed_amount) > 0:
		debit_account, credit_account = offset, liability
		prefix = f"Gift card {gift_card.name} credited"
	else:
		debit_account, credit_account = liability, offset
		prefix = f"Gift card {gift_card.name} debited"
	return submit_two_line_journal_entry(
		gift_card.company,
		debit_account=debit_account,
		credit_account=credit_account,
		amount=absolute_amount,
		remark=build_journal_remark(prefix, note),
		currency=gift_card.currency,
	)


def post_breakage_journal_entry(
	gift_card,
	amount: float,
	*,
	income_account: str | None = None,
	note: str | None = None,
) -> str:
	"""Recognize breakage: debit Gift Card Liability and credit Breakage Income."""
	accounts = resolve_company_accounts(gift_card.company)
	debit_account = accounts["liability_account"]
	credit_account = income_account or accounts["breakage_income_account"]
	remark = build_journal_remark(f"Gift card {gift_card.name} breakage", note)
	return submit_two_line_journal_entry(
		gift_card.company,
		debit_account=debit_account,
		credit_account=credit_account,
		amount=flt(amount),
		remark=remark,
		currency=gift_card.currency,
	)


def post_batch_breakage_journal_entry(
	company: str,
	amount: float,
	card_names: list[str],
	*,
	currency: str | None = None,
	income_account: str | None = None,
	note: str | None = None,
) -> str:
	"""Post a single ERPNext Journal Entry recognizing breakage across one or more cards."""
	accounts = resolve_company_accounts(company)
	debit_account = accounts["liability_account"]
	credit_account = income_account or accounts["breakage_income_account"]
	if len(card_names) == 1:
		prefix = f"Gift card {card_names[0]} breakage"
	else:
		prefix = f"Gift card breakage recognition ({len(card_names)} cards)"
	return submit_two_line_journal_entry(
		company,
		debit_account=debit_account,
		credit_account=credit_account,
		amount=flt(amount),
		remark=build_journal_remark(prefix, note),
		currency=currency,
	)


def post_gift_card_payment_entry(
	sales_invoice,
	amount: float,
	*,
	payment_type: str = "Receive",
	reference_no: str | None = None,
	remarks: str | None = None,
):
	"""Submit a Gift Card Receive Payment Entry; `amount` is in the invoice currency."""
	# Imported here because order invoicing reaches back into the gift card modules.
	from commera.orders.invoicing import (
		convert_invoice_amount,
		get_rounding_tolerance,
		set_payment_receipt,
	)

	paid_amount = flt(amount)
	if paid_amount <= 0:
		frappe.throw(_("Payment amount must be greater than zero."))
	if payment_type != "Receive":
		frappe.throw(_("Unsupported gift card payment type: {0}.").format(payment_type))

	accounts = resolve_company_accounts(sales_invoice.company)
	liability_account = accounts["liability_account"]
	liability_currency = frappe.get_cached_value("Account", liability_account, "account_currency")
	reference = cstr(reference_no).strip() or sales_invoice.name
	receipt = convert_invoice_amount(sales_invoice, paid_amount, sales_invoice.party_account_currency)
	outstanding = flt(sales_invoice.outstanding_amount)
	difference = flt(abs(receipt - outstanding), sales_invoice.precision("outstanding_amount"))
	is_settled = difference <= get_rounding_tolerance(sales_invoice)

	# Commera Admin and checkout flows post Gift Card Payment Entries without direct ERP Accounts rights.
	with system_user_session():
		payment_entry = get_payment_entry(
			"Sales Invoice",
			sales_invoice.name,
			party_amount=outstanding if is_settled else min(receipt, outstanding),
			bank_account=liability_account,
			bank_amount=convert_invoice_amount(sales_invoice, paid_amount, liability_currency),
		)
		set_payment_receipt(payment_entry, sales_invoice, paid_amount, is_settled)
		payment_entry.mode_of_payment = GIFT_CARD_PAYMENT_MODE
		payment_entry.reference_no = reference
		payment_entry.reference_date = getdate()
		if remarks:
			payment_entry.custom_remarks = 1
			payment_entry.remarks = remarks

		payment_entry.insert(ignore_permissions=True)
		payment_entry.submit()
		return payment_entry


def get_gift_card_liability_gl_balance(
	company: str | None = None,
	account: str | None = None,
) -> float:
	"""Return net credit balance (credit - debit) posted to Gift Card Liability in GL Entry."""
	company = company or get_store_company()
	if not company:
		return 0.0
	liability_account = account or resolve_company_accounts(company)["liability_account"]
	return get_account_net_credit(company, liability_account)


def get_account_net_credit(company: str, account: str, *, sales_invoice: str | None = None) -> float:
	"""Uncancelled credit minus debit on `account`, optionally for one Sales Invoice only."""
	gl_entry = frappe.qb.DocType("GL Entry")
	query = (
		frappe.qb.from_(gl_entry)
		.select((Sum(gl_entry.credit) - Sum(gl_entry.debit)).as_("net_credit"))
		.where((gl_entry.company == company) & (gl_entry.account == account) & (gl_entry.is_cancelled == 0))
	)
	if sales_invoice:
		query = query.where(
			(gl_entry.voucher_type == "Sales Invoice") & (gl_entry.voucher_no == sales_invoice)
		)
	return flt(query.run(pluck=True)[0], get_company_currency_precision(company))


def get_company_currency_precision(company: str) -> int:
	"""Decimals ERPNext keeps on a Journal Entry in the company's ledger currency."""
	company_currency = frappe.get_cached_value("Company", company, "default_currency")
	return (
		cint(frappe.get_precision("Journal Entry Account", "debit_in_account_currency", company_currency))
		or 2
	)


def convert_to_company_currency(
	company: str,
	amount: float,
	currency: str | None = None,
	*,
	posting_date=None,
) -> tuple[float, str]:
	"""Convert a gift card amount into the company's ledger currency via ERPNext Currency Exchange."""
	from erpnext.setup.utils import get_exchange_rate

	company_currency = cstr(frappe.get_cached_value("Company", company, "default_currency")).strip().upper()
	source_currency = cstr(currency).strip().upper() or company_currency
	precision = get_company_currency_precision(company)
	if not source_currency or not company_currency or source_currency == company_currency:
		return flt(amount, precision), company_currency

	rate = flt(
		get_exchange_rate(source_currency, company_currency, transaction_date=posting_date or getdate())
	)
	if rate <= 0:
		frappe.throw(
			_(
				"No valid exchange rate found from {0} to {1}. Configure a Currency Exchange rate before posting gift card GL entries."
			).format(source_currency, company_currency)
		)
	return flt(flt(amount) * rate, precision), company_currency


def get_reporting_exchange_rate(
	from_currency: str | None,
	to_currency: str | None,
	*,
	as_of_date=None,
) -> float:
	"""Read stored Currency Exchange rate (direct or inverse) without making external HTTP calls."""
	from erpnext.setup.utils import get_stored_exchange_rate

	source = cstr(from_currency).strip().upper()
	target = cstr(to_currency).strip().upper()
	if not source or not target or source == target:
		return 1.0
	reference_date = getdate(as_of_date) if as_of_date else getdate()
	rate = get_stored_exchange_rate(source, target, reference_date)
	if rate and flt(rate) > 0:
		return flt(rate)
	reverse_rate = get_stored_exchange_rate(target, source, reference_date)
	if reverse_rate and flt(reverse_rate) > 0:
		return flt(1.0 / flt(reverse_rate))
	return 0.0


def convert_amount_for_reporting(
	amount: float,
	from_currency: str | None,
	to_currency: str | None,
	transaction_date=None,
) -> float | None:
	"""Convert an amount at the stored exchange rate; None when the site has no rate for the pair."""
	source = cstr(from_currency).strip().upper()
	target = cstr(to_currency).strip().upper()
	if not source or source == target:
		return flt(amount, get_currency_precision(target))
	rate = get_reporting_exchange_rate(source, target, as_of_date=transaction_date) if target else 0.0
	return flt(flt(amount) * rate, get_currency_precision(target)) if rate > 0 else None


def summarize_reporting_amounts(rows, target_currency: str, transaction_date=None) -> dict:
	"""Total `(currency, amount)` rows in one currency, listing apart what has no exchange rate."""
	precision = get_currency_precision(target_currency)
	total = 0.0
	unconverted: dict[str, float] = {}
	for row in rows:
		currency, amount = (row["currency"], row["amount"]) if isinstance(row, dict) else row
		if not flt(amount):
			continue
		converted = convert_amount_for_reporting(amount, currency, target_currency, transaction_date)
		if converted is None:
			source = cstr(currency).strip().upper()
			unconverted[source] = flt(
				unconverted.get(source, 0.0) + flt(amount), get_currency_precision(source)
			)
		else:
			total = flt(total + converted, precision)
	return {
		"currency": target_currency,
		"amount": total,
		"unconverted_currencies": sorted(unconverted),
		"unconverted_totals": {currency: unconverted[currency] for currency in sorted(unconverted)},
	}


def submit_two_line_journal_entry(
	company: str,
	*,
	debit_account: str,
	credit_account: str,
	amount: float,
	remark: str,
	currency: str | None = None,
	posting_date=None,
) -> str:
	if flt(amount) <= 0:
		frappe.throw(_("Journal entry amount must be greater than zero."))
	resolved_date = getdate(posting_date) if posting_date else getdate()
	cost_center = frappe.get_cached_value("Company", company, "cost_center")
	# Commera Admin issues and adjusts gift cards without direct ERPNext Journal Entry submit rights.
	with system_user_session():
		converted_amount, company_currency = convert_to_company_currency(
			company, amount, currency, posting_date=resolved_date
		)
		if converted_amount <= 0:
			frappe.throw(_("Converted journal entry amount must be greater than zero."))
		source_currency = cstr(currency).strip().upper()
		final_remark = (
			f"{remark} ({source_currency} {flt(amount, get_currency_precision(source_currency))} -> {company_currency} {converted_amount})"
			if source_currency and company_currency and source_currency != company_currency
			else remark
		)
		journal_entry = frappe.get_doc(
			{
				"doctype": "Journal Entry",
				"voucher_type": "Journal Entry",
				"company": company,
				"posting_date": resolved_date,
				"user_remark": final_remark,
				"accounts": [
					build_journal_line(debit_account, debit=converted_amount, cost_center=cost_center),
					build_journal_line(credit_account, credit=converted_amount, cost_center=cost_center),
				],
			}
		)
		journal_entry.insert(ignore_permissions=True)
		journal_entry.submit()
		return journal_entry.name


def build_journal_line(
	account: str,
	*,
	debit: float = 0.0,
	credit: float = 0.0,
	cost_center: str | None = None,
) -> dict:
	report_type = frappe.get_cached_value("Account", account, "report_type")
	line = {
		"account": account,
		"debit_in_account_currency": flt(debit),
		"credit_in_account_currency": flt(credit),
	}
	if report_type == "Profit and Loss" and cost_center:
		line["cost_center"] = cost_center
	return line


def build_journal_remark(prefix: str, note: str | None) -> str:
	clean_note = cstr(note).strip()
	return f"{prefix}: {clean_note}" if clean_note else prefix


def get_promotional_discount_reference(sales_invoice_name: str) -> str:
	return f"GC-PROMO:{sales_invoice_name}"


def get_invoice_gift_card_items(sales_invoice) -> list:
	from commera.gift_cards.checkout import get_gift_card_item_codes

	item_codes = [row.item_code for row in sales_invoice.items if row.item_code]
	gift_card_codes = get_gift_card_item_codes(item_codes)
	return [
		row
		for row in sales_invoice.items
		if row.get("commera_is_gift_card") or cstr(row.item_code) in gift_card_codes
	]


def ensure_sales_invoice_gift_card_discount_accounts(sales_invoice, method=None) -> None:
	"""Map gift card invoice lines to Gift Card Liability and Promotional Expense for targeted discounts."""
	if sales_invoice.get("is_return"):
		return
	gift_card_items = get_invoice_gift_card_items(sales_invoice)
	if not gift_card_items:
		return
	accounts = resolve_company_accounts(sales_invoice.company)
	for item in gift_card_items:
		item.commera_is_gift_card = 1
		item.income_account = accounts["liability_account"]
		if flt(item.discount_amount) > 0 and not item.get("discount_account"):
			item.discount_account = accounts["promotional_expense_account"]


def reconcile_discounted_gift_card_invoice_gl(sales_invoice, method=None) -> str | None:
	"""Book Promotional Expense -> Gift Card Liability delta when ERPNext booked only the discounted net amount."""
	if sales_invoice.get("is_return"):
		return None
	gift_card_items = get_invoice_gift_card_items(sales_invoice)
	if not gift_card_items:
		return None

	accounts = resolve_company_accounts(sales_invoice.company)
	liability_account = accounts["liability_account"]
	precision = get_company_currency_precision(sales_invoice.company)
	expected_base_liability = flt(
		sum(get_base_face_rate(item) * flt(item.qty) for item in gift_card_items), precision
	)
	if expected_base_liability <= 0:
		return None

	actual_base_credit = get_account_net_credit(
		sales_invoice.company, liability_account, sales_invoice=sales_invoice.name
	)
	shortfall = flt(expected_base_liability - actual_base_credit, precision)
	if shortfall <= 0:
		return None

	reference = get_promotional_discount_reference(sales_invoice.name)
	existing = frappe.db.get_value("Journal Entry", {"cheque_no": reference, "docstatus": 1}, "name")
	if existing:
		return existing

	return submit_promotional_journal_entry(
		sales_invoice,
		debit_account=accounts["promotional_expense_account"],
		credit_account=liability_account,
		amount=shortfall,
		remark=f"Gift card promotional discount for {sales_invoice.name}",
	)


def get_base_face_rate(item) -> float:
	return flt(item.base_price_list_rate) if flt(item.base_price_list_rate) > 0 else flt(item.base_rate)


def submit_promotional_journal_entry(
	sales_invoice, *, debit_account: str, credit_account: str, amount: float, remark: str
) -> str:
	cost_center = frappe.get_cached_value("Company", sales_invoice.company, "cost_center")
	posting_date = sales_invoice.posting_date or getdate()
	# Sales Invoice submit runs during checkout where shoppers have no Journal Entry create rights.
	with system_user_session():
		journal_entry = frappe.get_doc(
			{
				"doctype": "Journal Entry",
				"voucher_type": "Journal Entry",
				"company": sales_invoice.company,
				"posting_date": posting_date,
				"cheque_no": get_promotional_discount_reference(sales_invoice.name),
				"cheque_date": posting_date,
				"user_remark": remark,
				"accounts": [
					build_journal_line(debit_account, debit=amount, cost_center=cost_center),
					build_journal_line(credit_account, credit=amount, cost_center=cost_center),
				],
			}
		)
		journal_entry.insert(ignore_permissions=True)
		journal_entry.submit()
		return journal_entry.name


def reverse_returned_gift_card_discount(sales_invoice, credit_note) -> str | None:
	"""Reverse the promotional discount of the gift cards `credit_note` returns, up to what is left of it."""
	booked = frappe.db.get_value(
		"Journal Entry",
		{"cheque_no": get_promotional_discount_reference(sales_invoice.name), "docstatus": 1},
		"total_debit",
	)
	if not booked:
		return None

	accounts = resolve_company_accounts(sales_invoice.company)
	precision = get_company_currency_precision(sales_invoice.company)
	invoice_items = {cstr(item.name): item for item in get_invoice_gift_card_items(sales_invoice)}
	returned_face_value = sum(
		get_base_face_rate(invoice_items[cstr(row.sales_invoice_item)]) * abs(flt(row.qty))
		for row in credit_note.items
		if cstr(row.sales_invoice_item) in invoice_items
	)
	returned_liability = -get_account_net_credit(
		sales_invoice.company, accounts["liability_account"], sales_invoice=credit_note.name
	)
	reversed_total = sum(flt(row.total_debit) for row in get_promotional_reversals(sales_invoice.name))
	amount = flt(min(returned_face_value - returned_liability, flt(booked) - reversed_total), precision)
	if amount <= 0:
		return None
	# Referenced to the credit note, so cancelling that note cancels this reversal too.
	return submit_promotional_journal_entry(
		credit_note,
		debit_account=accounts["liability_account"],
		credit_account=accounts["promotional_expense_account"],
		amount=amount,
		remark=f"Gift card promotional discount returned on {credit_note.name} for {sales_invoice.name}",
	)


def get_promotional_reversals(sales_invoice_name: str) -> list:
	credit_notes = frappe.get_all(
		"Sales Invoice", filters={"return_against": sales_invoice_name, "is_return": 1}, pluck="name"
	)
	if not credit_notes:
		return []
	references = [get_promotional_discount_reference(name) for name in credit_notes]
	return frappe.get_all(
		"Journal Entry",
		filters={"cheque_no": ("in", references), "docstatus": 1},
		fields=["name", "total_debit"],
	)


def cancel_discounted_gift_card_invoice_gl(sales_invoice, method=None) -> None:
	"""Cancel the invoice's promotional entry with its partial reversals, so together they net to zero."""
	reference = get_promotional_discount_reference(sales_invoice.name)
	journal_name = frappe.db.get_value("Journal Entry", {"cheque_no": reference, "docstatus": 1}, "name")
	if not journal_name:
		return
	reversals = [row.name for row in get_promotional_reversals(sales_invoice.name)]
	with system_user_session():
		for name in (journal_name, *reversals):
			cancel_journal_entry(name)


def cancel_journal_entry(name: str) -> None:
	frappe.get_doc("Journal Entry", name).cancel()
