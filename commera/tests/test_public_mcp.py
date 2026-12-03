import json
from contextlib import contextmanager

import frappe
from frappe.app import make_form_dict
from frappe.mcp import protocol
from frappe.tests import IntegrationTestCase
from frappe.tests.test_api import make_request
from frappe.utils import get_test_client
from werkzeug.exceptions import HTTPException, NotFound
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request

from commera.localization.routing import localize_request
from commera.public_mcp import serve_agent_request
from commera.public_mcp.server import TOOL_CALL_LIMIT
from commera.public_mcp.tools import MAX_QUERY_WORDS, SPECS_PATH
from commera.sdk import catalog
from commera.search.engine_cache import clear_search_engine
from commera.search.sqlite_product_search import SqliteProductSearch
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

	def test_search_filters_noindex_before_the_limit(self):
		self.make_priced_variant("MCPRANKA", default_rate=400)
		self.make_priced_variant("MCPRANKB", default_rate=40)
		for indexed in (False, True):
			with self.subTest(indexed=indexed), self.search_index(indexed):
				query = self.suffix.lower() if indexed else self.suffix[:3]
				first = catalog.get_typeahead(query, limit=2)["products"]
				self.assertEqual(len(first), 2)
				frappe.db.set_value("Style Attribute Variant", first[0]["id"], "noindex", 1)
				try:
					products = self.read_tool("search_catalog", query=query, limit=1)["products"]
					self.assertEqual([row["id"] for row in products], [first[1]["id"]])
					self.assertEqual(
						catalog.get_typeahead(query, limit=1)["products"][0]["id"], first[0]["id"]
					)
				finally:
					frappe.db.set_value("Style Attribute Variant", first[0]["id"], "noindex", 0)

	def test_collection_totals_facets_and_price_range_exclude_noindex(self):
		shown = self.make_priced_variant("MCPSHOWN", default_rate=40)
		hidden = self.make_priced_variant("MCPHIDDEN", default_rate=400)
		frappe.db.set_value("Style Attribute Variant", {"route": hidden}, "noindex", 1)
		hidden_color = frappe.db.get_value("Style Attribute Variant", {"route": hidden}, "attribute_value")
		title = self.make_collection()
		collection = next(row for row in catalog.list_collections() if row["title"] == title)["handle"]

		page = self.read_tool("browse_store", collection=collection)

		self.assertEqual([row["handle"] for row in page["products"]], [shown])
		self.assertEqual(page["total"], 1)
		self.assertNotIn(hidden_color, [row["value"] for row in page["facets"]["colors"]])
		self.assertEqual(page["facets"]["sizes"], [{"value": "M", "count": 1}])
		self.assertEqual((page["facets"]["price"]["min"], page["facets"]["price"]["max"]), (40, 40))
		self.assertEqual(catalog.list_products(collection=collection)["total"], 2)
		self.assertEqual(self.read_tool("browse_store", collection=collection, page=2)["products"], [])

	def test_search_and_browse_reject_expensive_input(self):
		for name, arguments, message in (
			("search_catalog", {"query": "a" * 201}, "200 characters"),
			("search_catalog", {"query": "a " * (MAX_QUERY_WORDS + 1)}, "12 words"),
			("search_catalog", {"query": "shirt", "limit": 21}, "limit"),
			("search_catalog", {"query": "shirt", "limit": 0}, "limit"),
			("browse_store", {"collection": "x", "page": 1001}, "page"),
			("get_product", {"handle": "a" * 201}, "200 characters"),
		):
			with self.subTest(arguments=arguments):
				result = self.call_tool(name, **arguments)
				self.assertTrue(result["isError"])
				self.assertIn(message, result["content"][0]["text"])
		self.assertFalse(self.call_tool("search_catalog", query="a " * MAX_QUERY_WORDS)["isError"])

	def test_a_noindex_collection_is_not_browsable_by_handle(self):
		self.make_priced_variant("MCPHIDDENTAB", default_rate=40)
		title = self.make_collection()
		handle = next(
			row["handle"] for row in self.read_tool("browse_store")["collections"] if row["title"] == title
		)
		frappe.db.set_value("Ecommerce Category", {"route_slug": handle}, "noindex", 1)

		result = self.call_tool("browse_store", collection=handle)
		self.assertTrue(result["isError"])
		self.assertIn("not found", result["content"][0]["text"])

	@contextmanager
	def search_index(self, indexed):
		clear_search_engine()
		original = SqliteProductSearch.INDEX_NAME
		SqliteProductSearch.INDEX_NAME = f"test_mcp_{self.suffix}.db"
		engine = SqliteProductSearch()
		try:
			if indexed:
				engine.build_index()
				yield
			else:
				yield
		finally:
			engine.drop_index()
			SqliteProductSearch.INDEX_NAME = original
			clear_search_engine()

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


class TestPublicMcpHttp(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.published = frappe.db.get_single_value("Commera Settings", "storefront_published")
		set_published(1)
		frappe.clear_document_cache("Commera Settings", "Commera Settings")
		frappe.db.commit()  # nosemgrep: frappe-manual-commit

	@classmethod
	def tearDownClass(cls):
		set_published(cls.published)
		frappe.clear_document_cache("Commera Settings", "Commera Settings")
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		super().tearDownClass()

	def post(self, body, path="/mcp/public", headers=None):
		return make_request(
			get_test_client(use_cookies=False).post,
			args=(path,),
			kwargs={
				"data": body,
				"content_type": "application/json",
				"headers": {"Accept": "application/json", **(headers or {})},
			},
			site=frappe.local.site,
		)

	def test_malformed_and_non_object_bodies_use_json_rpc_errors(self):
		for body, code in (
			('{"jsonrpc":', -32700),
			("1", -32600),
			("null", -32600),
			('"text"', -32600),
			("[]", -32600),
			("NaN", -32700),
			("\ufeff{}", -32700),
			('"\\ud800"', -32700),
			("[" * 200_000, -32700),
		):
			with self.subTest(body=body):
				response = self.post(body)
				self.assertEqual(response.status_code, 400, response.get_data(as_text=True))
				self.assertEqual(response.json["error"]["code"], code)

	def test_a_cors_preflight_gets_frappes_empty_answer(self):
		response = make_request(
			get_test_client(use_cookies=False).options, args=("/mcp/public",), site=frappe.local.site
		)
		self.assertEqual(response.status_code, 200)

	def test_server_discover_on_the_latest_version_is_cacheable(self):
		meta = {protocol.META_VERSION: protocol.LATEST_VERSION, protocol.META_CAPABILITIES: {}}
		body = {"jsonrpc": "2.0", "id": 1, "method": "server/discover", "params": {"_meta": meta}}
		headers = {"MCP-Protocol-Version": protocol.LATEST_VERSION, "Mcp-Method": "server/discover"}

		response = self.post(json.dumps(body), headers=headers)
		self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
		result = response.json["result"]
		self.assertEqual((result["cacheScope"], type(result["ttlMs"])), ("public", int))
		self.assertIn(protocol.LATEST_VERSION, result["supportedVersions"])

	def test_valid_bodies_reach_the_server(self):
		response = self.post('{"jsonrpc":"2.0","id":7,"method":"ping"}')
		self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
		self.assertEqual(response.json, {"jsonrpc": "2.0", "id": 7, "result": {}})

	def test_other_paths_still_use_frappe_body_errors(self):
		for path in ("/api/method/ping", "/shop/mcp/public"):
			with self.subTest(path=path):
				response = self.post('{"jsonrpc":', path=path)
				self.assertEqual(response.status_code, 417)
				self.assertEqual(response.json["exc_type"], "DataError")

	def test_malformed_requests_keep_session_csrf_checks(self):
		from frappe.sessions import hash_sid

		sid, token = frappe.generate_hash(), frappe.generate_hash()
		frappe.cache.hset(
			"session",
			hash_sid(sid),
			frappe._dict(
				user="Administrator",
				csrf_token=token,
				last_updated=frappe.utils.now(),
				session_expiry="06:00:00",
				user_type="System User",
			),
		)
		try:
			for body in ('{"jsonrpc":', "1", '{"jsonrpc":"2.0","id":1,"method":"ping"}'):
				response = self.post(body, headers={"Cookie": f"sid={sid}"})
				self.assertEqual(response.json["exc_type"], "CSRFTokenError", response.json)
			response = self.post("1", headers={"Cookie": f"sid={sid}", "X-Frappe-CSRF-Token": token})
			self.assertEqual(response.json["error"]["code"], -32600)
		finally:
			frappe.cache.hdel("session", hash_sid(sid))
