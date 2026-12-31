from math import ceil
from urllib.parse import urlencode

import frappe
from frappe import _
from frappe.utils.data import cint, cstr, flt

from commera.catalog.option_filters import get_option_params, get_selected_options
from commera.localization.market_prices import MarketPrices
from commera.sdk import catalog
from commera.sdk.format import money, url
from commera.storefront.cache import (
	ALLOWED_CACHED_PAGE_SIZES,
	CATALOG_READ_DOMAINS,
	MAX_CACHED_PAGE,
	_locale_context,
	get_epoch_cached,
)

PAGE_SIZE = 24
LIST_FILTERS = ("sizes", "colors", "brands")


class ProductListing:
	"""The product listing a shopper's URL asks for: its filters, its products, and the URL of every change.
	Each kind of theme shapes this for its own pages, so a listing link works on all of them."""

	def __init__(
		self,
		form: dict,
		*,
		base_path: str = "/products",
		allow_search: bool = True,
		allow_collection: bool = True,
		page_size: int = PAGE_SIZE,
	):
		category = form.get("category") if allow_collection else None
		self.path = url(base_path)
		self.page_size = page_size
		self.query = cstr(form.get("search")).strip() if allow_search else ""
		self.collection = catalog.get_collection(category) if category else None
		self.is_collection_missing = bool(category and not self.collection)
		self.subcategory = cstr(form.get("subcategory")) if allow_collection else ""
		self.subcollection = catalog.get_subcollection(self.subcategory) if allow_collection else None
		self.sort_options = get_sort_options(bool(self.query))
		self.selected = get_selected_filters(form)
		sort = form.get("sort_by")
		self.selected.sort_by = sort if sort in dict(self.sort_options) else self.sort_options[0][0]
		self.page = max(cint(form.get("page")), 1)

	@property
	def collection_handle(self) -> str | None:
		return self.collection["handle"] if self.collection else None

	@property
	def subcategories(self) -> list[str]:
		return [value for value in self.subcategory.split(",") if value]

	def get_results(self) -> dict:
		arguments = {
			"brands": self.selected.brands,
			"colors": self.selected.colors,
			"sizes": self.selected.sizes,
			"options": self.selected.options,
			"min_price": self.selected.min,
			"max_price": self.selected.max,
			"on_sale": self.selected.has_discount,
			"sort": self.selected.sort_by,
			"page": self.page,
			"page_size": self.page_size,
		}
		if self.query:
			return catalog.search(self.query, **arguments)
		return list_products(self.collection_handle, self.subcategories, arguments)

	def get_last_page(self, total: int) -> int:
		return ceil(total / self.page_size)

	def get_url(self, **overrides) -> str:
		"""This listing's URL with some parameters changed; any change but a page goes back to page one."""
		values = {
			"search": self.query,
			"category": self.collection_handle,
			"subcategory": self.subcategory,
			**{key: ",".join(self.selected[key]) for key in LIST_FILTERS},
			**get_option_params(self.selected.options),
			"min": self.selected.min,
			"max": self.selected.max,
			"has_discount": "1" if self.selected.has_discount else None,
			"sort_by": self.selected.sort_by if self.selected.sort_by != self.sort_options[0][0] else None,
			**overrides,
		}
		if values.get("page") == 1:
			values["page"] = None
		query_string = urlencode({key: value for key, value in values.items() if value not in (None, "")})
		return f"{self.path}?{query_string}" if query_string else self.path

	def get_reset_url(self, **overrides) -> str:
		filters = (*LIST_FILTERS, *get_option_params(self.selected.options), "min", "max", "has_discount")
		return self.get_url(**dict.fromkeys(filters), **overrides)

	def get_chips(self, currency: str) -> list[dict]:
		"""Every applied filter, with the URL that removes it."""
		values_by_filter = {
			**{key: self.selected[key] for key in LIST_FILTERS},
			**{key: value.split(",") for key, value in get_option_params(self.selected.options).items()},
		}
		chips = [
			{"key": key, "label": value, "url": self.get_url_without(key, values, value)}
			for key, values in values_by_filter.items()
			for value in values
		]
		if self.selected.min is not None or self.selected.max is not None:
			message, amounts = get_price_message(self.selected)
			label = message.format(*(money(amount, currency) for amount in amounts))
			chips.append({"key": "price", "label": label, "url": self.get_url(min=None, max=None)})
		if self.selected.has_discount:
			chips.append(
				{"key": "has_discount", "label": _("On sale"), "url": self.get_url(has_discount=None)}
			)
		return chips

	def get_url_without(self, key: str, values: list[str], removed: str) -> str:
		return self.get_url(**{key: ",".join(value for value in values if value != removed)})


def get_sort_options(is_search: bool) -> list[tuple[str, str]]:
	options = [
		("new_arrival", _("Newest")),
		("price_low", _("Price, low to high")),
		("price_high", _("Price, high to low")),
		("discount", _("Biggest discount")),
		("name", _("Name")),
	]
	return [("default", _("Relevance")), *options] if is_search else options


def get_selected_filters(form: dict) -> frappe._dict:
	return frappe._dict(
		{key: [value for value in cstr(form.get(key)).split(",") if value] for key in LIST_FILTERS},
		options=get_selected_options(form),
		min=flt(form.get("min")) if form.get("min") else None,
		max=flt(form.get("max")) if form.get("max") else None,
		has_discount=form.get("has_discount") == "1",
	)


def get_price_message(selected: dict) -> tuple[str, list[float]]:
	"""The words of the chosen price range, and the amounts that go into them."""
	if selected.max is None:
		return _("From {0}"), [selected.min]
	if selected.min is None:
		return _("Up to {0}"), [selected.max]
	return _("{0} to {1}"), [selected.min, selected.max]


def list_products(collection_handle: str | None, subcategories: list[str], arguments: dict) -> dict:
	def compute():
		return catalog.list_products(collection=collection_handle, subcategories=subcategories, **arguments)

	if not is_cacheable(arguments):
		return compute()
	key_parts = (
		_locale_context(),
		collection_handle,
		tuple(subcategories),
		tuple(arguments["brands"]),
		tuple(arguments["colors"]),
		tuple(arguments["sizes"]),
		tuple(sorted(get_option_params(arguments["options"]).items())),
		bool(arguments["on_sale"]),
		arguments["sort"],
		arguments["page"],
		arguments["page_size"],
	)
	return get_epoch_cached(
		"listing_page",
		key_parts,
		CATALOG_READ_DOMAINS,
		compute,
		ttl=60,
		should_cache=lambda result: bool(result["products"]),
	)


def is_cacheable(arguments: dict) -> bool:
	"""Price bounds and deep pages have unbounded keys, and wholesale prices belong to one buyer."""
	return (
		arguments["min_price"] is None
		and arguments["max_price"] is None
		and arguments["page"] <= MAX_CACHED_PAGE
		and arguments["page_size"] in ALLOWED_CACHED_PAGE_SIZES
		and not MarketPrices.current().wholesale
	)
