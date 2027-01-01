# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

"""Provider-agnostic engine behind every integration screen on the dashboard."""

import frappe
from bwh_payments_core.connectors import GatewayUnavailableError
from frappe import _
from frappe.model.base_document import get_controller
from frappe.utils import get_url
from frappe.utils.data import cint, cstr

from commera.api.admin.docfields import get_linked_doctypes, search_link_options
from commera.api.admin.settings import coerce_field_value
from commera.platform import telemetry
from commera.plugins.providers import get_doctype_app

# Fieldtypes the generic renderer cannot express as a single input.
SKIPPED_FIELDTYPES = frozenset({"Section Break", "Column Break", "Tab Break", "HTML", "Button", "Table"})

# The card's own toggle owns this field; offering it in a group would render two fighting controls.
ENABLED_FIELDNAME = "enabled"

# A provider can be saved without this field while it is off, but not turned on.
REQUIRED_WHEN_ENABLED = "eval:doc.enabled"

# Neutral on purpose: "Credentials" put Razorpay's Test Mode switch under a heading promising API keys.
DEFAULT_GROUP_LABEL = "General"


def is_available(integration) -> bool:
	"""Whether the provider's app is installed on this site."""
	return bool(frappe.db.exists("DocType", integration["settings_doctype"]))


def get_editable_docfields(settings_doctype):
	"""Every docfield a store owner may fill in, in Desk layout order, tagged with its group label."""
	docfields = []
	group_label = DEFAULT_GROUP_LABEL

	for docfield in frappe.get_meta(settings_doctype).fields:
		if docfield.fieldtype == "Section Break":
			group_label = docfield.label or DEFAULT_GROUP_LABEL
			continue
		if docfield.fieldtype in SKIPPED_FIELDTYPES:
			continue
		if docfield.hidden or docfield.read_only or docfield.fieldname == ENABLED_FIELDNAME:
			continue

		docfields.append((group_label, docfield))

	return docfields


def build_field_groups(settings_doctype, settings, defaults=None):
	"""The settings Single rendered as groups of fields, one group per Section Break."""
	defaults = defaults or {}
	groups = []
	group_by_label = {}

	for group_label, docfield in get_editable_docfields(settings_doctype):
		group = group_by_label.get(group_label)
		if group is None:
			group = {"label": group_label, "fields": []}
			group_by_label[group_label] = group
			groups.append(group)

		group["fields"].append(build_field(docfield, settings, defaults.get(docfield.fieldname)))

	return groups


def build_field(docfield, settings, default=None):
	"""One docfield as the dashboard sees it. A secret reports whether it is stored, never what it is."""
	stored_value = settings.get(docfield.fieldname)
	is_secret = docfield.fieldtype == "Password"
	if is_secret:
		shown_value = None
	elif stored_value in (None, "") and default:
		shown_value = default
	else:
		shown_value = stored_value

	return {
		"fieldname": docfield.fieldname,
		"label": docfield.label,
		"fieldtype": docfield.fieldtype,
		"options": docfield.options,
		"description": docfield.description,
		"required": is_required(docfield),
		"value": shown_value,
		"is_secret": is_secret,
		"is_set": stored_value not in (None, ""),
	}


def is_required(docfield) -> bool:
	return bool(docfield.reqd) or docfield.mandatory_depends_on == REQUIRED_WHEN_ENABLED


def get_missing_fields(settings_doctype, settings):
	"""Required fieldnames still blank on the settings Single."""
	return [
		docfield.fieldname
		for _group_label, docfield in get_editable_docfields(settings_doctype)
		if is_required(docfield) and settings.get(docfield.fieldname) in (None, "")
	]


def get_webhook_url(integration):
	webhook_path = integration.get("webhook_path")
	if not webhook_path:
		return None

	return get_url(webhook_path.format(profile=integration["label"]))


def is_profile_enabled(integration) -> bool:
	profile_doctype = integration["profile_doctype"]
	if not frappe.db.exists("DocType", profile_doctype):
		return False

	return bool(frappe.db.get_value(profile_doctype, integration["label"], ENABLED_FIELDNAME))


def get_field_defaults(integration) -> dict:
	get_defaults = integration.get("field_defaults")
	return get_defaults(integration["settings_doctype"]) if get_defaults else {}


def can_test_connection(integration) -> bool:
	"""Only registries with a test route offer it: Shiprocket's login resets the site-wide token."""
	return bool(integration.get("offers_connection_test")) and hasattr(
		get_controller(integration["settings_doctype"]), "test_connection"
	)


def describe_integration(integration):
	"""One integration card: what it is, whether it is live, and the fields behind its dialog."""
	settings_doctype = integration["settings_doctype"]
	description = {
		"kind": integration["kind"],
		"slug": integration["slug"],
		"label": integration["label"],
		"blurb": integration.get("blurb"),
		"settings_doctype": settings_doctype,
		"available": is_available(integration),
		"enabled": False,
		"configured": False,
		"missing": [],
		"webhook_url": None,
		"docs_url": integration.get("docs_url"),
		"logo": integration.get("logo"),
		"ships_with_commera": get_doctype_app(settings_doctype) == "commera",
		"groups": [],
		"test_mode": False,
		"can_test_connection": False,
	}
	if not description["available"]:
		return description

	frappe.has_permission(settings_doctype, ptype="read", throw=True)

	settings = frappe.get_cached_doc(settings_doctype)
	missing = get_missing_fields(settings_doctype, settings)
	description.update(
		{
			"enabled": is_profile_enabled(integration),
			"configured": not missing,
			"missing": missing,
			"webhook_url": get_webhook_url(integration),
			"groups": build_field_groups(settings_doctype, settings, get_field_defaults(integration)),
			"test_mode": bool(settings.get("test_mode")),
			"can_test_connection": can_test_connection(integration),
		}
	)
	if get_activity := integration.get("activity"):
		description.update(get_activity())
	if get_readiness := integration.get("readiness"):
		description["readiness"] = get_readiness()
	return description


def write_settings(integration, values):
	"""Apply the submitted values to the settings Single and hand the unsaved doc back."""
	settings_doctype = integration["settings_doctype"]
	docfield_by_fieldname = {
		docfield.fieldname: docfield for _group_label, docfield in get_editable_docfields(settings_doctype)
	}

	unknown_fieldnames = set(values) - set(docfield_by_fieldname)
	if unknown_fieldnames:
		frappe.throw(
			frappe._("{0} has no field {1}").format(settings_doctype, ", ".join(sorted(unknown_fieldnames)))
		)

	settings = frappe.get_doc(settings_doctype)
	for fieldname, docfield in docfield_by_fieldname.items():
		if fieldname not in values:
			continue

		value = values[fieldname]
		# A blank secret keeps the stored one; only an explicit null clears it.
		if docfield.fieldtype == "Password" and value == "":
			continue

		settings.set(fieldname, coerce_field_value(docfield.fieldtype, value))

	return settings


def test_integration(integration, values):
	"""Test the typed keys with the provider. Nothing is saved; a blank secret tests the stored one."""
	frappe.has_permission(integration["settings_doctype"], ptype="write", throw=True)
	if not is_available(integration) or not can_test_connection(integration):
		frappe.throw(_("This provider cannot test its connection."))

	return write_settings(integration, values).test_connection()


def is_field_changed(settings, stored, fieldname, values) -> bool:
	if settings.meta.get_field(fieldname).fieldtype == "Password":
		return bool(values.get(fieldname)) and not settings.is_dummy_password(values[fieldname])
	return cstr(settings.get(fieldname)) != cstr(stored.get(fieldname))


def has_untested_keys(integration, settings, values, was_enabled) -> bool:
	"""Keys are tested when the provider turns on, and when a listed field changes while it is on."""
	verified_fields = integration.get("verified_fields")
	if not verified_fields or not can_test_connection(integration):
		return False
	if not was_enabled:
		return True

	stored = frappe.get_doc(settings.doctype)
	return any(is_field_changed(settings, stored, fieldname, values) for fieldname in verified_fields)


def verify_settings(integration, settings, turning_on: bool) -> str | None:
	"""Refuse keys the provider rejects. When it does not answer, return a warning and allow the save."""
	try:
		settings.test_connection()
	except GatewayUnavailableError:
		frappe.clear_last_message()
		return _("{0} did not answer, so the keys are not tested. Use Test connection later.").format(
			integration["label"]
		)
	except frappe.ValidationError as error:
		frappe.clear_last_message()
		if turning_on:
			message = _("{0} is still off. {1}").format(integration["label"], str(error))
		else:
			message = _("Your changes are not saved. {0}").format(str(error))
		frappe.throw(message, exc=type(error))
	return None


def check_before_enable(integration, settings, values, was_enabled) -> str | None:
	"""Refuse to leave a provider on with blank required fields or rejected keys. Returns a warning."""
	settings_doctype = integration["settings_doctype"]
	missing = get_missing_fields(settings_doctype, settings)
	if missing:
		frappe.throw(
			_("Fill in {0} before enabling {1}").format(
				", ".join(frappe.get_meta(settings_doctype).get_label(fieldname) for fieldname in missing),
				integration["label"],
			)
		)

	if has_untested_keys(integration, settings, values, was_enabled):
		return verify_settings(integration, settings, turning_on=not was_enabled)
	return None


def save_profile(integration, enabled):
	"""Upsert the registry row that makes the provider visible to the rest of the app."""
	# Saved as a Document, not db_set: the profile's hooks are what clear the storefront provider cache.
	profile_doctype = integration["profile_doctype"]
	label = integration["label"]

	if frappe.db.exists(profile_doctype, label):
		profile = frappe.get_doc(profile_doctype, label)
	elif not enabled:
		return
	else:
		profile = frappe.new_doc(profile_doctype)
		profile.name = label

	profile.set(integration["profile_settings_fieldname"], integration["settings_doctype"])
	profile.enabled = enabled
	profile.save()


def save_integration(integration, enabled, values):
	"""Write credentials, then flip the provider on or off. Returns the refreshed card."""
	settings_doctype = integration["settings_doctype"]
	if not is_available(integration):
		frappe.throw(frappe._("{0} is not installed on this site").format(settings_doctype))

	frappe.has_permission(settings_doctype, ptype="write", throw=True)

	enabled = cint(enabled)
	was_enabled = is_profile_enabled(integration)
	try:
		settings = write_settings(integration, values)
		warning = check_before_enable(integration, settings, values, was_enabled) if enabled else None

		if settings.meta.has_field(ENABLED_FIELDNAME):
			settings.set(ENABLED_FIELDNAME, enabled)
		settings.flags.ignore_mandatory = not enabled
		settings.save()

		save_profile(integration, enabled)

		on_enable = integration.get("on_enable")
		if enabled and on_enable:
			on_enable(integration)
	except Exception:
		telemetry.capture(
			"provider_save_failed",
			{"kind": integration["kind"], "provider": telemetry.get_provider(settings_doctype)},
			on_commit=False,
		)
		raise

	if enabled and not was_enabled:
		telemetry.capture(
			"provider_enabled",
			{
				"kind": integration["kind"],
				"provider": telemetry.get_provider(integration["settings_doctype"]),
			},
		)

	card = describe_integration(integration)
	if warning:
		card["warning"] = warning
	return card


def get_integration_linked_doctypes():
	"""Every doctype a registered provider's settings Single links to.
	The registries are imported inside the function because both of them import this module."""
	from commera.api.admin.payments import get_payment_registry
	from commera.api.admin.shipping import get_shipping_registry

	doctypes = set()
	for integration in (*get_payment_registry(), *get_shipping_registry()):
		if is_available(integration):
			doctypes |= get_linked_doctypes(integration["settings_doctype"])

	return doctypes


@frappe.whitelist()
def get_link_options(doctype: str, search_text: str | None = None):
	"""Options for a Link control on a provider's dialog. A carrier quotes live rates from its own pickup
	Address, and an Address named wrong reads as no origin at all - every option falls back to its charge."""
	frappe.only_for("System Manager")

	if doctype not in get_integration_linked_doctypes():
		frappe.throw(frappe._("No provider setting links to {0}.").format(doctype))

	return search_link_options(doctype, search_text)
