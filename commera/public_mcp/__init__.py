"""The read-only catalogue MCP server at /mcp/public, and the documents that let agents find it."""

import frappe
from werkzeug.exceptions import HTTPException, NotFound

MCP_PATH = "/mcp/public"
API_CATALOG_PATH = "/.well-known/api-catalog"
SERVER_CARD_PATH = "/.well-known/mcp/server-card.json"
DISCOVERY_PATHS = frozenset({API_CATALOG_PATH, SERVER_CARD_PATH, "/.well-known/mcp.json"})


def serve_agent_request():
	"""before_request hook, after localize_request has taken the language prefix off the path.
	Raises the response: frappe.app sends an HTTPException's response as it is, with no CSRF check."""
	request = getattr(frappe.local, "request", None)
	if not request:
		return
	if request.path == MCP_PATH:
		from commera.public_mcp.server import PublicMcpServer

		raise HTTPException(response=PublicMcpServer(request).respond())
	if request.path in DISCOVERY_PATHS and request.method in ("GET", "HEAD"):
		from commera.public_mcp import discovery
		from commera.storefront_access import is_storefront_hidden

		if is_storefront_hidden():
			raise NotFound
		raise HTTPException(response=discovery.get_response(request.path))
