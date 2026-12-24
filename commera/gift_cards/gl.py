# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

"""ERPNext Journal Entry and Payment Entry helpers for gift cards."""

from __future__ import annotations

import frappe
from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry
from frappe import _
from frappe.query_builder.functions import Sum
from frappe.utils.data import cstr, flt, getdate

from commera.core import system_user_session
from commera.gift_cards.accounting import (
	GIFT_CARD_PAYMENT_MODE,
	resolve_company_accounts,
)
from commera.store_config import get_store_company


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
	"""Submit a Gift Card Payment Entry (Receive for redemption, Pay for refund)."""
	paid_amount = flt(amount)
	if paid_amount <= 0:
		frappe.throw(_("Payment amount must be greater than zero."))

	accounts = resolve_company_accounts(sales_invoice.company)
	liability_account = accounts["liability_account"]
	reference = cstr(reference_no).strip() or sales_invoice.name

	# Commera Admin and checkout flows post Gift Card Payment Entries without direct ERP Accounts rights.
	with system_user_session():
		if payment_type == "Receive":
			payment_entry = get_payment_entry(
				"Sales Invoice",
				sales_invoice.name,
				party_amount=min(paid_amount, flt(sales_invoice.outstanding_amount)),
				bank_account=liability_account,
				bank_amount=paid_amount,
			)
			payment_entry.mode_of_payment = GIFT_CARD_PAYMENT_MODE
			payment_entry.reference_no = reference
			payment_entry.reference_date = getdate()
			if remarks:
				payment_entry.custom_remarks = 1
				payment_entry.remarks = remarks
		elif payment_type == "Pay":
			payment_entry = frappe.get_doc(
				{
					"doctype": "Payment Entry",
					"payment_type": "Pay",
					"mode_of_payment": GIFT_CARD_PAYMENT_MODE,
					"company": sales_invoice.company,
					"party_type": "Customer",
					"party": sales_invoice.customer,
					"paid_from": liability_account,
					"paid_to": sales_invoice.debit_to,
					"paid_amount": paid_amount,
					"received_amount": paid_amount,
					"reference_no": reference,
					"reference_date": getdate(),
					"custom_remarks": 1 if remarks else 0,
					"remarks": remarks or "",
				}
			)
		else:
			frappe.throw(_("Unsupported gift card payment type: {0}.").format(payment_type))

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
	gl_entry = frappe.qb.DocType("GL Entry")
	row = (
		frappe.qb.from_(gl_entry)
		.select((Sum(gl_entry.credit) - Sum(gl_entry.debit)).as_("net_credit"))
		.where(
			(gl_entry.company == company)
			& (gl_entry.account == liability_account)
			& (gl_entry.is_cancelled == 0)
		)
		.run(as_dict=True)
	)
	return flt(row[0].net_credit if row and row[0].net_credit is not None else 0.0, 2)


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
	precision = (
		frappe.get_precision("Journal Entry Account", "debit_in_account_currency", company_currency) or 2
	)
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
	*,
	as_of_date=None,
) -> float:
	"""Convert an amount to target reporting currency using stored exchange rates."""
	numeric = flt(amount)
	if not numeric:
		return 0.0
	rate = get_reporting_exchange_rate(from_currency, to_currency, as_of_date=as_of_date)
	return flt(numeric * rate, 2) if rate > 0 else flt(numeric, 2)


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
			f"{remark} ({source_currency} {flt(amount, 2)} -> {company_currency} {converted_amount})"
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
	expected_base_liability = flt(
		sum(
			(flt(item.base_price_list_rate) if flt(item.base_price_list_rate) > 0 else flt(item.base_rate))
			* flt(item.qty)
			for item in gift_card_items
		),
		2,
	)
	if expected_base_liability <= 0:
		return None

	gl_entry = frappe.qb.DocType("GL Entry")
	row = (
		frappe.qb.from_(gl_entry)
		.select((Sum(gl_entry.credit) - Sum(gl_entry.debit)).as_("net_credit"))
		.where(
			(gl_entry.voucher_type == "Sales Invoice")
			& (gl_entry.voucher_no == sales_invoice.name)
			& (gl_entry.account == liability_account)
			& (gl_entry.is_cancelled == 0)
		)
		.run(as_dict=True)
	)
	actual_base_credit = flt(row[0].net_credit if row and row[0].net_credit is not None else 0.0, 2)
	shortfall = flt(expected_base_liability - actual_base_credit, 2)
	if shortfall <= 0:
		return None

	reference = get_promotional_discount_reference(sales_invoice.name)
	existing = frappe.db.get_value("Journal Entry", {"cheque_no": reference, "docstatus": 1}, "name")
	if existing:
		return existing

	cost_center = frappe.get_cached_value("Company", sales_invoice.company, "cost_center")
	# Sales Invoice submit runs during checkout where shoppers have no Journal Entry create rights.
	with system_user_session():
		journal_entry = frappe.get_doc(
			{
				"doctype": "Journal Entry",
				"voucher_type": "Journal Entry",
				"company": sales_invoice.company,
				"posting_date": sales_invoice.posting_date or getdate(),
				"cheque_no": reference,
				"cheque_date": sales_invoice.posting_date or getdate(),
				"user_remark": f"Gift card promotional discount for {sales_invoice.name}",
				"accounts": [
					build_journal_line(
						accounts["promotional_expense_account"],
						debit=shortfall,
						cost_center=cost_center,
					),
					build_journal_line(liability_account, credit=shortfall, cost_center=cost_center),
				],
			}
		)
		journal_entry.insert(ignore_permissions=True)
		journal_entry.submit()
		return journal_entry.name


def cancel_discounted_gift_card_invoice_gl(sales_invoice, method=None) -> None:
	reference = get_promotional_discount_reference(sales_invoice.name)
	journal_name = frappe.db.get_value("Journal Entry", {"cheque_no": reference, "docstatus": 1}, "name")
	if not journal_name:
		return
	with system_user_session():
		frappe.get_doc("Journal Entry", journal_name).cancel()
