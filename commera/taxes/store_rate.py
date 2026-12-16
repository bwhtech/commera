"""Create a simple store rate using ERPNext's sales template and tax ledger."""

import math

import frappe
from frappe import _

from commera.taxes.regional import india
from commera.utils import get_store_company

SALES_TEMPLATE = "Sales Taxes and Charges Template"


def get_rate_setup(company: str | None) -> dict | None:
	if not company or india.is_gst_registered(company):
		return None
	if not (
		frappe.has_permission("Commera Settings", "write")
		and frappe.has_permission(SALES_TEMPLATE, "create")
		and frappe.has_permission("Account", "read")
	):
		return None

	accounts = frappe.get_list(
		"Account",
		filters={"company": company, "account_type": "Tax", "root_type": "Liability", "disabled": 0},
		fields=["name", "is_group"],
		order_by="name",
		limit=0,
	)
	ledgers = [row.name for row in accounts if not row.is_group]
	groups = [row.name for row in accounts if row.is_group]
	if not ledgers and not frappe.has_permission("Account", "create"):
		return None
	if not ledgers and not groups:
		return None
	return {
		"accounts": ledgers,
		"parent_accounts": [] if ledgers else groups,
		"new_account_name": _("Sales tax payable"),
	}


def create_template(title: str, rate: float, account: str, parent_account: str) -> str:
	company = get_store_company()
	setup = get_rate_setup(company)
	if not setup:
		frappe.throw(_("You cannot create a store tax rate for this company."), frappe.PermissionError)

	title = title.strip()
	if not title or len(title) > 80:
		frappe.throw(_("Enter a tax name of up to 80 characters."))
	if not math.isfinite(rate) or not 0 < rate <= 100 or round(rate, 3) != rate:
		frappe.throw(_("Enter a rate above 0 and up to 100 with at most three decimal places."))
	if frappe.db.exists(SALES_TEMPLATE, {"title": title, "company": company}):
		frappe.throw(_("A tax template with this name already exists. Choose another name."))

	if parent_account and not account and parent_account in setup["parent_accounts"]:
		account = (
			frappe.get_doc(
				{
					"doctype": "Account",
					"company": company,
					"account_type": "Tax",
					"account_name": setup["new_account_name"],
					"parent_account": parent_account,
				}
			)
			.insert()
			.name
		)
	elif parent_account or account not in setup["accounts"]:
		frappe.throw(_("Choose an active sales tax account for this company."))

	template = frappe.get_doc(
		{
			"doctype": SALES_TEMPLATE,
			"title": title,
			"company": company,
			"is_default": 0,
			"taxes": [
				{
					"charge_type": "On Net Total",
					"account_head": account,
					"description": title,
					"rate": rate,
				}
			],
		}
	)
	return template.insert().name
