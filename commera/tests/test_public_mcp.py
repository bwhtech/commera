import json

import frappe
from frappe.app import make_form_dict
from frappe.mcp import protocol
from werkzeug.exceptions import HTTPException, NotFound
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request

from commera.localization.routing import localize_request
from commera.public_mcp import serve_agent_request
from commera.public_mcp.server import TOOL_CALL_LIMIT
from commera.public_mcp.tools import SPECS_PATH
from commera.tests.test_localization import use_storefront_languages
from commera.tests.test_localization_routing import forget_website_settings
from commera.tests.test_product_details import ProductDetailPriceTestCase
from commera.tests.test_storefront_access import set_published

CLIENT = {
	"protocolVersion": protocol.LEGACY_VERSION,
	"capabilities": {},
	"clientInfo": {"name": "t", "version": "1"},
}


class PublicMcpTestCase(ProductDetailPriceTestCase):
	def setUp(self):
		super().setUp()
		use_storefront_languages(self, "en", published=("en", "ar"))
		for name in ("request", "form_dict", "lang", "no_cache"):
			self.addCleanup(setattr, frappe.local, name, getattr(frappe.local, name, None))
		self.addCleanup(forget_website_settings)
		frappe.local.request_ip = f"10.{frappe.generate_hash(length=6)}"
		self.addCleanup(delattr, frappe.local, "request_ip")
		self.addCleanup(frappe.cache.delete_keys, f"rl:*{frappe.local.request_ip}*")
		self.addCleanup(frappe.clear_document_cache, "Commera Settings", "Commera Settings")
		set_published(1)

	def send(self, path="/mcp/public", body=None, method="POST", content_type="application/json"):
		"""A guest's request, localized by localize_request, and the response of serve_agent_request."""
		frappe.set_user("Guest")
		try:
			return self.serve(path, body, method, content_type)
		finally:
			frappe.set_user("Administrator")

	def serve(self, path, body, method, content_type):
		data = json.dumps(body) if isinstance(body, dict) else body
		headers = {"Accept": "application/json, text/event-stream"}
		builder = EnvironBuilder(
			path=path, method=method, data=data, content_type=content_type, headers=headers
		)
		frappe.local.request = Request(builder.get_environ())
		make_form_dict(frappe.local.request)
		frappe.local.request_cache.clear()
		forget_website_settings()
		frappe.local.lang = "en"
		localize_request()
		with self.assertRaises(HTTPException) as raised:
			serve_agent_request()
		return raised.exception.get_response()

	def rpc(self, method, params=None, path="/mcp/public"):
		response = self.send(path, {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}})
		return response.status_code, response.json

	def call_tool(self, name, path="/mcp/public", **arguments):
		status, body = self.rpc("tools/call", {"name": name, "arguments": arguments}, path)
		self.assertEqual(status, 200, body)
		return body["result"]

	def read_tool(self, name, path="/mcp/public", **arguments):
		result = self.call_tool(name, path, **arguments)
		self.assertFalse(result["isError"], result)
		return result["structuredContent"]


class TestPublicMcpProtocol(PublicMcpTestCase):
	def test_initialize_names_the_store_and_its_tools(self):
		status, body = self.rpc("initialize", CLIENT)

		self.assertEqual(status, 200)
		result = body["result"]
		self.assertEqual(result["protocolVersion"], protocol.LEGACY_VERSION)
		self.assertEqual(result["serverInfo"]["name"], "commera-catalogue")
		self.assertIn("search_catalog", result["instructions"])
		self.assertIn("Answers are in English", result["instructions"])
		self.assertEqual(self.rpc("ping")[1]["result"], {})

	def test_tools_list_serves_the_read_only_specs_the_page_tools_use(self):
		specs = json.loads(SPECS_PATH.read_text())

		tools = self.rpc("tools/list")[1]["result"]["tools"]

		self.assertEqual([tool["name"] for tool in tools], list(specs))
		for tool in tools:
			self.assertEqual(tool, {"name": tool["name"], **specs[tool["name"]]})
			self.assertIs(tool["annotations"]["readOnlyHint"], True)

	def test_errors_are_json_rpc_errors_or_tool_errors(self):
		self.assertEqual(self.rpc("tools/call", {"name": "update_cart"})[1]["error"]["code"], -32602)
		self.assertEqual(self.rpc("resources/list")[1]["error"]["code"], -32601)
		self.assertEqual(self.rpc("initialize", {})[1]["error"]["code"], -32602)

		result = self.call_tool("search_catalog", query=5, limit=50, sort="price")
		self.assertTrue(result["isError"])
		for field in ("query", "limit", "sort"):
			self.assertIn(field, result["content"][0]["text"])

	def test_a_notification_is_accepted_without_a_body(self):
		response = self.send(body={"jsonrpc": "2.0", "method": "notifications/initialized"})

		self.assertEqual((response.status_code, response.data), (202, b""))

	def test_only_json_posts_are_served(self):
		response = self.send(method="GET")
		self.assertEqual((response.status_code, response.headers["Allow"]), (405, "POST"))

		self.assertEqual(self.send(body="query=x", content_type="text/plain").status_code, 415)
		self.assertEqual(self.send(body="[1]").json["error"]["code"], -32600)

	def test_a_private_store_hides_the_server_and_its_discovery_documents(self):
		set_published(0)
		frappe.clear_document_cache("Commera Settings", "Commera Settings")

		self.assertEqual(self.rpc("tools/list")[0], 503)
		frappe.set_user("Guest")
		frappe.local.request = Request(EnvironBuilder(path="/.well-known/api-catalog").get_environ())
		with self.assertRaises(NotFound):
			serve_agent_request()
		frappe.set_user("Administrator")

	def test_tool_calls_are_rate_limited_per_ip(self):
		for _call in range(TOOL_CALL_LIMIT):
			self.assertEqual(self.rpc("tools/call", {"name": "no_such_tool"})[0], 400)

		self.assertEqual(self.rpc("tools/call", {"name": "no_such_tool"})[0], 429)
		self.assertEqual(self.rpc("tools/list")[0], 200)


class TestPublicMcpTools(PublicMcpTestCase):
	def test_search_catalog_finds_products_with_their_page_urls(self):
		route = self.make_priced_variant("MCPSEARCH", default_rate=40)

		results = self.read_tool("search_catalog", query=self.suffix[:3], limit=20)

		product = next(product for product in results["products"] if product["handle"] == route)
		self.assertEqual(product["url"], frappe.utils.get_url(f"/products/{route}"))
		self.assertEqual(results["search_url"], frappe.utils.get_url(f"/products?search={self.suffix[:3]}"))

	def test_browse_store_lists_collections_then_a_collections_products(self):
		route = self.make_priced_variant("MCPBROWSE", default_rate=40)
		title = self.make_collection()

		collections = self.read_tool("browse_store")["collections"]
		collection = next(row for row in collections if row["title"] == title)
		page = self.read_tool("browse_store", collection=collection["handle"], min_price=10, page=1)

		self.assertIn("/products?category=", collection["url"])
		self.assertEqual([product["handle"] for product in page["products"]], [route])
		self.assertEqual(page["page"], 1)

	def test_get_product_reads_a_published_product(self):
		route = self.make_priced_variant("MCPPRODUCT", default_rate=40)

		product = self.read_tool("get_product", handle=route)

		self.assertEqual((product["handle"], product["price"]), (route, 40))
		self.assertEqual(product["url"], frappe.utils.get_url(f"/products/{route}"))
		self.assertTrue(self.call_tool("get_product", handle="no-such-product")["isError"])

	def test_a_noindex_product_is_neither_found_nor_listed(self):
		route = self.make_priced_variant("MCPHIDDEN", default_rate=40)
		frappe.db.set_value("Style Attribute Variant", {"route": route}, "noindex", 1)

		self.assertTrue(self.call_tool("get_product", handle=route)["isError"])
		results = self.read_tool("search_catalog", query=self.suffix[:3], limit=20)
		self.assertNotIn(route, [product["handle"] for product in results["products"]])

	def test_store_pages_are_listed_and_read_unless_noindex(self):
		shown = self.make_page("shipping")
		hidden = self.make_page("thanks", noindex=1)

		handles = [page["handle"] for page in self.read_tool("list_store_pages")["pages"]]
		page = self.read_tool("get_store_page", handle=shown)

		self.assertIn(shown, handles)
		self.assertNotIn(hidden, handles)
		self.assertEqual(
			(page["body_html"], page["url"]), ("<p>Text</p>", frappe.utils.get_url(f"/page/{shown}"))
		)
		self.assertTrue(self.call_tool("get_store_page", handle=hidden)["isError"])

	def test_a_language_prefix_answers_in_that_language(self):
		route = self.make_priced_variant("MCPARABIC", default_rate=40)

		product = self.read_tool("get_product", path="/ar/mcp/public", handle=route)

		self.assertEqual(product["url"], frappe.utils.get_url(f"/ar/products/{route}"))
		self.assertEqual(frappe.local.lang, "ar")
		body = self.rpc("initialize", CLIENT, path="/ar/mcp/public")[1]
		self.assertIn("Answers are in Arabic", body["result"]["instructions"])

	def make_collection(self) -> str:
		category = frappe.new_doc("Ecommerce Category")
		category.category_name = f"MCP Tab {self.suffix}"
		category.link_type = "Item Group"
		category.append("link_item_groups", {"item_group": self.item_group})
		category.insert(ignore_permissions=True)
		return category.display_name

	def make_page(self, label, noindex=0) -> str:
		page = frappe.get_doc(
			{
				"doctype": "Shop Web Page",
				"route": f"{label}-{self.suffix.lower()}",
				"content": "<p>Text</p>",
				"published": 1,
				"noindex": noindex,
			}
		).insert(ignore_permissions=True, set_name=f"MCP {label} {self.suffix}")
		return page.route


class TestAgentDiscovery(PublicMcpTestCase):
	def get(self, path):
		frappe.local.request = Request(EnvironBuilder(path=path).get_environ())
		with self.assertRaises(HTTPException) as raised:
			serve_agent_request()
		return raised.exception.get_response()

	def test_the_server_card_lists_the_endpoint_and_tools(self):
		for path in ("/.well-known/mcp/server-card.json", "/.well-known/mcp.json"):
			card = self.get(path).json

			self.assertEqual(card["remotes"][0]["url"], frappe.utils.get_url("/mcp/public"))
			self.assertEqual(card["authentication"], {"required": False})
			self.assertIn("get_store_page", [tool["name"] for tool in card["tools"]])

	def test_the_api_catalog_links_the_mcp_server_llms_txt_and_the_sitemap(self):
		response = self.get("/.well-known/api-catalog")
		links = {row["anchor"]: row for row in json.loads(response.data)["linkset"]}

		self.assertTrue(response.content_type.startswith("application/linkset+json"))
		mcp_url = frappe.utils.get_url("/mcp/public")
		self.assertEqual(links[frappe.utils.get_url("/.well-known/api-catalog")]["item"], [{"href": mcp_url}])
		self.assertEqual(
			links[mcp_url]["service-desc"][0]["href"],
			frappe.utils.get_url("/.well-known/mcp/server-card.json"),
		)
		hrefs = [link["href"] for link in links[frappe.utils.get_url("/")]["describedby"]]
		self.assertEqual(hrefs, [frappe.utils.get_url("/llms.txt"), frappe.utils.get_url("/sitemap.xml")])
