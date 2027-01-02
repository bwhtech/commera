"""The Mode of Payment each gateway and cash on delivery need for their Payment Entries to post."""

import frappe

from commera.checkout.cod import COD_PAYMENT_MODE
from commera.commera_payment_gateways.connectors import get_available_payment_modes
from commera.platform.compat import get_company_account


def create_payment_modes():
	"""Every gateway needs a Mode of Payment of the same name for its Payment Entries to post."""
	payment_modes = dict.fromkeys(get_available_payment_modes(), "Bank")
	payment_modes[COD_PAYMENT_MODE] = "Cash"
	account = get_payment_mode_account()
	for mode_of_payment, payment_type in payment_modes.items():
		add_payment_mode(mode_of_payment, payment_type, account=account)


def get_payment_mode_account() -> tuple[str | None, str | None]:
	company = get_shop_company()
	default_cash_account = company and get_company_account(company, "default_cash_account")
	return company, default_cash_account or None


def add_payment_mode(
	mode_of_payment: str,
	payment_type: str,
	*,
	account: tuple[str | None, str | None] | None = None,
):
	# ERPNext refuses a Payment Entry for a Mode of Payment with no account for the company.
	company, default_cash_account = get_payment_mode_account() if account is None else account

	if not frappe.db.exists("Mode of Payment", mode_of_payment):
		accounts = (
			[{"company": company, "default_account": default_cash_account}]
			if company and default_cash_account
			else []
		)
		savepoint = "commera_add_payment_mode"
		frappe.db.savepoint(savepoint)
		try:
			# Setup and gateway-enable paths run for System Managers who may lack Accounting create rights.
			frappe.get_doc(
				{
					"doctype": "Mode of Payment",
					"mode_of_payment": mode_of_payment,
					"enabled": True,
					"type": payment_type,
					"accounts": accounts,
				}
			).insert(ignore_permissions=True)
			return
		except frappe.DuplicateEntryError:
			frappe.db.rollback(save_point=savepoint)
			frappe.clear_last_message()

	if not company or not default_cash_account:
		return

	if frappe.db.exists(
		"Mode of Payment Account",
		{"parent": mode_of_payment, "parenttype": "Mode of Payment", "company": company},
	):
		return

	payment_mode = frappe.get_doc("Mode of Payment", mode_of_payment, for_update=True)
	if any(row.company == company for row in payment_mode.accounts):
		return
	payment_mode.append("accounts", {"company": company, "default_account": default_cash_account})
	payment_mode.save(ignore_permissions=True)


def get_shop_company() -> str | None:
	return frappe.db.get_single_value("Commera Settings", "company") or frappe.get_cached_value(
		"Global Defaults", "Global Defaults", "default_company"
	)
