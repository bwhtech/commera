import math

import frappe
from erpnext.setup.setup_wizard.operations.taxes_setup import get_or_create_account
from frappe import _
from frappe.utils import cstr

from commera.gift_cards.accounting import TAX_EXEMPT_TEMPLATE_TITLE
from commera.taxes import service
from commera.taxes.regional import india

TAX_ACCOUNT_FIELD = "tax_account"
TAX_ACCOUNT_NAME = "Store Tax"


def add_tax_rate(company: str, title: str, rate: float | str):
	if india.is_indian_company(company):
		frappe.throw(_("GST rates come from India Compliance."))
	title = " ".join(cstr(title).split())
	if not title:
		frappe.throw(_("Enter a name for the tax rate."))
	rate = parse_rate(rate)
	check_title_is_free(company, title)
	account = get_rate_account(company)

	frappe.get_doc(
		{
			"doctype": service.SALES_TEMPLATE,
			"title": title,
			"company": company,
			"taxes": [
				{
					"charge_type": "On Net Total",
					"account_head": account,
					"description": title,
					"rate": rate,
					"cost_center": frappe.get_cached_value("Company", company, "cost_center"),
					"included_in_print_rate": int(service.read_prices_tax_inclusive(company)),
				}
			],
		}
	).insert(ignore_permissions=True)

	item_template = frappe.get_doc(
		{
			"doctype": service.ITEM_TEMPLATE,
			"title": title,
			"company": company,
			"taxes": [{"tax_type": account, "tax_rate": rate}],
		}
	)
	if item_template.meta.has_field("gst_treatment"):
		item_template.update({"gst_treatment": "Taxable" if rate else "Nil-Rated", "gst_rate": rate})
	item_template.insert(ignore_permissions=True)


def parse_rate(rate: float | str) -> float:
	try:
		value = float(rate)
	except (TypeError, ValueError):
		value = math.nan
	if not 0 <= value <= 100:
		frappe.throw(_("Enter a tax rate from 0 to 100."))
	return value


def check_title_is_free(company: str, title: str):
	name = f"{title} - {frappe.get_cached_value('Company', company, 'abbr')}"
	for doctype in (service.SALES_TEMPLATE, service.ITEM_TEMPLATE):
		if frappe.get_all(
			doctype, filters={"company": company}, or_filters={"title": title, "name": name}, limit=1
		):
			frappe.throw(
				_("A tax rate named {0} already exists. Use another name.").format(frappe.bold(title))
			)


def get_rate_account(company: str) -> str:
	saved = frappe.db.get_single_value(service.SETTINGS_DOCTYPE, TAX_ACCOUNT_FIELD)
	if saved and frappe.db.get_value("Account", saved, "company") == company:
		check_rate_account(saved, company)
		return saved

	account = (
		get_account_in_use(company)
		or get_or_create_account(company, {"account_name": TAX_ACCOUNT_NAME, "tax_rate": 0}).name
	)
	check_rate_account(account, company)
	frappe.db.set_single_value(service.SETTINGS_DOCTYPE, TAX_ACCOUNT_FIELD, account)
	frappe.clear_document_cache(service.SETTINGS_DOCTYPE, service.SETTINGS_DOCTYPE)
	return account


def get_account_in_use(company: str) -> str | None:
	store_template = frappe.db.get_single_value(service.SETTINGS_DOCTYPE, "default_tax_template")
	store_accounts = get_template_accounts(company, service.SALES_TEMPLATE, {"name": store_template or ""})
	if len(store_accounts) == 1:
		return store_accounts.pop()
	accounts = get_template_accounts(company, service.SALES_TEMPLATE, {}) | get_template_accounts(
		company, service.ITEM_TEMPLATE, {"title": ["!=", TAX_EXEMPT_TEMPLATE_TITLE]}
	)
	return accounts.pop() if len(accounts) == 1 else None


def get_template_accounts(company: str, doctype: str, filters: dict) -> set[str]:
	templates = frappe.get_all(doctype, filters={"company": company, "disabled": 0, **filters}, pluck="name")
	if not templates:
		return set()
	row_doctype, account_field = {
		service.SALES_TEMPLATE: ("Sales Taxes and Charges", "account_head"),
		service.ITEM_TEMPLATE: ("Item Tax Template Detail", "tax_type"),
	}[doctype]
	accounts = frappe.get_all(
		row_doctype, filters={"parenttype": doctype, "parent": ["in", templates]}, pluck=account_field
	)
	return {account for account in accounts if is_rate_account(account, company)}


def is_rate_account(account: str, company: str) -> bool:
	return bool(
		frappe.db.exists(
			"Account",
			{"name": account, "company": company, "account_type": "Tax", "is_group": 0, "disabled": 0},
		)
	) and not frappe.db.exists("Shipping Rule", {"account": account})


def check_rate_account(account: str, company: str):
	if not is_rate_account(account, company):
		frappe.throw(
			_(
				"Tax rates use the account {0}. It must be an active Tax account that no shipping rule uses."
			).format(frappe.bold(account))
		)
