# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import frappe
from frappe.rate_limiter import rate_limit

from commera.api.admin.integrations import describe_integration, save_integration, test_integration
from commera.platform.validation import parse_json_arg
from commera.shipping.providers import OFFLINE_SETTINGS_DOCTYPE, get_provider_class, get_provider_doctypes

PROFILE_DOCTYPE = "Shipping Provider Profile"
PROFILE_SETTINGS_FIELDNAME = "provider_settings"
WEBHOOK_PATH = "/api/v2/method/commera.shipping.webhook.handle?provider={profile}"


def get_shipping_registry():
	return [
		get_shipping_entry(settings_doctype)
		for settings_doctype in get_provider_doctypes()
		if settings_doctype != OFFLINE_SETTINGS_DOCTYPE
	]


def get_shipping_entry(settings_doctype: str) -> dict:
	provider_class = get_provider_class(settings_doctype)
	label = provider_class.label or settings_doctype
	return {
		"kind": "shipping",
		"slug": frappe.scrub(label),
		"label": label,
		"blurb": provider_class.blurb,
		"settings_doctype": settings_doctype,
		"docs_url": provider_class.docs_url,
		"logo": provider_class.logo,
		"profile_doctype": PROFILE_DOCTYPE,
		"profile_settings_fieldname": PROFILE_SETTINGS_FIELDNAME,
		"webhook_path": WEBHOOK_PATH,
		"offers_connection_test": True,
	}


def get_shipping_integration(slug: str):
	for integration in get_shipping_registry():
		if integration["slug"] == slug:
			return integration

	frappe.throw(frappe._("Unknown shipping provider {0}").format(slug))


@frappe.whitelist()
@frappe.read_only()
def get_shipping_integrations():
	"""Every carrier the store can ship with, whether it is live, and the fields behind its dialog."""
	frappe.only_for("System Manager")

	return [describe_integration(integration) for integration in get_shipping_registry()]


@frappe.whitelist(methods=["POST"])
def save_shipping_integration(slug: str, enabled: int | str, values: dict | str | None = None):
	"""Save one carrier's credentials and turn it on or off. Returns the refreshed card."""
	frappe.only_for("System Manager")

	return save_integration(
		get_shipping_integration(slug),
		enabled,
		parse_json_arg(values, dict, frappe._("Shipping settings"), default={}),
	)


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=5, seconds=60)
def test_shipping_integration(slug: str, values: dict | str | None = None):
	"""Test the typed carrier credentials without saving them."""
	frappe.only_for("System Manager")

	return test_integration(
		get_shipping_integration(slug),
		parse_json_arg(values, dict, frappe._("Shipping settings"), default={}),
	)
