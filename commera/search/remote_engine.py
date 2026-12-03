"""What every engine on a search server shares. A subclass speaks one server's API; this class does the rest.
Documents hold each market's prices in price_field() fields; a new market has none until its rebuild."""

import hashlib
import json
import re
from abc import abstractmethod

import frappe
from frappe.utils import create_batch, flt

from commera.localization.content import SHOP_WIDE
from commera.product_detail import size_sort_key
from commera.search.engine import CARD_COLUMNS, SearchEngineBase, empty_facets, empty_typeahead
from commera.search.http_client import SearchServerError
from commera.search.indexability import indexable_product_names, noindex_names
from commera.search.price_markets import get_price_market
from commera.search.price_seq import PriceRead, refresh_snapshot
from commera.search.record_builder import build_category_search_records, build_product_search_records
from commera.search.translations import index_generation, rebuild_if_generation_changes

PRODUCT_DOCTYPE = "Style Attribute Variant"
CATEGORY_DOCTYPE = "Ecommerce Category"
REBUILD_TIMEOUT = 2 * 60 * 60
BATCH_SIZE = 250
# How long the site cache trusts a readiness answer. A ready index is trusted longer: only a rebuild or a
# settings change replaces it, and both refresh the answer.
READY_TTL = 60 * 60
NOT_READY_TTL = 60

# Facet name in FacetCounts -> (document field, the SearchFilters key that the facet must not narrow by).
FACETS = {
	"brand": ("brand", "brands"),
	"color": ("color", "colors"),
	"category": ("collections", "subcategory"),
	"size": ("sizes", "sizes"),
}
LIST_FILTERS = {"subcategory": "collections", "brands": "brand", "colors": "color", "sizes": "sizes"}
# The price fields each market filters and sorts on.
MARKET_PRICE_FIELDS = ("effective_price", "discount_percent", "has_discount")
# sort_by -> (field, direction), with the store's price fields. Every engine breaks ties on `name`,
# so pages never overlap. get_sort swaps in the market's price fields.
SORTS = {
	"price_low": ("effective_price", "asc"),
	"price_high": ("effective_price", "desc"),
	"name": ("display_name", "asc"),
	"new_arrival": ("modified", "desc"),
	"discount": ("discount_percent", "desc"),
}


class RemoteSearchEngine(SearchEngineBase):
	# The Search Engine option in Commera Settings, and the job that rebuilds this engine's indexes.
	NAME: str
	REBUILD_JOB: str

	def __init__(self, url=None, api_key=None, prefix=None):
		"""Connect with the given server details, or with those in Commera Settings."""
		settings = frappe.get_cached_doc("Commera Settings")
		self.client = self.make_client(url or settings.get("search_server_url"), api_key or get_api_key())
		prefix = prefix or settings.get("search_index_prefix") or frappe.local.site
		# Index names allow only [A-Za-z0-9_-] on every server; a site name carries dots.
		prefix = re.sub(r"[^A-Za-z0-9_-]", "_", prefix)
		self.products_uid = f"{prefix}_products"
		self.categories_uid = f"{prefix}_categories"

	# -- what a server's API must provide -------------------------------------------------------

	@classmethod
	@abstractmethod
	def make_client(cls, url, api_key): ...

	@classmethod
	@abstractmethod
	def check_connection(cls, url, api_key):
		"""Raise SearchServerError unless `url` answers and accepts `api_key`."""

	@abstractmethod
	def indexes_exist(self) -> bool: ...

	@abstractmethod
	def find_names(self, term, limit) -> tuple[list[str], list[str]]:
		"""The best product names and menu-entry names for `term`, in one round trip."""

	@abstractmethod
	def count_values(self, term, filters_by_field) -> list[dict[str, int]]:
		"""Value counts for each (field, clauses) pair, in one round trip."""

	@abstractmethod
	def find_page(self, term, clauses, page, page_length, sort) -> tuple[list[str], int]:
		"""One page of product names and the total match count. `sort` is a SORTS value or None."""

	@abstractmethod
	def count_matches(self, term, clauses) -> int: ...

	@abstractmethod
	def fetch_documents(self, names) -> list[dict]:
		"""The stored `card`, `size_items` and `market_prices` of each named product, in any order."""

	@abstractmethod
	def upsert(self, uid, documents): ...

	@abstractmethod
	def delete(self, uid, ids): ...

	@abstractmethod
	def rebuild_one(self, uid, doctype, names):
		"""Index `names` into a new index for `uid`, then put it in place of the old one."""

	@abstractmethod
	def drop_indexes(self): ...

	# -- reads ----------------------------------------------------------------------------------

	def can_rank(self, term):
		return bool((term or "").strip()) and self.index_exists()

	def index_exists(self):
		"""Whether both indexes are ready, memoized for this instance and remembered in the site cache.

		Only a cache miss asks the server, so a normal page load makes no extra request.
		"""
		cached = getattr(self, "index_exists_cache", None)
		if cached is None:
			cached = self.read_readiness()
			self.index_exists_cache = cached
		return cached

	def read_readiness(self):
		if not self.client.url or self.client.is_down():
			return False
		ready = frappe.cache.get_value(self.ready_key)
		if ready is None:
			try:
				ready = self.indexes_exist()
			except SearchServerError as error:
				frappe.logger("commera.search").warning(str(error))
				ready = False
			self.remember_readiness(ready)
		return ready

	def mark_unavailable(self):
		self.index_exists_cache = False

	def remember_readiness(self, ready):
		frappe.cache.set_value(self.ready_key, ready, expires_in_sec=READY_TTL if ready else NOT_READY_TTL)
		self.index_exists_cache = ready

	@property
	def ready_key(self):
		return f"commera_search_ready:{self.NAME}:{self.client.url}:{self.products_uid}"

	def typeahead(self, query, limit=6, *, indexable_only=False):
		if not self.can_rank(query):
			return empty_typeahead()
		product_names, category_names = self.find_names(query.strip(), limit)
		if indexable_only:
			product_names = self.find_page(
				query.strip(), filter_clauses({"indexable_only": True}, None), 1, limit, None
			)[0]
			hidden = set(noindex_names(CATEGORY_DOCTYPE))
			category_names = [name for name in category_names if name not in hidden]
		return {"product_names": product_names, "category_names": category_names, "corrected_words": {}}

	def facet_counts(self, filters):
		term = (filters.get("search") or "").strip()
		if not self.can_rank(term):
			return empty_facets()
		# One query per facet, each without its own filter: a shopper must be able to widen a selection.
		counts = self.count_values(
			term, [(field, filter_clauses(filters, drop_key)) for field, drop_key in FACETS.values()]
		)
		facets = dict(zip(FACETS, counts, strict=True))
		facets["size"] = dict(sorted(facets["size"].items(), key=lambda item: size_sort_key(item[0])))
		return facets

	def search_products(self, filters, page=1, page_length=30, sort_by="default"):
		term, clauses = grid_terms(filters)
		if not self.can_rank(term):
			return []
		names, total = self.find_page(term, clauses, page, page_length, get_sort(sort_by))
		# The listing asks for the count next; the grid answer already holds it.
		self.total_hits = (query_key(term, clauses), total)
		return names

	def search_count(self, filters):
		term, clauses = grid_terms(filters)
		if not self.can_rank(term):
			return 0
		key, total = getattr(self, "total_hits", (None, 0))
		if key == query_key(term, clauses):
			return total
		return self.count_matches(term, clauses)

	def hydrate_cards(self, names):
		card_by_name = {}
		market = get_price_market()
		for chunk in create_batch(list(names), BATCH_SIZE):
			for document in self.fetch_documents(chunk):
				# A server may drop a null field when it updates a document, so restore the missing keys.
				card = {**dict.fromkeys(CARD_COLUMNS), **document["card"], "sizes": document["size_items"]}
				if market != SHOP_WIDE:
					# find_names takes no filters, so typeahead drops the products the market cannot price here.
					if not (prices := (document.get("market_prices") or {}).get(market)):
						continue
					card.update(prices)
				card_by_name[card["name"]] = card
		return [card_by_name[name] for name in names if name in card_by_name]

	# -- writes ---------------------------------------------------------------------------------

	def index_doc(self, doctype, docname):
		self.index_docs(doctype, [docname])

	def index_docs(self, doctype, names):
		names = list(names)
		uid, documents = self.documents_for(doctype, names, PriceRead.begin().price_markets)
		if documents:
			self.upsert(uid, documents)
		indexed = {document["name"] for document in documents}
		if missing := [name for name in names if name not in indexed]:
			self.delete(uid, [document_id(name) for name in missing])

	def remove_doc(self, doctype, docname):
		self.delete(self.uid_for(doctype), [document_id(docname)])

	def uid_for(self, doctype):
		return self.products_uid if doctype == PRODUCT_DOCTYPE else self.categories_uid

	def documents_for(self, doctype, names, price_markets=None):
		"""The target index and its documents for `names`; a name that no longer qualifies yields none."""
		if doctype == PRODUCT_DOCTYPE:
			return self.products_uid, [
				product_document(record) for record in build_product_search_records(names, price_markets)
			]
		return self.categories_uid, [
			category_document(record) for record in build_category_search_records(names)
		]

	def enqueue_full_rebuild(self, deduplicate=False):
		return frappe.enqueue(
			self.REBUILD_JOB,
			queue="long",
			enqueue_after_commit=True,
			timeout=REBUILD_TIMEOUT,
			job_id=self.REBUILD_JOB if deduplicate else None,
			deduplicate=deduplicate,
		)

	def ensure_index_built(self):
		if not self.client.url or self.index_exists():
			return None
		if not frappe.db.exists(PRODUCT_DOCTYPE, {"is_published": 1}):
			return None
		return self.enqueue_full_rebuild(deduplicate=True)

	def rebuild(self):
		"""Build both indexes beside the live ones, then swap them in, so search keeps serving meanwhile."""
		started = frappe.utils.now()
		generation = index_generation()
		for doctype, filters in ((PRODUCT_DOCTYPE, {"is_published": 1}), (CATEGORY_DOCTYPE, {"enabled": 1})):
			names = frappe.get_all(doctype, filters=filters, pluck="name")
			self.rebuild_one(self.uid_for(doctype), doctype, names)
		self.remember_readiness(True)

		# Writes made during the build went to the old index, which the swap just dropped. Replay them.
		if changed := frappe.get_all(CATEGORY_DOCTYPE, filters={"modified": (">=", started)}, pluck="name"):
			self.index_docs(CATEGORY_DOCTYPE, changed)
		self.rewrite_products(started)
		rebuild_if_generation_changes(self, generation, self.REBUILD_JOB)

	def rewrite_products(self, started):
		"""Rewrite each product from fresh reads: a price save leaves the product's `modified` as is.
		No server API here writes conditionally, so a chunk can land over a newer job until the next rewrite."""
		refresh_snapshot()
		names = {
			*frappe.get_all(PRODUCT_DOCTYPE, filters={"is_published": 1}, pluck="name"),
			*frappe.get_all(PRODUCT_DOCTYPE, filters={"modified": (">=", started)}, pluck="name"),
		}
		for chunk in create_batch(sorted(names), BATCH_SIZE):
			self.index_docs(PRODUCT_DOCTYPE, chunk)

	def drop_index(self):
		self.drop_indexes()
		frappe.cache.delete_value(self.ready_key)
		self.index_exists_cache = None


def get_api_key():
	return frappe.utils.password.get_decrypted_password(
		"Commera Settings", "Commera Settings", "search_server_api_key", raise_exception=False
	)


def grid_terms(filters):
	return (filters.get("search") or "").strip(), filter_clauses(filters, None)


def query_key(term, clauses):
	return json.dumps([term, clauses], sort_keys=True)


def filter_clauses(filters, drop_key):
	"""SearchFilters as (operator, field, value) clauses on the request market, leaving out `drop_key`.
	The operators are "in" (any of a list, also on "id"), ">=", "<=" and "=", in each engine's syntax."""
	market = get_price_market()
	clauses = [] if market == SHOP_WIDE else [("in", "price_markets", [market])]
	if filters.get("indexable_only") and noindex_names(PRODUCT_DOCTYPE):
		clauses.append(("in", "id", [document_id(name) for name in indexable_product_names()]))
	for key, field in LIST_FILTERS.items():
		if key != drop_key and filters.get(key):
			clauses.append(("in", field, [str(value) for value in filters[key]]))
	# The ?category= tab scope is no facet, so it is never dropped.
	if filters.get("category_item_groups"):
		clauses.append(("in", "collections", [str(value) for value in filters["category_item_groups"]]))
	if min_price := flt(filters.get("min_price")):
		clauses.append((">=", price_field("effective_price", market), min_price))
	if max_price := flt(filters.get("max_price")):
		clauses.append(("<=", price_field("effective_price", market), max_price))
	if filters.get("has_discount"):
		clauses.append(("=", price_field("has_discount", market), 1))
	return clauses


def get_sort(sort_by):
	"""The SORTS value of `sort_by` on the request market's price fields, or None."""
	sort = SORTS.get(sort_by)
	if not sort or sort[0] not in MARKET_PRICE_FIELDS:
		return sort
	return price_field(sort[0], get_price_market()), sort[1]


def price_field(field, market):
	"""`field` of the store prices, or of a secondary market. Handles hold no `_`, so names stay unique."""
	return field if market == SHOP_WIDE else f"{field}_{market.replace('-', '_')}"


def market_price_fields(market_prices):
	"""The filterable price fields of each secondary market that prices the product."""
	fields = {"price_markets": [market for market in market_prices if market != SHOP_WIDE]}
	for market, prices in market_prices.items():
		if market == SHOP_WIDE:
			continue
		fields[price_field("effective_price", market)] = flt(prices.get("effective_price"))
		fields[price_field("discount_percent", market)] = flt(prices.get("discount_percent"))
		fields[price_field("has_discount", market)] = 1 if prices.get("has_discount") else 0
	return fields


def product_document(record):
	sizes = record["sizes"]
	card = record["detail"]
	return {
		"id": document_id(record["name"]),
		"name": record["name"],
		"title": record["title"],
		# Arabic keeps its own field: engines tokenize it with Arabic rules. Other languages ride in `content`.
		"title_ar": record["titles"].get("ar") or "",
		"content": record["content"],
		"item_group": record["item_group"],
		"collections": record["collections"],
		"brand": record["brand"],
		"color": record["color"],
		"sizes": [size["size"] for size in sizes if size.get("size")],
		"size_items": sizes,
		"display_name": card["display_name"],
		"modified": card["modified"] or "",
		"effective_price": flt(card.get("effective_price")),
		"discount_percent": flt(card.get("discount_percent")),
		"has_discount": 1 if card.get("has_discount") else 0,
		"card": card,
		"market_prices": record["market_prices"],
		**market_price_fields(record["market_prices"]),
	}


def category_document(record):
	# A remote engine has no market rows yet: market titles stay out of its documents.
	return {
		"id": document_id(record["name"]),
		**{key: value for key, value in record.items() if key != "market_titles"},
	}


def document_id(name):
	"""Search servers allow only [A-Za-z0-9_-] in ids, and doc names may hold spaces or slashes."""
	return hashlib.sha1(name.encode()).hexdigest()
