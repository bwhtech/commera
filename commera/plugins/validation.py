import difflib

import frappe
from frappe.query_builder import DocType

from commera.plugins.hooks import get_plugin_apps
from commera.sdk import API_VERSION
from commera.sdk.events import HANDLER_HOOKS

EXTENDED_DOCTYPES = ("Sales Order", "Quotation", "Sales Invoice", "Item", "Customer", "Address")


def validate_plugins():
	plugins = get_plugin_apps()
	for app in plugins:
		api_versions = frappe.get_hooks("commera_api_version", app_name=app)
		if not api_versions:
			print(f"{app} doesn't declare commera_api_version, so Commera can't tell if its hooks still fit.")
		elif API_VERSION not in api_versions:
			message = f"{app} supports Commera API versions {api_versions}, not {API_VERSION}: its hooks are skipped."
			print(message)
			frappe.log_error(title=f"{app} does not support this Commera", message=message)

		for hook, keys in HANDLER_HOOKS.items():
			if unknown_keys := set(frappe.get_hooks(hook, {}, app_name=app)) - set(keys):
				suggestions = []
				for key in sorted(unknown_keys):
					matches = difflib.get_close_matches(key, keys, n=1)
					if matches:
						suggestions.append(f"did you mean '{matches[0]}' for '{key}'?")
				hint = f" ({'; '.join(suggestions)})" if suggestions else ""
				message = (
					f"{app} declares {hook} for {', '.join(sorted(unknown_keys))}, which Commera never runs."
					f"{hint} Known names: {', '.join(keys)}."
				)
				print(message)
				frappe.log_error(title=f"{app} declares unknown {hook}", message=message)

	if unprefixed_fields := get_unprefixed_custom_fields(plugins):
		message = (
			"Custom Fields should start with their app's name, so two apps never claim one column:\n"
			+ ("\n".join(f"{field.dt}.{field.fieldname} ({field.app_name})" for field in unprefixed_fields))
		)
		print(message)
		frappe.log_error(title="Commera plugins added unprefixed Custom Fields", message=message)


def get_unprefixed_custom_fields(apps: list[str]) -> list:
	if not apps:
		return []

	custom_field = DocType("Custom Field")
	module_def = DocType("Module Def")
	custom_fields = (
		frappe.qb.from_(custom_field)
		.join(module_def)
		.on(module_def.name == custom_field.module)
		.select(custom_field.dt, custom_field.fieldname, module_def.app_name)
		.where(custom_field.dt.isin(EXTENDED_DOCTYPES) & module_def.app_name.isin(apps))
		.orderby(custom_field.dt)
		.orderby(custom_field.fieldname)
		.run(as_dict=True)
	)
	return [field for field in custom_fields if not field.fieldname.startswith(f"{field.app_name}_")]
