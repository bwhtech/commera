"""Cash on delivery: which payment mode it is, and the store's charge for it."""

import frappe

COD_PAYMENT_MODE = "COD"
# The leading space is historical and live orders carry it: strip before comparing, never remove it.
COD_CHARGE_DESCRIPTION = " Cash on Delivery Charges"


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


def is_cod(payment_mode: str | None) -> bool:
	return (payment_mode or "").strip().casefold() == COD_PAYMENT_MODE.casefold()
