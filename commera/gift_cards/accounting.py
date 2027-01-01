# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

"""ERPNext accounting bootstrap for gift cards and re-exports of GL posting helpers."""

from __future__ import annotations

import frappe
from frappe import _
from frappe.utils.data import cint, cstr, flt

from commera.platform.session import system_user_session
from commera.platform.store_config import get_store_company
from commera.taxes.regional import india

SETTINGS_DOCTYPE = "Commera Gift Card Settings"
GIFT_CARD_PAYMENT_MODE = "Gift Card"
LIABILITY_ACCOUNT_NAME = "Gift Card Liability"
PROMOTIONAL_EXPENSE_ACCOUNT_NAME = "Gift Card Promotional Expense"
BREAKAGE_INCOME_ACCOUNT_NAME = "Gift Card Breakage Income"
TAX_EXEMPT_ACCOUNT_NAME = "Gift Card Tax Exempt"
TAX_EXEMPT_TEMPLATE_TITLE = "Gift Card Tax Exempt"
# A gift card sale is not a supply under GST (CBIC Circular 243/37/2024), so it is not nil-rated either.
GIFT_CARD_GST_TREATMENT = "Non-GST"


def ensure_gift_card_accounting(
	company: str | None = None,
	*,
	liability_account: str | None = None,
	raise_if_missing_company: bool = True,
) -> dict:
	"""Idempotently provision liability, expense, income, Mode of Payment, and 0% tax template."""
	company = company or get_store_company()
	if not company:
		if raise_if_missing_company:
			frappe.throw(_("Set a company in store settings before enabling gift cards."))
		return {}

	# Commera Admin enables gift cards without direct ERPNext Account or Mode of Payment create rights.
	with system_user_session():
		resolved_liability = liability_account or ensure_leaf_account(
			company,
			LIABILITY_ACCOUNT_NAME,
			root_type="Liability",
			report_type="Balance Sheet",
			preferred_parents=("Current Liabilities",),
			account_type="",
		)
		mode_of_payment = ensure_gift_card_payment_mode(company, resolved_liability)
		promotional_expense = ensure_leaf_account(
			company,
			PROMOTIONAL_EXPENSE_ACCOUNT_NAME,
			root_type="Expense",
			report_type="Profit and Loss",
			preferred_parents=("Indirect Expenses", "Expenses"),
			account_type="",
		)
		breakage_income = ensure_leaf_account(
			company,
			BREAKAGE_INCOME_ACCOUNT_NAME,
			root_type="Income",
			report_type="Profit and Loss",
			preferred_parents=("Indirect Income", "Income"),
			account_type="",
		)
		tax_template = ensure_tax_exempt_item_template(company)

	return {
		"company": company,
		"liability_account": resolved_liability,
		"mode_of_payment": mode_of_payment,
		"promotional_expense_account": promotional_expense,
		"breakage_income_account": breakage_income,
		"tax_exempt_item_tax_template": tax_template,
	}


def ensure_gift_card_accounting_if_enabled() -> None:
	if not frappe.db.exists("DocType", SETTINGS_DOCTYPE):
		return
	if not cint(frappe.db.get_single_value(SETTINGS_DOCTYPE, "enabled")):
		return
	company = get_store_company()
	if not company:
		return
	existing_liability = frappe.db.get_single_value(SETTINGS_DOCTYPE, "liability_account")
	ensure_gift_card_accounting(
		company, liability_account=existing_liability or None, raise_if_missing_company=False
	)


def resolve_company_accounts(company: str) -> dict:
	settings = frappe.get_cached_doc(SETTINGS_DOCTYPE)
	store_company = get_store_company()
	if company == store_company and (
		settings.liability_account
		and settings.promotional_expense_account
		and settings.breakage_income_account
	):
		return {
			"liability_account": settings.liability_account,
			"promotional_expense_account": settings.promotional_expense_account,
			"breakage_income_account": settings.breakage_income_account,
		}
	return ensure_gift_card_accounting(company)


def ensure_leaf_account(
	company: str,
	account_name: str,
	*,
	root_type: str,
	report_type: str,
	preferred_parents: tuple[str, ...],
	account_type: str = "",
) -> str:
	existing = frappe.db.get_value(
		"Account",
		{"company": company, "account_name": account_name, "is_group": 0},
		"name",
	)
	if existing:
		return existing

	parent_account = find_parent_account(company, root_type, preferred_parents)
	if not parent_account:
		frappe.throw(_("Could not find a {0} group account for company {1}.").format(root_type, company))

	account = frappe.get_doc(
		{
			"doctype": "Account",
			"account_name": account_name,
			"parent_account": parent_account,
			"company": company,
			"is_group": 0,
			"root_type": root_type,
			"report_type": report_type,
			"account_type": account_type,
		}
	)
	account.insert(ignore_permissions=True)
	return account.name


def find_parent_account(
	company: str,
	root_type: str,
	preferred_names: tuple[str, ...],
) -> str | None:
	for parent_name in preferred_names:
		found = frappe.db.get_value(
			"Account",
			{"company": company, "account_name": parent_name, "is_group": 1},
			"name",
		)
		if found:
			return found
	return frappe.db.get_value(
		"Account",
		{"company": company, "root_type": root_type, "is_group": 1},
		"name",
		order_by="lft asc",
	)


def ensure_gift_card_payment_mode(company: str, liability_account: str) -> str:
	if not frappe.db.exists("Mode of Payment", GIFT_CARD_PAYMENT_MODE):
		frappe.get_doc(
			{
				"doctype": "Mode of Payment",
				"mode_of_payment": GIFT_CARD_PAYMENT_MODE,
				"enabled": 1,
				"type": "General",
			}
		).insert(ignore_permissions=True)

	payment_mode = frappe.get_doc("Mode of Payment", GIFT_CARD_PAYMENT_MODE)
	changed = False
	if payment_mode.type != "General":
		payment_mode.type = "General"
		changed = True
	if not cint(payment_mode.enabled):
		payment_mode.enabled = 1
		changed = True

	company_row = next((row for row in payment_mode.accounts if row.company == company), None)
	if company_row is None:
		payment_mode.append("accounts", {"company": company, "default_account": liability_account})
		changed = True
	elif company_row.default_account != liability_account:
		company_row.default_account = liability_account
		changed = True

	if changed:
		payment_mode.save(ignore_permissions=True)
	return payment_mode.name


def cover_tax_account(account, method=None) -> None:
	if account.account_type != "Tax" or cint(account.is_group) or cint(account.disabled):
		return
	if get_tax_exempt_item_template(account.company):
		ensure_tax_exempt_item_template(account.company)


def get_tax_exempt_item_template(company: str) -> str | None:
	return frappe.db.get_value(
		"Item Tax Template",
		{"company": company, "title": TAX_EXEMPT_TEMPLATE_TITLE, "disabled": 0},
		"name",
	)


def ensure_tax_exempt_item_template(company: str) -> str:
	existing = get_tax_exempt_item_template(company)
	if existing:
		cover_new_tax_accounts(existing, company)
	if non_gst := india.get_untaxed_template(company, GIFT_CARD_GST_TREATMENT):
		return non_gst
	if existing:
		return existing

	tax_accounts = get_company_tax_accounts(company)
	if not tax_accounts:
		tax_accounts = [
			ensure_leaf_account(
				company,
				TAX_EXEMPT_ACCOUNT_NAME,
				root_type="Liability",
				report_type="Balance Sheet",
				preferred_parents=("Duties and Taxes", "Current Liabilities"),
				account_type="Tax",
			)
		]

	template = frappe.get_doc(
		{
			"doctype": "Item Tax Template",
			"title": TAX_EXEMPT_TEMPLATE_TITLE,
			"company": company,
			"taxes": [{"tax_type": account, "tax_rate": 0} for account in tax_accounts],
		}
	)
	set_zero_rate_treatment(template)
	template.insert(ignore_permissions=True)
	return template.name


def is_tax_exempt_placeholder(tax) -> bool:
	return cstr(tax.account_head).startswith(f"{TAX_EXEMPT_ACCOUNT_NAME} - ") and not flt(tax.tax_amount)


def cover_new_tax_accounts(template_name: str, company: str) -> None:
	"""A tax account added after the template, such as GST turned on later, would otherwise tax gift cards."""
	template = frappe.get_doc("Item Tax Template", template_name)
	covered = {row.tax_type for row in template.taxes}
	missing = [account for account in get_company_tax_accounts(company) if account not in covered]
	if not missing:
		return
	for account in missing:
		template.append("taxes", {"tax_type": account, "tax_rate": 0})
	set_zero_rate_treatment(template)
	template.flags.ignore_validate = True
	template.save(ignore_permissions=True)


def set_zero_rate_treatment(template) -> None:
	"""India Compliance marks a new template taxable, and then refuses its 0% rate."""
	if template.meta.has_field("gst_treatment"):
		template.gst_treatment = GIFT_CARD_GST_TREATMENT


def get_company_tax_accounts(company: str) -> list[str]:
	return frappe.get_all(
		"Account",
		filters={"company": company, "is_group": 0, "disabled": 0, "account_type": "Tax"},
		pluck="name",
		order_by="name asc",
		limit=50,
	)


def validate_active_offset_account(account: str, company: str) -> str:
	details = frappe.db.get_value(
		"Account",
		account,
		["company", "is_group", "disabled"],
		as_dict=True,
	)
	if not details or details.company != company or cint(details.is_group) or cint(details.disabled):
		frappe.throw(
			_("Offset account {0} must be an active ledger account for {1}.").format(account, company)
		)
	return account


_GL_REEXPORTS = {
	"get_gift_card_liability_gl_balance",
	"post_adjustment_journal_entry",
	"post_breakage_journal_entry",
	"post_gift_card_payment_entry",
	"post_manual_issue_journal_entry",
}


def __getattr__(name: str):
	if name in _GL_REEXPORTS:
		from commera.gift_cards import gl

		return getattr(gl, name)
	raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
