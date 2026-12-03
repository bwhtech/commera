"""The read-only tools of /mcp/public. Their specs are the in-page WebMCP specs, from one JSON file."""

import json
from collections.abc import Callable
from dataclasses import dataclass
from functools import cache, cached_property
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode

import frappe
from frappe import _
from frappe.mcp.protocol import INVALID_PARAMS, McpError
from frappe.mcp.tools import ToolArguments, error_result, success_result, validation_message
from frappe.monitor import add_data_to_monitor
from frappe.utils import get_url
from pydantic import Field, ValidationError, create_model

from commera.localization import url
from commera.sdk import catalog, shop
from commera.storefront_cache import PDP_DOMAINS, get_or_compute

SPECS_PATH = Path(__file__).resolve().parents[2] / "packages/storefront/webmcp/read_only_tools.json"
JSON_TYPES = {"string": str, "integer": int, "number": float}


@dataclass(frozen=True)
class Tool:
	name: str
	spec: dict
	handler: Callable[..., dict]

	def definition(self) -> dict:
		return {"name": self.name, **self.spec}

	def call(self, arguments: Any) -> dict:
		try:
			values = self.arguments.model_validate(arguments)
		except ValidationError as error:
			return error_result(validation_message(error))
		try:
			return success_result(self.handler(**values.model_dump(exclude_none=True)))
		except (frappe.DoesNotExistError, frappe.ValidationError) as error:
			return error_result(str(error))

	@cached_property
	def arguments(self) -> type[ToolArguments]:
		"""A strict model of `inputSchema`, so the JSON spec alone says what a call may send."""
		schema = self.spec["inputSchema"]
		required = set(schema.get("required", ()))
		fields = {
			name: get_field(definition, name in required) for name, definition in schema["properties"].items()
		}
		return create_model(f"{self.name}_arguments", __base__=ToolArguments, **fields)


def definitions() -> list[dict]:
	return [tool.definition() for tool in registry().values()]


def call(params: dict) -> dict:
	name = params.get("name")
	if not isinstance(name, str):
		raise McpError(INVALID_PARAMS, "Tool name must be a string")
	if not (tool := registry().get(name)):
		raise McpError(INVALID_PARAMS, f"Unknown tool: {name}")
	add_data_to_monitor(mcp_tool=name)
	return tool.call(params.get("arguments", {}))


@cache
def registry() -> dict[str, Tool]:
	specs = json.loads(SPECS_PATH.read_text())
	return {name: Tool(name, specs[name], handler) for name, handler in HANDLERS.items()}


# The SQLite engine expands and scores each query word; the spec caps the query at 200 characters.
MAX_QUERY_WORDS = 12
BROWSE_PAGE_SIZE = 24


def search_catalog(query: str, limit: int = 6) -> dict:
	if len(query.split()) > MAX_QUERY_WORDS:
		frappe.throw(_("query must have at most {0} words.").format(MAX_QUERY_WORDS))
	results = catalog.get_typeahead(query, limit=limit, indexable_only=True)
	return {
		**results,
		"products": with_product_urls(results["products"]),
		"categories": [{**link, "url": get_url(link["url"])} for link in results["categories"]],
		"search_url": get_url(url(f"/products?{urlencode({'search': query})}")),
	}


def browse_store(
	collection: str | None = None,
	min_price: float | None = None,
	max_price: float | None = None,
	page: int = 1,
) -> dict:
	if not collection:
		collections = get_or_compute("mcp.collections", (), ("catalog", "shop"), catalog.list_collections)
		return {"collections": [with_collection_url(row) for row in collections if not row["seo"]["noindex"]]}
	found = catalog.get_collection(collection)
	if found and found["seo"]["noindex"]:
		frappe.throw(_("Collection {0} not found").format(collection), frappe.DoesNotExistError)
	result = catalog.list_products(
		collection=collection,
		min_price=min_price,
		max_price=max_price,
		page=page,
		page_size=BROWSE_PAGE_SIZE,
		indexable_only=True,
	)
	return {**result, "products": with_product_urls(result["products"])}


def get_product(handle: str) -> dict:
	product = get_or_compute("mcp.product", handle, PDP_DOMAINS, lambda: catalog.get_product(handle))
	if not product or product["seo"]["noindex"]:
		frappe.throw(_("Product {0} not found").format(handle), frappe.DoesNotExistError)
	return {**product, "url": get_product_url(product["handle"])}


def list_store_pages() -> dict:
	pages = get_or_compute("mcp.pages", (), ("shop",), shop.list_pages)
	hidden = set(frappe.get_all("Shop Web Page", filters={"noindex": 1}, pluck="route"))
	return {"pages": [with_page_url(page) for page in pages if page["handle"] not in hidden]}


def get_store_page(handle: str) -> dict:
	page = get_or_compute("mcp.page", handle, ("shop",), lambda: shop.get_page(handle))
	if not page or page["seo"]["noindex"]:
		frappe.throw(_("Page {0} not found").format(handle), frappe.DoesNotExistError)
	return with_page_url(page)


HANDLERS = {
	"search_catalog": search_catalog,
	"browse_store": browse_store,
	"get_product": get_product,
	"list_store_pages": list_store_pages,
	"get_store_page": get_store_page,
}


def with_product_urls(cards: list[dict]) -> list[dict]:
	return [{**card, "url": get_product_url(card["handle"])} for card in cards]


def with_collection_url(collection: dict) -> dict:
	return {**collection, "url": get_url(url(f"/products?{urlencode({'category': collection['handle']})}"))}


def with_page_url(page: dict) -> dict:
	return {**page, "url": get_url(url(f"/page/{quote(page['handle'], safe='')}"))}


def get_product_url(handle: str) -> str:
	return get_url(url(f"/products/{quote(handle, safe='')}"))


def get_field(definition: dict, required: bool) -> tuple:
	kind = JSON_TYPES[definition["type"]]
	constraints = {
		"ge": definition.get("minimum"),
		"le": definition.get("maximum"),
		"max_length": definition.get("maxLength"),
	}
	if required:
		return kind, Field(..., **constraints)
	return kind | None, Field(None, **constraints)
