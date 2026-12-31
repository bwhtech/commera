import frappe

from commera.gift_cards.accounting import (
	GIFT_CARD_GST_TREATMENT,
	SETTINGS_DOCTYPE,
	ensure_gift_card_accounting_if_enabled,
)
from commera.platform.store_config import get_store_company
from commera.storefront.cache import bump_catalog_and_prices
from commera.taxes.regional import india
from commera.taxes.service import get_base_tax_row, set_base_row


def execute():
	"""Product settings let a merchant give a gift card a tax rate, which taxed shoppers twice."""
	ensure_gift_card_accounting_if_enabled()
	company = get_store_company()
	template = frappe.db.get_single_value(SETTINGS_DOCTYPE, "tax_exempt_item_tax_template")
	if not company or not template:
		return
	template = use_non_gst_template(company, template)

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


def use_non_gst_template(company: str, template: str) -> str:
	"""Commera used to pick the nil-rated template, but a gift card sale is not a supply under GST."""
	non_gst = india.get_untaxed_template(company, GIFT_CARD_GST_TREATMENT)
	if not non_gst or frappe.db.get_value("Item Tax Template", template, "gst_treatment") != "Nil-Rated":
		return template
	frappe.db.set_single_value(SETTINGS_DOCTYPE, "tax_exempt_item_tax_template", non_gst)
	frappe.clear_document_cache(SETTINGS_DOCTYPE, SETTINGS_DOCTYPE)
	return non_gst
