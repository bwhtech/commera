# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt
"""Order invoicing, payment entry creation, multi-currency rounding, and COD settlement."""

import frappe
from erpnext.accounts.doctype.journal_entry.journal_entry import get_default_bank_cash_account
from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry
from erpnext.accounts.general_ledger import get_debit_credit_allowance
from frappe import _
from frappe.query_builder import Order
from frappe.translate import print_language
from frappe.utils import getdate
from frappe.utils.data import cint, cstr, flt

from commera.checkout.charges import get_charge_amount
from commera.checkout.cod import COD_PAYMENT_MODE
from commera.checkout.item_price_guard import skip_auto_item_price
from commera.checkout.paid_checkout import keep_accepted_addresses
from commera.events.outbox import fire_event
from commera.platform.compat import get_company_account, make_sales_invoice
from commera.platform.db import latest_committed_reads
from commera.platform.session import system_user_session
from commera.sdk import STORE_ORDER_TYPE


def gateway_mode_of_payment(gateway: str) -> str:
	mode_of_payment = frappe.db.get_value("Mode of Payment", (gateway or "").strip(), "name")
	if not mode_of_payment:
		frappe.throw(_("No Mode of Payment found matching gateway {0}").format(frappe.bold(gateway)))
	return mode_of_payment


def get_gateway_accounting_error(company: str, gateway: str) -> str | None:
	"""Check that ERPNext can post a Payment Entry for `gateway` in `company` before capturing money."""
	mode_of_payment = frappe.db.get_value("Mode of Payment", (gateway or "").strip(), "name")
	if not mode_of_payment:
		return f"No Mode of Payment exists matching gateway '{gateway}'."
	try:
		bank = get_default_bank_cash_account(
			company, "Cash", mode_of_payment=mode_of_payment, fetch_balance=False
		)
	except Exception as err:
		return f"Mode of Payment '{mode_of_payment}' has no usable account for Company '{company}': {err}"
	if not (bank and bank.get("account")):
		return (
			f"Mode of Payment '{mode_of_payment}' has no default account configured for Company '{company}'."
		)
	return None


def create_sales_invoice(
	sales_order,
	payment_mode: str,
	paid_amount: float,
	reference_no: str | None,
	*,
	gateway_request=None,
	tender_settlement=None,
):
	sales_invoice = make_sales_invoice(sales_order.name, ignore_permissions=True)
	keep_accepted_addresses(sales_invoice, sales_order)
	sales_invoice.flags.ignore_permissions = True
	sales_invoice.insert()
	sales_invoice.submit()
	if tender_settlement and tender_settlement.has_tenders:
		tender_settlement.settle(sales_order, sales_invoice)
		sales_invoice.reload()
	if flt(paid_amount) > 0:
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
	return get_company_account(company.name, "exchange_gain_loss_account") or get_company_account(
		company.name, "round_off_account"
	)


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
	# Locked as committed: two recomputes of a delivered order must not both book the cash.
	with latest_committed_reads():
		frappe.db.get_value("Sales Order", sales_order.name, "name", for_update=True)
		invoiced = frappe.db.get_values(
			"Sales Invoice Item",
			{"sales_order": sales_order.name, "docstatus": ["<", 2]},
			"name",
			limit=1,
			for_update=True,
		)
		if invoiced:
			return
		with print_language(sales_order.language), system_user_session(), skip_auto_item_price():
			create_sales_invoice(
				sales_order,
				COD_PAYMENT_MODE,
				flt(sales_order.rounded_total or sales_order.grand_total),
				sales_order.name,
			)
	fire_event("order_paid", "Sales Order", sales_order.name)


PAYMENT_MODE_FALLBACKS = {
	"Cash": ("Cash", COD_PAYMENT_MODE),
	"Cash on delivery": (COD_PAYMENT_MODE, "Cash"),
	"UPI": ("UPI", "Bank Transfer", "Cash", COD_PAYMENT_MODE),
	"UPI on delivery": ("UPI", COD_PAYMENT_MODE, "Cash"),
	"Bank transfer": ("Bank Transfer", "Wire Transfer", "Bank Draft", "Cash"),
	"Courier remittance": ("Bank Transfer", "Wire Transfer", COD_PAYMENT_MODE, "Cash"),
}


def book_order_payment(
	sales_order: str, amount: float, method: str, expected_due: float | None = None
) -> dict:
	from commera.orders.packages import format_amount, log_fulfilment_event
	from commera.orders.payments import require_payment_permission
	from commera.orders.picking import lock_sales_order

	require_payment_permission(sales_order)

	order = lock_sales_order(sales_order)
	if order.docstatus == 2:
		frappe.throw(_("Cannot record a payment on a cancelled order."))

	precision = frappe.get_precision("Sales Order", "grand_total", order.currency)
	paid_amount = flt(amount, precision)
	if paid_amount <= 0:
		frappe.throw(_("Payment amount must be greater than zero."))

	due = flt(get_order_due(order), precision)
	if expected_due is not None and flt(expected_due, precision) != due:
		frappe.throw(_("The balance changed. Refresh the order and check its payments."))
	if due <= 0:
		frappe.throw(_("This order is already paid in full."))
	if paid_amount > due:
		frappe.throw(_("Payment amount cannot exceed the due balance of {0}.").format(due))

	display_method = cstr(method).strip() or _("Cash")
	invoice = ensure_sales_invoice(order, paid_amount)
	pe = submit_order_payment_entry(order, invoice, paid_amount, display_method)

	log_fulfilment_event(
		order.name,
		_("{0} received · {1}").format(format_amount(paid_amount, order.currency), display_method),
		"lucide-banknote",
		tone="green",
	)
	if get_order_due(order) <= 0:
		fire_event("order_paid", "Sales Order", order.name)
		if order.get("commera_contains_gift_card"):
			from commera.gift_cards.fulfillment import fulfill_paid_order_gift_cards

			fulfill_paid_order_gift_cards(order.name)
	return {"payment_entry": pe.name}


def get_order_due(order) -> float:
	"""The balance under the order lock: payments read as committed, summed at currency precision."""
	from commera.orders.packages import payable_total
	from commera.orders.payments import read_order_payments_detail

	payments = read_order_payments_detail(order.name, for_update=True)
	precision = frappe.get_precision("Sales Order", "grand_total", order.currency)
	paid = flt(sum(flt(row["amount"]) for row in payments), precision)
	total = flt(payable_total(order), precision)
	return max(flt(total - paid, precision), 0.0)


def order_outstanding_invoices(order):
	"""Read under the order lock as committed, so a payment booked while this request waited counts."""
	with latest_committed_reads():
		names = frappe.db.get_values(
			"Sales Invoice Item",
			{"sales_order": order.name, "docstatus": 1},
			"parent",
			pluck=True,
			for_update=True,
		)
		if not names:
			return []
		invoice_names = frappe.db.get_values(
			"Sales Invoice",
			{"name": ["in", names], "docstatus": 1, "is_return": 0, "outstanding_amount": [">", 0]},
			"name",
			pluck=True,
			order_by="posting_date asc, creation asc",
			for_update=True,
		)
		return [frappe.get_doc("Sales Invoice", name, for_update=True) for name in invoice_names]


def invoice_order_amount(invoice, amount):
	return (
		flt(amount)
		if invoice.party_account_currency == invoice.currency
		else flt(amount) / flt(invoice.conversion_rate or 1)
	)


def ensure_sales_invoice(order, paid_amount=0):
	invoices = order_outstanding_invoices(order)
	if paid_amount > 0 and any(
		row.sales_order and row.sales_order != order.name for invoice in invoices for row in invoice.items
	):
		frappe.throw(_("This order shares an invoice with another order. Record its payment in ERPNext."))
	available = sum(invoice_order_amount(invoice, invoice.outstanding_amount) for invoice in invoices)
	if not invoices or (available < paid_amount and flt(order.per_billed) < 100):
		with system_user_session():
			if order.docstatus == 0:
				order.flags.ignore_permissions = True
				order.submit()
			invoice = make_sales_invoice(order.name, ignore_permissions=True)
			keep_accepted_addresses(invoice, order)
			invoice.flags.ignore_permissions = True
			invoice.insert()
			invoice.submit()
			invoices.append(invoice)
	return invoices


def resolve_mode_of_payment(display_method: str, company: str) -> tuple[str | None, str | None, str | None]:
	"""Find the best matching Mode of Payment with a configured account for the company."""
	candidates = list(
		dict.fromkeys(
			[display_method, *PAYMENT_MODE_FALLBACKS.get(display_method, ()), "Cash", COD_PAYMENT_MODE]
		)
	)
	for candidate in candidates:
		if not candidate or not frappe.db.exists("Mode of Payment", candidate):
			continue
		if not frappe.db.get_value(
			"Mode of Payment Account", {"parent": candidate, "company": company}, "default_account"
		):
			continue
		bank = get_default_bank_cash_account(company, "Cash", mode_of_payment=candidate, fetch_balance=False)
		if bank and bank.get("account"):
			return candidate, bank.get("account"), bank.get("account_currency")

	bank = get_default_bank_cash_account(company, "Cash", fetch_balance=False)
	return None, bank.get("account") if bank else None, bank.get("account_currency") if bank else None


def submit_order_payment_entry(order, invoices, paid_amount: float, display_method: str):
	"""Allocate the receipt across outstanding invoices without creating an advance."""
	from commera.orders.payments import PAYMENT_REMARK_PREFIX

	with system_user_session():
		remaining = paid_amount
		payment_entry = None
		for invoice in invoices:
			share = min(remaining, invoice_order_amount(invoice, invoice.outstanding_amount))
			if share <= 0:
				continue
			mode, account, account_currency = resolve_mode_of_payment(display_method, invoice.company)
			part = get_payment_entry(
				"Sales Invoice",
				invoice.name,
				party_amount=convert_invoice_amount(invoice, share, invoice.party_account_currency),
				bank_account=account,
				bank_amount=convert_invoice_amount(invoice, share, account_currency),
			)
			if payment_entry is None:
				payment_entry = part
			else:
				payment_entry.paid_amount += part.paid_amount
				payment_entry.received_amount += part.received_amount
				for reference in part.references:
					payment_entry.append("references", reference.as_dict())
			remaining = flt(remaining - share, 6)
		if remaining > 0.000001 or payment_entry is None:
			frappe.throw(_("Outstanding invoices cannot cover this payment."))
		payment_entry.mode_of_payment = mode
		payment_entry.reference_no = order.name
		payment_entry.reference_date = getdate()
		payment_entry.custom_remarks = 1
		payment_entry.remarks = f"{PAYMENT_REMARK_PREFIX}{display_method}"
		payment_entry.flags.ignore_permissions = True
		payment_entry.insert()
		payment_entry.submit()
		return payment_entry


def build_order_invoices_query():
	"""Submitted Sales Invoices joined to the Sales Order they were raised against, nothing selected yet.
	A payment's reference points at the invoice, never the order - so this walks Sales Invoice Item.sales_order."""
	sales_invoice_item = frappe.qb.DocType("Sales Invoice Item")
	sales_invoice = frappe.qb.DocType("Sales Invoice")
	return (
		frappe.qb.from_(sales_invoice_item)
		.join(sales_invoice)
		.on(sales_invoice_item.parent == sales_invoice.name)
		.where(sales_invoice.docstatus == 1)
	)


def read_order_invoices(order_name: str | int) -> list:
	"""Submitted Sales Invoices for one order, newest first; credit notes excluded - the return mapper copies
	`sales_order` onto them too. `creation` is selected: Postgres rejects a DISTINCT ordered by a column it lacks."""
	sales_invoice_item = frappe.qb.DocType("Sales Invoice Item")
	sales_invoice = frappe.qb.DocType("Sales Invoice")
	rows = (
		build_order_invoices_query()
		.select(sales_invoice.name, sales_invoice.creation)
		.distinct()
		.where(sales_invoice_item.sales_order == order_name)
		.where(sales_invoice.is_return == 0)
		.orderby(sales_invoice.creation, order=Order.desc)
	).run(as_dict=True)
	return [cstr(row.name) for row in rows]


def create_monetary_credit_note(order, amount: float) -> str | None:
	"""Create a submitted return Sales Invoice matching `amount` without restocking goods."""
	try:
		from erpnext.accounts.doctype.sales_invoice.mapper import make_sales_return
	except ImportError:
		from erpnext.accounts.doctype.sales_invoice.sales_invoice import make_sales_return

	submitted_invoices = read_order_invoices(order.name)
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
			credit_note = _build_partial_return_invoice(
				make_sales_return, invoice, target, original_total, precision
			)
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


def _build_partial_return_invoice(
	make_sales_return, invoice, target: float, original_total: float, precision: int
):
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
