import frappe

from commera.gift_cards.accounting import SETTINGS_DOCTYPE, ensure_gift_card_accounting_if_enabled
from commera.store_config import get_store_company
from commera.storefront_cache import bump_catalog_and_prices
from commera.taxes.service import get_base_tax_row, set_base_row


def execute():
	"""Product settings let a merchant give a gift card a tax rate, which taxed shoppers twice."""
	ensure_gift_card_accounting_if_enabled()
	company = get_store_company()
	template = frappe.db.get_single_value(SETTINGS_DOCTYPE, "tax_exempt_item_tax_template")
	if not company or not template:
		return

	changed = False
	for name in frappe.get_all("Item", filters={"commera_is_gift_card": 1}, pluck="name"):
		item = frappe.get_doc("Item", name)
		base = get_base_tax_row(item.taxes, company)
		if base and base.item_tax_template == template:
			continue
		set_base_row(item, base, template)
		# Only the tax row changes, so an old item that no longer passes validation is still fixed.
		item.update_child_table("taxes")
		frappe.clear_document_cache("Item", name)
		changed = True
	if changed:
		bump_catalog_and_prices()
