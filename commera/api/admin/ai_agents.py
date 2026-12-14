# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import frappe
from frappe.utils import cint, cstr, get_url

SYSTEM_SETTINGS_DOCTYPE = "System Settings"
MCP_FIELDS = ("enable_mcp", "server_name", "agent_instructions")
MCP_DOCS_URL = "https://docs.frappe.io/framework/guides-integration/mcp"


@frappe.whitelist(methods=["GET"])
def get_ai_agent_settings() -> dict:
	"""Read Frappe v16's built-in MCP settings directly from System Settings."""
	require_mcp_support()
	frappe.has_permission(SYSTEM_SETTINGS_DOCTYPE, ptype="read", throw=True)
	return serialize_ai_agent_settings(frappe.get_cached_doc(SYSTEM_SETTINGS_DOCTYPE))


@frappe.whitelist(methods=["POST"])
def save_ai_agent_settings(
	enable_mcp: int | None = None,
	server_name: str | None = None,
	agent_instructions: str | None = None,
) -> dict:
	"""Write only the provided MCP fields back to System Settings."""
	require_mcp_support()
	frappe.has_permission(SYSTEM_SETTINGS_DOCTYPE, ptype="write", throw=True)

	settings = frappe.get_doc(SYSTEM_SETTINGS_DOCTYPE)
	if enable_mcp is not None:
		settings.enable_mcp = 1 if cint(enable_mcp) else 0
	if server_name is not None:
		settings.server_name = cstr(server_name).strip()
	if agent_instructions is not None:
		settings.agent_instructions = cstr(agent_instructions)
	settings.save()
	return read_mcp_fields(settings)


def is_mcp_settings_available() -> bool:
	"""Gate the dashboard tab on Frappe v16+ MCP support and System Settings access."""
	return is_mcp_supported() and bool(frappe.has_permission(SYSTEM_SETTINGS_DOCTYPE, ptype="read"))


def is_mcp_supported() -> bool:
	"""True when the installed Frappe framework ships the built-in MCP server."""
	try:
		import frappe.mcp.access  # noqa: F401
	except ImportError:
		return False
	meta = frappe.get_meta(SYSTEM_SETTINGS_DOCTYPE)
	return all(meta.has_field(fieldname) for fieldname in MCP_FIELDS)


def require_mcp_support() -> None:
	if not is_mcp_supported():
		frappe.throw(frappe._("Built-in MCP server requires Frappe Framework v16 or newer."))


def read_mcp_fields(settings) -> dict:
	return {
		"enable_mcp": cint(settings.enable_mcp),
		"server_name": cstr(settings.server_name),
		"agent_instructions": cstr(settings.agent_instructions),
	}


def serialize_ai_agent_settings(settings) -> dict:
	from frappe.mcp.access import MCP_ENDPOINT
	from frappe.mcp.protocol import default_server_name

	return {
		**read_mcp_fields(settings),
		"default_server_name": default_server_name(),
		"mcp_url": get_url(MCP_ENDPOINT),
		"docs_url": MCP_DOCS_URL,
		"can_write": bool(frappe.has_permission(SYSTEM_SETTINGS_DOCTYPE, ptype="write")),
	}
