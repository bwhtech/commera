"""Cash on delivery: which payment mode it is, and the store's charge for it."""

import frappe

from commera.gift_cards.accounting import find_parent_account

COD_PAYMENT_MODE = "COD"
# The leading space is historical and live orders carry it: strip before comparing, never remove it.
COD_CHARGE_DESCRIPTION = " Cash on Delivery Charges"
COD_CHARGE_ACCOUNT = "Cash on Delivery Charges"


def get_cod_configuration():
	settings = frappe.get_cached_doc("Commera Settings")
	return (
		settings.cod_charge_applicable_below,
		settings.cod_charge,
	)


def get_charge_account_head() -> str:
	account = frappe.get_cached_value("Commera Settings", "Commera Settings", "charge_account_head")
	if not account:
		frappe.throw(
			frappe._("Set a Charge Account Head in Commera Settings before adding charges to a cart.")
		)
	return account


def ensure_cod_charge_account(company: str) -> str | None:
	"""The company's own account for the COD charge, or None when its chart has no expense group."""
	account_name, suffix = COD_CHARGE_ACCOUNT, 1
	while account := frappe.db.get_value(
		"Account",
		{"company": company, "account_name": account_name},
		["name", "disabled", "is_group"],
		as_dict=True,
	):
		# ERPNext's shipping rule rewrites any tax row carrying the rule's account head, so a COD charge
		# sharing it comes out silently restated as the shipping amount.
		is_shipping_account = frappe.db.exists("Shipping Rule", {"account": account.name})
		if not (account.disabled or account.is_group or is_shipping_account):
			return account.name
		suffix += 1
		account_name = f"{COD_CHARGE_ACCOUNT} {suffix}"

	parent_account = find_parent_account(company, "Expense", ("Indirect Expenses",))
	if not parent_account:
		return None

	account = frappe.get_doc(
		{
			"doctype": "Account",
			"account_name": account_name,
			"company": company,
			"parent_account": parent_account,
			"account_type": "Chargeable",
			"root_type": "Expense",
			"is_group": 0,
		}
	)
	# ERPNext otherwise refuses an account that a group's parent company does not have.
	account.flags.ignore_root_company_validation = True
	# A store owner saves settings without rights to create accounts.
	return account.insert(ignore_permissions=True).name


def is_cod(payment_mode: str | None) -> bool:
	return (payment_mode or "").strip().casefold() == COD_PAYMENT_MODE.casefold()
