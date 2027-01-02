"""The storefront search contract. Callers talk to a SearchEngineBase; SqliteProductSearch is the default engine."""

from abc import ABC, abstractmethod
from typing import TypedDict

from frappe.search.sqlite_search import MIN_WORD_LENGTH

MIN_QUERY_LENGTH = MIN_WORD_LENGTH
MAX_QUERY_LENGTH = 200
MAX_QUERY_WORDS = 10

# The storefront product card. Every engine's hydrate_cards() and the frappe.qb grid fill these keys.
CARD_COLUMNS = (
	"name",
	"route",
	"item_style",
	"display_name",
	"attribute_value",
	"brand",
	"is_stock_item",
	"item_name",
	"variant_item_code",
	"image",
	"hover_image",
	"item_group",
	"color",
	"default_price",
	"sale_price",
	"effective_price",
	"discount_percent",
	"has_discount",
	"sale_end_date",
	"modified",
)


class SearchFilters(TypedDict, total=False):
	"""The listing filters (see www/products/list.get_selected_filters). Each facet list holds selected values."""

	search: str
	category: str
	category_collections: list[str]
	subcategory_collections: list[str]
	brands: list[str]
	colors: list[str]
	sizes: list[str]
	options: dict[str, list[str]]
	min_price: float
	max_price: float
	has_discount: bool


class TypeaheadHits(TypedDict):
	"""Ranked product and menu-entry names for a partly typed query, plus any spelling corrections."""

	product_names: list[str]
	category_names: list[str]
	# Typed word -> the word the engine searched for instead. Empty when the engine corrects nothing.
	corrected_words: dict[str, str]


# Facet -> {value: product count}. The facets are brand, color, size and category (the item group).
FacetCounts = dict[str, dict[str, int]]


class SearchEngineBase(ABC):
	"""What the storefront needs from a search engine. Price sorts, price filters and cards use the
	request market's card prices, and every read leaves out a product that market cannot price."""

	# -- reads ----------------------------------------------------------------------------------

	@abstractmethod
	def can_rank(self, term: str) -> bool:
		"""Whether this engine can serve `term` in the request's market. When False, frappe.qb serves it."""

	@abstractmethod
	def typeahead(self, query: str, limit: int = 6) -> TypeaheadHits:
		"""The best products and menu entries for a query that the shopper is still typing."""

	@abstractmethod
	def facet_counts(self, filters: SearchFilters) -> FacetCounts:
		"""Sidebar counts for a text search. Each facet is narrowed by every other selected filter."""

	@abstractmethod
	def search_products(
		self, filters: SearchFilters, page: int = 1, page_length: int = 30, sort_by: str = "default"
	) -> list[str]:
		"""One page of variant names for a text search, in display order.

		`sort_by` is default (relevance), price_low, price_high, name, new_arrival or discount.
		"""

	@abstractmethod
	def search_count(self, filters: SearchFilters) -> int:
		"""Exact total for search_products(), for pagination."""

	@abstractmethod
	def hydrate_cards(self, names: list[str]) -> list[dict]:
		"""Card dicts with CARD_COLUMNS and `sizes`, in `names` order, with the request market's prices."""

	@abstractmethod
	def index_exists(self) -> bool:
		"""Whether the index is built and ready to serve reads."""

	def mark_unavailable(self) -> None:
		"""A read failed, so serve the rest of this request from frappe.qb. A local index never fails so."""
		return None

	# -- writes ---------------------------------------------------------------------------------

	@abstractmethod
	def index_doc(self, doctype: str, docname: str) -> None:
		"""Re-index one doc, or remove it when it no longer qualifies."""

	@abstractmethod
	def index_docs(self, doctype: str, names: list[str]) -> None:
		"""Re-index many docs, removing those that no longer qualify."""

	@abstractmethod
	def remove_doc(self, doctype: str, docname: str) -> None:
		"""Drop one doc from the index."""

	@abstractmethod
	def enqueue_full_rebuild(self, deduplicate: bool = False):
		"""Enqueue a rebuild that keeps the live index serving until the new one is ready."""

	@abstractmethod
	def ensure_index_built(self):
		"""Enqueue a build when the index is missing or a build was interrupted. Otherwise do nothing."""


def empty_typeahead() -> TypeaheadHits:
	return {"product_names": [], "category_names": [], "corrected_words": {}}


def empty_facets() -> FacetCounts:
	return {"brand": {}, "color": {}, "size": {}, "category": {}}


def is_query_too_short(query):
	return len((query or "").strip()) < MIN_QUERY_LENGTH


def bound_search_query(query: str | None) -> str:
	"""Bound storefront search queries in character length and word count."""
	text = (query or "").strip()[:MAX_QUERY_LENGTH]
	words = text.split()
	if len(words) > MAX_QUERY_WORDS:
		return " ".join(words[:MAX_QUERY_WORDS])
	return text.strip()
