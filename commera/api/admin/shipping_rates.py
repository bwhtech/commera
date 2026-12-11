# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

"""The store's Shipping Rule, which holds every delivery option's price steps as its bands."""

import frappe
from frappe import _
from frappe.utils.data import flt, get_currency_precision

from commera.api.admin.settings import coerce_field_value, write_settings_fields

RULE_DOCTYPE = "Shipping Rule"
BAND_DOCTYPE = "Shipping Rule Condition"
SETTINGS_DOCTYPE = "Commera Settings"

RULE_TYPE = "Selling"
CALCULATE_BASED_ON = "Net Total"

BAND_FIELDS = ("shipping_service", "from_value", "to_value", "shipping_amount", "free_shipping")
SERVICE_DOCTYPE = "Shipping Service"
BAND_INPUT_FIELDS = ("from_value", "to_value", "shipping_amount", "free_shipping")

FREIGHT_ACCOUNT_NAME = "Freight and Forwarding Charges"


def get_store_company() -> str | None:
	return frappe.db.get_single_value(SETTINGS_DOCTYPE, "company")


def get_store_rule_name() -> str | None:
	return frappe.db.get_single_value(SETTINGS_DOCTYPE, "shipping_rule") or None


def get_rule_rows(rule_name: str | None) -> list[dict]:
	if not rule_name:
		return []

	return frappe.get_all(
		BAND_DOCTYPE,
		filters={"parenttype": RULE_DOCTYPE, "parent": rule_name, "shipping_service": ["is", "set"]},
		fields=["name", *BAND_FIELDS],
		order_by="shipping_service asc, from_value asc",
	)


def get_freight_account(company: str) -> str | None:
	return frappe.db.get_value(
		"Account", {"account_name": FREIGHT_ACCOUNT_NAME, "company": company, "is_group": 0}, "name"
	)


def get_cost_center(company: str) -> str | None:
	return frappe.get_cached_value("Company", company, "cost_center") or frappe.db.get_value(
		"Cost Center", {"company": company, "is_group": 0}, "name"
	)


def new_store_rule(label: str):
	"""An unsaved selling rule on the store's company, posting to its freight account."""
	company = get_store_company()
	if not company:
		frappe.throw(_("Set the company in Settings → General before adding shipping prices."))

	account = get_freight_account(company)
	if not account:
		frappe.throw(
			_("{0} has no {1} account for shipping charges to post to.").format(
				frappe.bold(company), frappe.bold(FREIGHT_ACCOUNT_NAME)
			)
		)

	rule = frappe.new_doc(RULE_DOCTYPE)
	rule.update(
		{
			"label": label if not frappe.db.exists(RULE_DOCTYPE, label) else f"{label} - {company}",
			"shipping_rule_type": RULE_TYPE,
			"calculate_based_on": CALCULATE_BASED_ON,
			"company": company,
			"account": account,
			"cost_center": get_cost_center(company),
		}
	)
	return rule


def get_or_new_store_rule():
	rule_name = get_store_rule_name()
	if not rule_name:
		return new_store_rule(_("Delivery options"))

	rule = frappe.get_doc(RULE_DOCTYPE, rule_name)
	if rule.calculate_based_on != CALCULATE_BASED_ON:
		frappe.throw(
			_(
				"The store's shipping rule {0} charges by {1}, so order-value price steps cannot be added to it."
			).format(frappe.bold(rule.label), _(rule.calculate_based_on))
		)
	return rule


def parse_band(band: dict, shipping_service: str | None) -> dict:
	meta = frappe.get_meta(BAND_DOCTYPE)
	values = {
		fieldname: coerce_field_value(meta.get_field(fieldname).fieldtype, band.get(fieldname) or 0)
		for fieldname in BAND_INPUT_FIELDS
	}
	if values["from_value"] < 0:
		frappe.throw(_("A price step cannot start below zero."))
	if values["shipping_amount"] < 0:
		frappe.throw(_("A price step cannot charge less than zero."))
	# ERPNext applies the store rule as a tax row when no option is chosen, and that path ignores
	# free_shipping: a free band must carry no amount or the fallback bills it anyway.
	if values["free_shipping"]:
		values["shipping_amount"] = 0

	values["shipping_service"] = shipping_service
	return values


def build_bands(steps: list[dict], shipping_service: str) -> list[dict]:
	"""Each step runs from its own order total up to just below the next step's, so a step's From is inclusive."""
	bands = sorted(
		(parse_band(step, shipping_service) for step in steps), key=lambda band: band["from_value"]
	)
	from_values = [band["from_value"] for band in bands]
	if len(set(from_values)) != len(from_values):
		frappe.throw(_("Two price steps start at the same order total."))

	smallest_unit = 10 ** -(get_currency_precision() or 2)
	for band, next_band in zip(bands, [*bands[1:], None], strict=True):
		band["to_value"] = flt(next_band["from_value"] - smallest_unit) if next_band else 0
	return bands


def get_other_bands(rule, shipping_service: str) -> list:
	return [band for band in rule.conditions if band.shipping_service != shipping_service]


def rebuild_service_bands(rule, steps_by_service: dict[str, list[dict]]):
	"""Replace the named services' bands, so each step again ends just below the next one."""
	rule.set(
		"conditions", [band for band in rule.conditions if band.shipping_service not in steps_by_service]
	)
	for shipping_service, steps in steps_by_service.items():
		for band in build_bands(steps, shipping_service):
			rule.append("conditions", band)


def save_store_rule(rule):
	rule.save()
	if rule.name != get_store_rule_name():
		write_settings_fields(("shipping_rule",), {"shipping_rule": rule.name})


def get_service_steps(rule, shipping_service: str, skip_row: str | None = None) -> list[dict]:
	return [
		band.as_dict()
		for band in rule.conditions
		if band.shipping_service == shipping_service and band.name != skip_row
	]


def find_rule_row(rule, name: str):
	for band in rule.conditions:
		if band.name == name and band.shipping_service:
			return band
	frappe.throw(
		_("This shipping rule row no longer exists. Reload and try again."), frappe.DoesNotExistError
	)


def save_rule_row(name: str | None, values: dict):
	"""Add a row to the store rule, or change one; a blank `name` adds. The row's From is inclusive."""
	shipping_service = values.get("shipping_service")
	if not shipping_service or not frappe.db.exists(SERVICE_DOCTYPE, shipping_service):
		frappe.throw(_("Pick the service this row prices."))

	rule = get_or_new_store_rule()
	frappe.has_permission(RULE_DOCTYPE, ptype="create" if rule.is_new() else "write", doc=rule, throw=True)

	previous_service = find_rule_row(rule, name).shipping_service if name else shipping_service
	shipping_amount = flt(values.get("shipping_amount"))
	step = {
		"from_value": values.get("from_value"),
		"shipping_amount": shipping_amount,
		"free_shipping": 0 if shipping_amount > 0 else 1,
	}

	steps_by_service = {previous_service: get_service_steps(rule, previous_service, skip_row=name)}
	steps_by_service.setdefault(shipping_service, get_service_steps(rule, shipping_service, skip_row=name))
	steps_by_service[shipping_service].append(step)

	rebuild_service_bands(rule, steps_by_service)
	save_store_rule(rule)


def delete_rule_row(name: str):
	rule_name = get_store_rule_name()
	if not rule_name:
		frappe.throw(
			_("This shipping rule row no longer exists. Reload and try again."), frappe.DoesNotExistError
		)

	rule = frappe.get_doc(RULE_DOCTYPE, rule_name)
	frappe.has_permission(RULE_DOCTYPE, ptype="write", doc=rule, throw=True)
	shipping_service = find_rule_row(rule, name).shipping_service
	rebuild_service_bands(rule, {shipping_service: get_service_steps(rule, shipping_service, skip_row=name)})
	rule.save()


def remove_option_bands(shipping_service: str):
	rule_name = get_store_rule_name()
	if not rule_name or not frappe.db.exists(
		BAND_DOCTYPE, {"parenttype": RULE_DOCTYPE, "parent": rule_name, "shipping_service": shipping_service}
	):
		return

	rule = frappe.get_doc(RULE_DOCTYPE, rule_name)
	frappe.has_permission(RULE_DOCTYPE, ptype="write", doc=rule, throw=True)
	rule.set("conditions", get_other_bands(rule, shipping_service))
	rule.save()
