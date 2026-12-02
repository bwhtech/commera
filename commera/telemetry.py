from contextlib import suppress
from functools import partial
from urllib.parse import urlparse

import frappe
from frappe.utils.telemetry import capture as frappe_capture
from frappe.utils.telemetry.pulse.client import is_enabled

import commera

APP = "commera"


def capture(
	event: str, properties: dict | None = None, interval: str | None = None, on_commit: bool = True
) -> None:
	with suppress(Exception):
		if is_system_write() or not is_enabled():
			return

		properties = {**shared_properties(), **(properties or {})}
		if not on_commit:
			return send(event, properties, interval)

		frappe.db.after_commit.add(partial(send, event, properties, interval))


def send(event: str, properties: dict, interval: str | None) -> None:
	with suppress(Exception):
		frappe_capture(event, APP, properties=properties, interval=interval)


def is_system_write() -> bool:
	flags = frappe.flags
	return bool(flags.in_install or flags.in_migrate or flags.in_patch or flags.in_fixtures)


def shared_properties() -> dict:
	return {"app_version": commera.__version__, "entry": get_entry()}


def get_entry() -> str:
	if frappe.flags.in_import:
		return "import"

	request = getattr(frappe.local, "request", None)
	if not request:
		return "system"

	path = request.path
	if is_under(path, ("/api",)):
		path = urlparse(request.headers.get("Referer") or "").path
	if not path:
		return "api"
	if is_under(path, ("/app", "/desk")):
		return "desk"
	if is_under(path, ("/commera",)):
		return "dashboard"
	return "storefront"


def is_under(path: str, prefixes: tuple[str, ...]) -> bool:
	return any(path == prefix or path.startswith(f"{prefix}/") for prefix in prefixes)
