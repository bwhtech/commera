# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt


import frappe
from frappe.utils.data import cint, cstr

from commera.api.admin.docfields import get_editable_docfields
from commera.api.admin.settings import coerce_field_value
from commera.api.admin.shipping_rates import (
	delete_rule_row,
	get_rule_rows,
	get_store_rule_name,
	remove_option_bands,
	save_rule_row,
)
from commera.platform.store_config import get_store_currency
from commera.shipping.providers import find_offline_profile, get_enabled_profiles, is_offline_provider

SERVICE_DOCTYPE = "Shipping Service"

ONE_COURIER = "One courier"

OPTION_FIELDS = (
	"name",
	"title",
	"description",
	"enabled",
	"courier_choice",
	"delivery_time",
	"provider",
	"service_code",
	"carrier",
	"markup_percent",
	"handling_fee",
	"backup_charge",
)


def build_options() -> list[dict]:
	return [
		{**option, "is_live": not is_offline_provider(option.provider)}
		for option in frappe.get_all(
			SERVICE_DOCTYPE, fields=list(OPTION_FIELDS), order_by="enabled desc, title asc"
		)
	]


def build_screen() -> dict:
	frappe.has_permission(SERVICE_DOCTYPE, ptype="read", throw=True)

	return {
		"options": build_options(),
		"rule_rows": get_rule_rows(get_store_rule_name()),
		"providers": get_enabled_profiles(),
		"offline_provider": find_offline_profile(),
		"currency": get_store_currency(),
		"country": frappe.db.get_single_value("System Settings", "country"),
	}


def get_editable_docfield_map() -> dict:
	"""The docfields this screen renders, keyed by fieldname — the only ones a save may write."""
	return {
		docfield.fieldname: docfield for _group_label, docfield in get_editable_docfields(SERVICE_DOCTYPE)
	}


@frappe.whitelist()
@frappe.read_only()
def get_delivery_options() -> dict:
	frappe.only_for("System Manager")

	return build_screen()


@frappe.whitelist(methods=["POST"])
def save_delivery_option(name: str | None = None, values: dict | str | None = None) -> dict:
	"""Create a delivery option, or edit one; a blank `name` creates. Returns the refreshed screen.
	The title is fixed on edit: Sales Order.custom_delivery_option stores the title string, not a link."""
	frappe.only_for("System Manager")
	frappe.has_permission(SERVICE_DOCTYPE, ptype="write", throw=True)

	values = frappe.parse_json(values) if values else {}
	docfield_by_fieldname = get_editable_docfield_map()

	unknown_fieldnames = set(values) - set(docfield_by_fieldname)
	if unknown_fieldnames:
		frappe.throw(
			frappe._("{0} has no field {1}").format(SERVICE_DOCTYPE, ", ".join(sorted(unknown_fieldnames)))
		)

	if name:
		option = frappe.get_doc(SERVICE_DOCTYPE, cstr(name))
		if "title" in values and cstr(values["title"]) != option.title:
			frappe.throw(
				frappe._(
					"{0} cannot be renamed because its name is stored on every order already placed with it. "
					"Create a new delivery option instead."
				).format(frappe.bold(option.title))
			)
	else:
		option = frappe.new_doc(SERVICE_DOCTYPE)

	for fieldname, value in values.items():
		option.set(fieldname, coerce_field_value(docfield_by_fieldname[fieldname].fieldtype, value))

	if option.courier_choice != ONE_COURIER:
		option.service_code = None
	option.save()

	return build_screen()


@frappe.whitelist(methods=["POST"])
def toggle_delivery_option(name: str, enabled: int | str) -> dict:
	"""Offer a delivery option at checkout, or stop offering it. Returns the refreshed screen."""
	frappe.only_for("System Manager")
	frappe.has_permission(SERVICE_DOCTYPE, ptype="write", throw=True)

	# Saved as a Document, never db_set: on_update is what clears the cached list checkout quotes from,
	# and a disabled option keeps being offered without it.
	option = frappe.get_doc(SERVICE_DOCTYPE, cstr(name))
	option.enabled = cint(enabled)
	option.save()

	return build_screen()


@frappe.whitelist(methods=["POST"])
def delete_delivery_option(name: str) -> dict:
	frappe.only_for("System Manager")
	frappe.has_permission(SERVICE_DOCTYPE, ptype="delete", throw=True)

	remove_option_bands(cstr(name))
	frappe.delete_doc(SERVICE_DOCTYPE, cstr(name))
	return build_screen()


@frappe.whitelist(methods=["POST"])
def save_shipping_rule_row(name: str | None = None, values: dict | str | None = None) -> dict:
	frappe.only_for("System Manager")

	save_rule_row(cstr(name) or None, frappe.parse_json(values) if values else {})
	return build_screen()


@frappe.whitelist(methods=["POST"])
def delete_shipping_rule_row(name: str) -> dict:
	frappe.only_for("System Manager")

	delete_rule_row(cstr(name))
	return build_screen()


@frappe.whitelist()
@frappe.read_only()
def preview_delivery(country: str, subtotal: float, weight: float = 0) -> list[dict]:
	"""Price local services with checkout's saved bands, without sending a test address to a carrier."""
	from math import isfinite

	from frappe import _

	from commera.shipping.coverage import ships_to
	from commera.shipping.pricing import (
		get_band_value,
		get_covering_band,
		get_enabled_services,
		get_rule_bands,
		get_shipping_rule,
		price_row,
	)

	frappe.has_permission(SERVICE_DOCTYPE, ptype="read", throw=True)
	if not all(isfinite(value) and value >= 0 for value in (subtotal, weight)):
		frappe.throw(_("Enter a non-negative subtotal and weight."))
	country = frappe.db.get_value("Country", country.strip(), "name")
	if not country:
		frappe.throw(_("Choose a valid country."))

	rule = get_shipping_rule(get_store_rule_name())
	if rule and not ships_to(rule.name, country):
		return []

	cart = {"base_net_total": subtotal, "weight": weight, "conversion_rate": 1.0}
	bands = get_rule_bands(rule)
	value = get_band_value(rule, cart)
	results = []
	for service in get_enabled_services():
		if not is_offline_provider(service.get("provider")):
			continue
		band = get_covering_band(bands.get(service["name"]), value)
		row = price_row(service, None, cart, band)
		if row:
			results.append(row)
	return results
