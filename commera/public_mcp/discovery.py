"""Agent discovery documents: the MCP server card (draft SEP-1649) and the RFC 9727 API catalog."""

import json

from frappe.utils import get_url
from werkzeug.wrappers import Response

from commera.public_mcp import API_CATALOG_PATH, MCP_PATH, SERVER_CARD_PATH, tools
from commera.public_mcp.server import server_info
from commera.storefront_access import get_store_name

API_CATALOG_TYPE = 'application/linkset+json; profile="https://www.rfc-editor.org/info/rfc9727"'


def get_response(path: str) -> Response:
	if path == API_CATALOG_PATH:
		response = json_response(api_catalog(), API_CATALOG_TYPE)
		response.headers["Link"] = f'<{API_CATALOG_PATH}>; rel="api-catalog"'
		return response
	return json_response(server_card(), "application/json")


def server_card() -> dict:
	return {
		"$schema": "https://static.modelcontextprotocol.io/schemas/mcp-server-card/v1.json",
		"version": "1.0",
		"serverInfo": server_info(),
		"description": f"Search and read the {get_store_name() or 'store'} catalogue and policies. Read-only.",
		"documentationUrl": get_url("/llms.txt"),
		"transport": {"type": "streamable-http", "endpoint": MCP_PATH},
		"authentication": {"required": False},
		"remotes": [
			{"type": "streamable-http", "url": get_url(MCP_PATH), "authentication": {"required": False}}
		],
		"tools": [
			{"name": tool["name"], "description": tool["description"], "annotations": tool["annotations"]}
			for tool in tools.definitions()
		],
	}


def api_catalog() -> dict:
	"""The catalog names each API with `item`; llms.txt and the sitemap describe the store itself."""
	mcp_url = get_url(MCP_PATH)
	llms_txt = {"href": get_url("/llms.txt"), "type": "text/plain"}
	return {
		"linkset": [
			{"anchor": get_url(API_CATALOG_PATH), "item": [{"href": mcp_url}]},
			{
				"anchor": mcp_url,
				"service-desc": [{"href": get_url(SERVER_CARD_PATH), "type": "application/json"}],
				"service-doc": [llms_txt],
			},
			{
				"anchor": get_url("/"),
				"describedby": [llms_txt, {"href": get_url("/sitemap.xml"), "type": "application/xml"}],
			},
		]
	}


def json_response(body: dict, content_type: str) -> Response:
	response = Response(json.dumps(body, indent=2), content_type=content_type)
	response.headers["Cache-Control"] = "public, max-age=300"
	response.headers["Access-Control-Allow-Origin"] = "*"
	return response
