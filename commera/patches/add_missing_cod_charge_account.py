import frappe
from frappe.utils.data import flt

from commera.checkout.cod import ensure_cod_charge_account
from commera.platform.store_config import get_store_company

SETTINGS_DOCTYPE = "Commera Settings"


def execute():
	"""A store with a COD charge and no charge account refused every order that got the charge."""
	company = get_store_company()
	if (
		not company
		or not flt(frappe.db.get_single_value(SETTINGS_DOCTYPE, "cod_charge"))
		or frappe.db.get_single_value(SETTINGS_DOCTYPE, "charge_account_head")
	):
		return
	frappe.db.set_single_value(SETTINGS_DOCTYPE, "charge_account_head", ensure_cod_charge_account(company))
	frappe.clear_document_cache(SETTINGS_DOCTYPE, SETTINGS_DOCTYPE)
