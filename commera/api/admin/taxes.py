# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

"""Settings → Taxes and the product tax pickers. Store settings use Commera Settings permissions.
GST registration changes also require ERPNext permissions."""

import frappe
from frappe import _

from commera.platform.store_config import get_store_company
from commera.taxes import rates, service
from commera.taxes.regional import india

SETTINGS_DOCTYPE = "Commera Settings"


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_tax_settings() -> dict:
	frappe.has_permission(SETTINGS_DOCTYPE, ptype="read", throw=True)
	return service.get_tax_settings()


@frappe.whitelist(methods=["POST"])
def save_tax_settings(
	taxes_enabled: int | bool | None = None,
	default_tax_template: str | None = None,
	default_item_tax_template: str | None = None,
	prices_include_tax: str | None = None,
	invoice_format: str | None = None,
	gst_status: str | None = None,
	gstin: str | None = None,
	company_address: str | None = None,
	gst_address: dict | str | None = None,
) -> dict:
	"""Only the arguments sent change. An empty string clears a store setting."""
	frappe.has_permission(SETTINGS_DOCTYPE, ptype="write", throw=True)
	values = {
		key: value
		for key, value in {
			"taxes_enabled": taxes_enabled,
			"default_tax_template": default_tax_template,
			"default_item_tax_template": default_item_tax_template,
			"prices_include_tax": prices_include_tax,
			"invoice_format": invoice_format,
			"gst_status": gst_status,
			"gstin": gstin,
			"company_address": company_address,
			"gst_address": frappe.parse_json(gst_address),
		}.items()
		if value is not None
	}
	return service.save_tax_settings(values)


@frappe.whitelist(methods=["POST"])
def add_tax_rate(title: str, rate: float | str) -> dict:
	frappe.has_permission(SETTINGS_DOCTYPE, ptype="write", throw=True)
	company = get_store_company()
	if not company:
		frappe.throw(_("Set a business in General settings first."))
	rates.add_tax_rate(company, title, rate)
	service.bump_tax_caches()
	return service.get_tax_settings()


@frappe.whitelist(methods=["POST"])
def save_company_gst_address(
	address_line1: str, city: str, state: str, pincode: str, gstin: str | None = None
) -> dict:
	frappe.has_permission(SETTINGS_DOCTYPE, ptype="write", throw=True)
	company = get_store_company()
	if not company:
		frappe.throw(_("Set a business in General settings first."))
	values = {
		"address_line1": address_line1,
		"city": city,
		"state": state,
		"pincode": pincode,
		"gstin": gstin,
	}
	india.save_company_address(company, values)
	service.bump_tax_caches()
	return service.get_tax_settings()


@frappe.whitelist(methods=["POST"])
def look_up_store_gstin(gstin: str) -> dict:
	india.check_registration_permission(get_store_company())
	return india.get_gstin_profile(gstin)


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_product_tax_options(hint: str | None = None) -> dict:
	frappe.has_permission("Item", ptype="read", throw=True)
	return service.get_product_tax_options(hint)


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def search_hsn_codes(query: str = "", hint: str | None = None) -> dict:
	frappe.has_permission("Item", ptype="read", throw=True)
	return india.search_hsn_codes(query=query, hint=hint)
