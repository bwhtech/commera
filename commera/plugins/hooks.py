from contextlib import contextmanager

import frappe
from frappe import _

from commera.sdk import API_VERSION


def get_handler_app(handler: str) -> str:
	return handler.split(".", 1)[0]


def get_handlers(hook: str, key: str) -> list[str]:
	return [
		handler
		for handler in frappe.get_hooks(hook, {}).get(key, [])
		if is_supported_app(get_handler_app(handler))
	]


def is_supported_app(app: str) -> bool:
	api_versions = frappe.get_hooks("commera_api_version", app_name=app)
	return not api_versions or API_VERSION in api_versions


def get_plugin_apps() -> list[str]:
	return [
		app
		for app in frappe.get_installed_apps()
		if app != "commera" and any(hook.startswith("commera_") for hook in frappe.get_hooks(app_name=app))
	]


@contextmanager
def handle_hook_error(key: str, handler: str, quotation, strict: bool):
	message_count = len(frappe.local.message_log)
	try:
		yield
	except Exception:
		dropped_messages = frappe.local.message_log[message_count:]
		# Whatever the app msgprinted is meant for its developer, never for the shopper.
		del frappe.local.message_log[message_count:]
		extra = f"\n\nDropped messages:\n{dropped_messages!r}" if dropped_messages else ""
		frappe.log_error(
			title=f'commera_hooks["{key}"] hook failed: {handler}'[:140],
			message=f"{frappe.get_traceback()}{extra}",
			reference_doctype="Quotation",
			reference_name=quotation.name,
			defer_insert=True,
		)
		if strict:
			frappe.throw(_("Something went wrong, please try again."))
