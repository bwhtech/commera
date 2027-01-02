import frappe

from commera.catalog.option_rules import sort_by_size_order
from commera.localization.market_prices import MarketPrices
from commera.search.engine import bound_search_query
from commera.search.engine_cache import get_search_engine
from commera.search.http_client import SearchServerError

MAX_MATCHED_PRODUCTS = 1000


def search_term(filters):
	return bound_search_query((filters or {}).get("search"))


def relevance_sort_available(filters):
	"""True when the active search engine can rank this term and so serve the grid."""
	return not MarketPrices.current().wholesale and get_search_engine().can_rank(search_term(filters))


def use_qb_fallback(filters):
	"""True when the retained frappe.qb grid must serve this request instead of the search engine."""
	return not relevance_sort_available(filters)


def read_or_fall_back(read, fall_back):
	"""Serve `read()` from the engine, or `fall_back()` from frappe.qb when the search server fails.
	The cached readiness lets the first request of an outage reach the server, so it must not raise."""
	try:
		return read()
	except SearchServerError as error:
		frappe.logger("commera.search").warning(str(error))
		get_search_engine().mark_unavailable()
		return fall_back()


def get_matched_products(filters, sort_by="default"):
	if use_qb_fallback(filters):
		return None
	return read_or_fall_back(
		lambda: get_search_engine().search_products(filters, 1, MAX_MATCHED_PRODUCTS, sort_by), lambda: None
	)


def build_product_cards(product_names):
	"""Product cards from the index, in rank order, priced in the request's market."""
	from commera.catalog.grid import shape_product_cards

	if not product_names:
		return []
	return shape_product_cards(get_search_engine().hydrate_cards(product_names))


def listing_facets(selected_filters):
	"""Sidebar brand/color/size value-lists from the search engine, or None when frappe.qb owns the grid."""
	counts = listing_facet_counts(selected_filters)
	return {key: list(values) for key, values in counts.items()} if counts is not None else None


def listing_facet_counts(selected_filters):
	"""Brand/color/size product counts from the search engine, or None when frappe.qb owns the grid."""
	if use_qb_fallback(selected_filters):
		return None

	facets = read_or_fall_back(lambda: get_search_engine().facet_counts(selected_filters), lambda: None)
	if facets is None:
		return None

	sizes = facets.get("size") or {}
	return {
		"brands": facets.get("brand") or {},
		"colors": facets.get("color") or {},
		"sizes": {size: sizes[size] for size in sort_by_size_order(sizes)},
	}
