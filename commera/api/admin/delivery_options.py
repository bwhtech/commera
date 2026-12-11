# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt


import frappe
from frappe.utils.data import cint, cstr

from commera.api.admin.docfields import get_editable_docfields
from commera.api.admin.settings import coerce_field_value
from commera.api.admin.shipping_rates import (
	get_bands_by_option,
	get_store_rule_name,
	remove_option_bands,
	save_option_bands,
)
from commera.shipping.pricing import LIVE_PRICE
from commera.shipping.providers import get_enabled_profiles
from commera.utils import get_store_currency

SERVICE_DOCTYPE = "Shipping Service"

FLAT_PRICE = "Flat"
ONE_COURIER = "One courier"

OPTION_FIELDS = (
	"name",
	"title",
	"description",
	"enabled",
	"price_type",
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
	"""Every delivery option the store has, each with the price steps it charges: the ones checkout offers first."""
	bands_by_option = get_bands_by_option(get_store_rule_name())
	return [
		{**option, "price_steps": bands_by_option.get(option.name, [])}
		for option in frappe.get_all(
			SERVICE_DOCTYPE, fields=list(OPTION_FIELDS), order_by="enabled desc, title asc"
		)
	]


def build_screen() -> dict:
	"""Everything the Delivery Options screen renders, in one read."""
	frappe.has_permission(SERVICE_DOCTYPE, ptype="read", throw=True)

	return {
		"options": build_options(),
		"providers": get_enabled_profiles(),
		"currency": get_store_currency(),
	}


def get_editable_docfield_map() -> dict:
	"""The docfields this screen renders, keyed by fieldname — the only ones a save may write."""
	return {
		docfield.fieldname: docfield for _group_label, docfield in get_editable_docfields(SERVICE_DOCTYPE)
	}


def get_price_steps(option, price_steps) -> list[dict] | None:
	if option.price_type == LIVE_PRICE:
		return []
	if price_steps is None:
		return None

	steps = frappe.parse_json(price_steps) or []
	if not steps:
		frappe.throw(frappe._("Set what {0} costs the shopper.").format(frappe.bold(option.title)))
	if option.price_type == FLAT_PRICE:
		return [{**steps[0], "from_value": 0}]
	return steps


@frappe.whitelist()
def get_delivery_options() -> dict:
	"""The delivery options with their price steps, and the carriers a live-priced option can ask."""
	frappe.only_for("System Manager")

	return build_screen()


@frappe.whitelist(methods=["POST"])
def save_delivery_option(
	name: str | None = None, values: dict | str | None = None, price_steps: list | str | None = None
) -> dict:
	"""Create a delivery option, or edit one; a blank `name` creates. Returns the refreshed screen.
	The title is fixed on edit: Sales Order.custom_delivery_option stores the title string, not a link.
	`price_steps` replaces the option's bands on the store rule; a Live option keeps none."""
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

	if option.price_type != LIVE_PRICE:
		option.provider = None
	if not option.provider or option.courier_choice != ONE_COURIER:
		option.service_code = None

	steps = get_price_steps(option, price_steps)
	option.save()

	if steps == []:
		remove_option_bands(option.name)
	elif steps:
		save_option_bands(option.name, steps)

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
	"""Remove a delivery option and its price steps. Returns the refreshed screen."""
	frappe.only_for("System Manager")
	frappe.has_permission(SERVICE_DOCTYPE, ptype="delete", throw=True)

	remove_option_bands(cstr(name))
	frappe.delete_doc(SERVICE_DOCTYPE, cstr(name))
	return build_screen()
