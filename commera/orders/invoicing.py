# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt
"""Order invoicing, payment entry creation, multi-currency rounding, and COD settlement."""

import frappe
from erpnext.accounts.doctype.journal_entry.journal_entry import get_default_bank_cash_account
from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry
from erpnext.accounts.general_ledger import get_debit_credit_allowance
from frappe import _
from frappe.translate import print_language
from frappe.utils import getdate
from frappe.utils.data import flt

from commera.compat import make_sales_invoice
from commera.core import COD_PAYMENT_MODE, system_user_session
from commera.item_price_guard import skip_auto_item_price
from commera.paid_checkout import keep_accepted_addresses
from commera.plugin_events import STORE_ORDER_TYPE, fire_event


def gateway_mode_of_payment(gateway: str) -> str:
	mode_of_payment = frappe.db.get_value("Mode of Payment", (gateway or "").strip(), "name")
	if not mode_of_payment:
		frappe.throw(_("No Mode of Payment found matching gateway {0}").format(frappe.bold(gateway)))
	return mode_of_payment


def create_sales_invoice(
	sales_order, payment_mode: str, paid_amount: float, reference_no: str | None, *, gateway_request=None
):
	sales_invoice = make_sales_invoice(sales_order.name, ignore_permissions=True)
	keep_accepted_addresses(sales_invoice, sales_order)
	sales_invoice.flags.ignore_permissions = True
	sales_invoice.insert()
	sales_invoice.submit()
	capture = create_payment_entry(sales_invoice, payment_mode, paid_amount, reference_no)
	if gateway_request and capture:
		gateway_request.db_set("capture_payment_entry", capture.name, update_modified=False)
	return sales_invoice


def create_payment_entry(sales_invoice, payment_mode: str, paid_amount: float, reference_no: str | None):
	"""`paid_amount` is what the gateway charged, in the invoice currency."""
	receipt = convert_invoice_amount(sales_invoice, paid_amount, sales_invoice.party_account_currency)
	if receipt <= 0:
		return None
	outstanding = flt(sales_invoice.outstanding_amount)
	difference = flt(abs(receipt - outstanding), sales_invoice.precision("outstanding_amount"))
	is_settled = difference <= get_rounding_tolerance(sales_invoice)

	mode_of_payment = gateway_mode_of_payment(payment_mode)
	bank = get_default_bank_cash_account(
		sales_invoice.company, "Cash", mode_of_payment=mode_of_payment, fetch_balance=False
	)
	payment_entry = get_payment_entry(
		"Sales Invoice",
		sales_invoice.name,
		party_amount=outstanding if is_settled else min(receipt, outstanding),
		bank_account=bank.get("account"),
		bank_amount=convert_invoice_amount(sales_invoice, paid_amount, bank.get("account_currency")),
	)
	set_payment_receipt(payment_entry, sales_invoice, paid_amount, is_settled)
	payment_entry.mode_of_payment = mode_of_payment
	if reference_no:
		# Load-bearing: refund_on_payment_entry matches a refund Payment Entry back to its gateway session on this.
		payment_entry.reference_no = reference_no
		payment_entry.reference_date = getdate()

	payment_entry.flags.ignore_permissions = True
	payment_entry.insert()
	payment_entry.submit()
	return payment_entry


def get_rounding_tolerance(sales_invoice) -> float:
	"""Up to half a minor unit per converted item row, tax row, total and receipt,
	capped at the drift ERPNext allows a Sales Invoice's GL entries."""
	if sales_invoice.party_account_currency == sales_invoice.currency:
		return 0
	precision = sales_invoice.precision("outstanding_amount")
	row_drift = (len(sales_invoice.items) + len(sales_invoice.taxes) + 2) * 10**-precision / 2
	return min(row_drift, get_debit_credit_allowance(sales_invoice.doctype, precision))


def set_payment_receipt(payment_entry, sales_invoice, paid_amount, is_settled):
	"""Record the whole charge. An overpayment stays unallocated, as a customer advance."""
	if not is_settled:
		payment_entry.paid_amount = convert_invoice_amount(
			sales_invoice, paid_amount, payment_entry.paid_from_account_currency
		)
	receipt = convert_invoice_amount(sales_invoice, paid_amount, payment_entry.paid_to_account_currency)
	if receipt is not None:
		payment_entry.received_amount = receipt
	if payment_entry.paid_from_account_currency == payment_entry.paid_to_account_currency:
		# ERPNext sets received_amount from paid_amount for accounts in the same currency.
		payment_entry.paid_amount = receipt
		payment_entry.set_amounts_in_company_currency()
		difference = flt(
			payment_entry.base_total_allocated_amount - payment_entry.base_received_amount,
			payment_entry.precision("difference_amount"),
		)
		if is_settled and difference:
			add_rounding_deduction(payment_entry, difference)
	payment_entry.set_amounts()


def add_rounding_deduction(payment_entry, amount):
	company = frappe.get_cached_doc("Company", payment_entry.company)
	account = get_rounding_account(company)
	if not account:
		frappe.throw(
			_("Set an Exchange Gain / Loss Account or Round Off Account for {0}").format(company.name)
		)
	payment_entry.append(
		"deductions", {"account": account, "cost_center": company.cost_center, "amount": amount}
	)


def get_rounding_account(company) -> str | None:
	return company.exchange_gain_loss_account or company.round_off_account


def convert_invoice_amount(sales_invoice, amount: float, currency: str | None) -> float | None:
	"""An invoice-currency amount in `currency`, at the invoice's own rate. None for a third currency,
	which ERPNext then converts at its exchange rate."""
	if currency == sales_invoice.currency:
		return flt(amount)
	if currency == sales_invoice.company_currency:
		return flt(
			flt(amount) * flt(sales_invoice.conversion_rate), sales_invoice.precision("outstanding_amount")
		)
	return None


def invoice_cod_order(sales_order_name: str):
	sales_order = frappe.get_doc("Sales Order", sales_order_name)
	if (
		sales_order.order_type != STORE_ORDER_TYPE
		or sales_order.custom_ecommerce_payment_mode != COD_PAYMENT_MODE
		or sales_order.docstatus != 1
		or sales_order.status == "Closed"
	):
		return
	if frappe.db.exists("Sales Invoice Item", {"sales_order": sales_order.name, "docstatus": ["<", 2]}):
		return

	with print_language(sales_order.language), system_user_session(), skip_auto_item_price():
		create_sales_invoice(
			sales_order,
			COD_PAYMENT_MODE,
			flt(sales_order.rounded_total or sales_order.grand_total),
			sales_order.name,
		)
	fire_event("order_paid", "Sales Order", sales_order.name)
