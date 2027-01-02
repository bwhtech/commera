"""Search as you type. The REST API, the themes and Jinja all return this one shape."""

from typing import TypedDict
from urllib.parse import quote

import frappe
from frappe.utils import cint, cstr

from commera.localization import url
from commera.localization.market_prices import MarketPrices
from commera.search.engine import bound_search_query
from commera.search.engine_cache import get_search_engine
from commera.search.query import build_product_cards, read_or_fall_back
from commera.storefront.shop_data import get_storefront_menu, translate_categories

DEFAULT_LIMIT = 6
MAX_LIMIT = 20


class CategoryLink(TypedDict):
	name: str
	label: str
	url: str


class Typeahead(TypedDict):
	query: str
	# Storefront product cards priced in the request's market, best match first.
	products: list[dict]
	# Menu entries whose names match, linked to their listing.
	categories: list[CategoryLink]
	# The query the engine searched for when it corrected a typo, else None. Use it for "Did you mean".
	corrected_query: str | None


def get_typeahead(query: str, limit: int = DEFAULT_LIMIT) -> Typeahead:
	query = bound_search_query(cstr(query))
	limit = max(1, min(cint(limit) or DEFAULT_LIMIT, MAX_LIMIT))
	result: Typeahead = {"query": query, "products": [], "categories": [], "corrected_query": None}
	if not query:
		return result

	# The index holds retail prices only: a wholesale buyer's typeahead prices through frappe.qb.
	if not MarketPrices.current().wholesale and get_search_engine().can_rank(query):
		ranked = read_or_fall_back(lambda: rank(query, limit), lambda: None)
		if ranked is not None:
			return {"query": query, **ranked}

	# SQLite skips short terms and unindexed Arabic, and a failing server ranks nothing: list frappe.qb matches.
	from commera.catalog.grid import get_product_list

	result["products"] = get_product_list(filters={"search": query}, page_length=limit)
	return result


def rank(query, limit):
	hits = get_search_engine().typeahead(query, limit)
	return {
		"products": build_product_cards(hits["product_names"]),
		"categories": get_category_links(hits["category_names"]),
		"corrected_query": get_corrected_query(query, hits["corrected_words"]),
	}


def get_category_links(names: list[str]) -> list[CategoryLink]:
	if not names:
		return []
	nodes = {node["name"]: node for node in walk(get_storefront_menu())}
	nodes.update(get_hidden_collection_nodes([name for name in names if name not in nodes]))
	links = []
	for name in names:
		node = nodes.get(name)
		# A heading with no item group, brand or URL links nowhere, so it is no suggestion.
		if node and node.get("href"):
			links.append({"name": name, "label": node["label"], "url": node["href"]})
	return links


def get_hidden_collection_nodes(names: list[str]) -> dict[str, dict]:
	if not names:
		return {}
	rows = frappe.get_all(
		"Commera Collection",
		filters={"name": ("in", names), "enabled": 1, "route_slug": ("is", "set")},
		fields=["name", "title", "route_slug"],
	)
	for row in rows:
		row.label = row.title
	return {
		row.name: {"label": fields["label"], "href": url(f"/products?category={quote(row.route_slug)}")}
		for row, fields in zip(rows, translate_categories(rows), strict=True)
	}


def get_corrected_query(query: str, corrected_words: dict[str, str]) -> str | None:
	if not corrected_words:
		return None
	return " ".join(corrected_words.get(word, word) for word in query.split())


def walk(nodes):
	for node in nodes:
		yield node
		yield from walk(node["children"])
