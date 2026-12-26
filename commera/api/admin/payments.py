# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

from functools import partial
from urllib.parse import quote

import frappe
from frappe.rate_limiter import rate_limit
from frappe.utils import get_url

from commera.api.admin.integrations import describe_integration, save_integration, test_integration
from commera.commera_payment_gateways.connectors import get_connector_class, get_connector_doctypes
from commera.commera_payment_gateways.readiness import get_gateway_activity, get_mpesa_readiness
from commera.hosting import require_store_owner_permission
from commera.migrate import add_payment_mode

PROFILE_DOCTYPE = "Payment Gateway Profile"
PROFILE_SETTINGS_FIELDNAME = "gateway_settings"
WEBHOOK_PATH = "/api/method/commera.commera_payment_gateways.api.handle_webhook?gateway={profile}"
CONFIRMATION_PATH = "/account/orders/confirmation"
CHECKOUT_PATH = "/cart/checkout"
RETURN_PATHS = {
	"success_url": CONFIRMATION_PATH,
	"authorised_url": CONFIRMATION_PATH,
	"failure_url": CHECKOUT_PATH,
	"declined_url": CHECKOUT_PATH,
	"cancelled_url": CHECKOUT_PATH,
}
GATEWAY_EXTRAS = {
	"Mpesa Gateway Settings": {
		"verified_fields": ("consumer_key", "consumer_secret", "test_mode"),
		"readiness": get_mpesa_readiness,
	},
}


def add_gateway_payment_mode(integration):
	"""ERPNext refuses to post a Payment Entry for a gateway with no matching Mode of Payment."""
	add_payment_mode(integration["label"], "Bank")


def add_gateway_setup(integration):
	add_gateway_payment_mode(integration)
	add_return_urls(integration["settings_doctype"], integration["label"])


def get_return_urls(settings_doctype: str, label: str | None = None) -> dict:
	meta = frappe.get_meta(settings_doctype)
	defaults = {
		fieldname: get_url(path) for fieldname, path in RETURN_PATHS.items() if meta.has_field(fieldname)
	}
	if label and meta.has_field("callback_url"):
		defaults["callback_url"] = get_url(WEBHOOK_PATH.format(profile=quote(label, safe="")))
	return defaults


def add_return_urls(settings_doctype: str, label: str | None = None):
	settings = frappe.get_single(settings_doctype)
	updates = {
		fieldname: url
		for fieldname, url in get_return_urls(settings_doctype, label).items()
		if not settings.get(fieldname)
	}
	meta = frappe.get_meta(settings_doctype)
	# Gateways that send their callback URL per request need a secret ready without manual webhook setup.
	if (
		meta.has_field("callback_url")
		and meta.has_field("webhook_secret")
		and not settings.get_password("webhook_secret", raise_exception=False)
	):
		updates["webhook_secret"] = frappe.generate_hash(length=32)

	if not updates:
		return

	settings.update(updates)
	settings.save()


def get_payment_registry():
	return [get_payment_entry(settings_doctype) for settings_doctype in get_connector_doctypes()]


def get_payment_entry(settings_doctype: str) -> dict:
	connector = get_connector_class(settings_doctype)
	label = connector.label or settings_doctype
	try:
		has_callback_url = bool(frappe.get_meta(settings_doctype).has_field("callback_url"))
	except frappe.DoesNotExistError:
		has_callback_url = False
	return {
		"kind": "payment",
		"slug": frappe.scrub(label),
		"label": label,
		"blurb": connector.description,
		"settings_doctype": settings_doctype,
		"docs_url": connector.docs_url,
		"logo": connector.logo,
		"profile_doctype": PROFILE_DOCTYPE,
		"profile_settings_fieldname": PROFILE_SETTINGS_FIELDNAME,
		"webhook_path": None if has_callback_url else WEBHOOK_PATH,
		"on_enable": add_gateway_setup,
		"field_defaults": partial(get_return_urls, label=label),
		"activity": partial(get_gateway_activity, label),
		"offers_connection_test": True,
		**GATEWAY_EXTRAS.get(settings_doctype, {}),
	}


def get_payment_integration(slug: str):
	for integration in get_payment_registry():
		if integration["slug"] == slug:
			return integration

	frappe.throw(frappe._("Unknown payment gateway {0}").format(slug))


@frappe.whitelist()
def get_payment_integrations():
	"""Every gateway the store can offer, whether it is live, and the fields behind its dialog."""
	require_store_owner_permission()

	return [describe_integration(integration) for integration in get_payment_registry()]


@frappe.whitelist(methods=["POST"])
def save_payment_integration(slug: str, enabled: int | str, values: dict | str | None = None):
	"""Save one gateway's credentials and turn it on or off. Returns the refreshed card."""
	require_store_owner_permission()

	return save_integration(
		get_payment_integration(slug), enabled, frappe.parse_json(values) if values else {}
	)


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=5, seconds=60)
def test_payment_integration(slug: str, values: dict | str | None = None):
	"""Test the typed keys with the gateway without saving them."""
	require_store_owner_permission()

	return test_integration(get_payment_integration(slug), frappe.parse_json(values) if values else {})
