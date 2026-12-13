import frappe
from frappe import _
from frappe.utils import create_batch
from frappe.utils.caching import redis_cache
from frappe.utils.data import cint, cstr, flt, sha256_hash

from commera.api.admin.catalog import DEFAULT_OPTION_ATTRIBUTE, DEFAULT_OPTION_VALUE, DEFAULT_SIZE_VALUE
from commera.base_prices import get_sales_units, memoize_public_rates
from commera.localization import get_localization, translate
from commera.localization.market_prices import MarketPrices
from commera.plugin_events import get_ecommerce_warehouse, get_listed_items
from commera.product_collections import (
	get_first_collections,
	get_subcategory_collections,
	product_in_collection,
)
from commera.product_detail import get_option_label, get_product_detail
from commera.sdk.types import (
	CatalogItem,
	Collection,
	FacetValue,
	PriceFacet,
	Product,
	ProductCard,
	ProductOption,
	ProductPage,
	SearchResults,
	Typeahead,
)
from commera.search.facets import get_listing_facet_counts, get_price_range
from commera.search.price_markets import rates_by_item_code
from commera.search.record_builder import sizes_for_variants
from commera.search.typeahead import get_typeahead as get_search_typeahead
from commera.shop_data import translate_categories
from commera.swatches import get_swatch_map
from commera.utils import (
	IN_CLAUSE_CHUNK_SIZE,
	get_available_stocks,
	get_product_list,
	get_quantity_available,
	get_total_product_count,
)
from commera.www.products.details import get_recommended_products

__all__ = [
	"SORT_KEYS",
	"get_collection",
	"get_items",
	"get_listing_collection",
	"get_product",
	"get_product_cards_for",
	"get_recommendations",
	"get_subcollection",
	"get_typeahead",
	"list_brands",
	"list_collections",
	"list_products",
	"search",
]

SORT_KEYS = ("default", "price_low", "price_high", "name", "new_arrival", "discount")
MAX_PAGE_SIZE = 48
FACETS_CACHE_PREFIX = "commera:storefront_facets:"
FACETS_CACHE_SECONDS = 5 * 60
PRODUCT_DOCTYPE = "Style Attribute Variant"
PRODUCT_CONTENT_FIELDS = ("display_name", "description", "meta_title", "meta_description")
COLLECTION_FILTERS = {"enabled": 1, "route_slug": ("is", "set")}
COLLECTION_FIELDS = [
	"name",
	"route_slug",
	"title",
	"og_image",
	"meta_title",
	"meta_description",
	"noindex",
	"modified",
]


def get_items(item_codes: list[str]) -> dict[str, CatalogItem]:
	"""`price` is what a shopper pays in the request's market, None for an item it does not sell.
	`list_price` is the crossed-out price: None unless above `price`. A non-Item code is left out."""
	frappe.has_permission("Item", ptype="read", throw=True)
	items = {}
	for item_code_chunk in create_batch(
		list({cstr(item_code) for item_code in item_codes}), IN_CLAUSE_CHUNK_SIZE
	):
		items.update(read_items(item_code_chunk))
	return items


def read_items(item_codes: list[str]) -> dict[str, CatalogItem]:
	rows = frappe.get_all(
		"Item", filters={"name": ["in", item_codes]}, fields=["name", "item_name", "variant_of"]
	)
	found_codes = [row.name for row in rows]
	if not found_codes:
		return {}

	listed_items = get_listed_items(found_codes)
	prices = MarketPrices.current()
	sale_rates, compare_at_rates = prices.get_base_rates(found_codes)
	units = get_sales_units(found_codes)
	warehouse = get_ecommerce_warehouse()
	# get_available_stocks reads a missing warehouse as one literally named "website_warehouse".
	stocks = get_available_stocks(found_codes, warehouse) if warehouse else {}

	return {
		row.name: {
			"item_code": row.name,
			"title": row.item_name,
			"product": row.variant_of or row.name,
			"is_listed": row.name in listed_items,
			**get_item_prices(prices, sale_rates.get(row.name), compare_at_rates.get(row.name)),
			"unit": units.get(row.name),
			"currency": prices.currency,
			"available_qty": flt(stocks.get(row.name, {}).get("stock_qty")),
			"unlimited": bool(stocks.get(row.name, {}).get("unlimited")),
		}
		for row in rows
	}


def get_item_prices(prices: MarketPrices, sale: float | None, compare_at: float | None) -> dict:
	# An item on neither list has no price, in the primary market too.
	price = None if sale is None and compare_at is None else prices.price(sale, compare_at)
	return {"price": price, "list_price": prices.compare_at(price, compare_at)}


# Shopper reads: published products only, the same for every caller, so they need no permission.


def list_products(
	collection: str | None = None,
	query: str | None = None,
	brands: list[str] | None = None,
	colors: list[str] | None = None,
	sizes: list[str] | None = None,
	min_price: float | None = None,
	max_price: float | None = None,
	on_sale: bool = False,
	sort: str = "default",
	page: int = 1,
	page_size: int = 24,
	subcategories: list[str] | None = None,
) -> ProductPage:
	"""One page of published products, as the storefront grid lists them, with the facets of the whole
	result. `collection` is a collection handle; an unknown one raises DoesNotExistError."""
	if sort not in SORT_KEYS:
		frappe.throw(_("Sort must be one of {0}.").format(", ".join(SORT_KEYS)))
	page, page_size = max(cint(page), 1), min(max(cint(page_size), 1), MAX_PAGE_SIZE)
	filters = {
		"subcategory_collections": get_subcategory_collections(list(subcategories or [])),
		"search": cstr(query).strip(),
		"brands": list(brands or []),
		"colors": list(colors or []),
		"sizes": list(sizes or []),
		"has_discount": bool(on_sale),
		"category": "",
		**(get_collection_filters(collection) if collection else {}),
		**({"min_price": flt(min_price)} if min_price is not None else {}),
		**({"max_price": flt(max_price)} if max_price is not None else {}),
	}

	with memoize_public_rates():
		from commera import utils as commera_utils

		cards, total = commera_utils.get_product_list_with_total(
			filters=filters, page=page, page_length=page_size, sort_by=sort
		)
		if total is None:
			if page == 1 and len(cards) < page_size:
				total = len(cards)
			else:
				total = get_total_product_count(filters=filters)
		return {
			"products": get_product_cards(cards),
			"total": total,
			"page": page,
			"page_size": page_size,
			"facets": {**get_facets(filters), "price": get_market_price_facet()},
		}


def search(query: str, page: int = 1, page_size: int = 24, sort: str = "default", **filters) -> SearchResults:
	query = cstr(query).strip()
	if not query:
		page, page_size = max(cint(page), 1), min(max(cint(page_size), 1), MAX_PAGE_SIZE)
		return {
			"query": query,
			"products": [],
			"total": 0,
			"page": page,
			"page_size": page_size,
			"facets": {
				"brands": [],
				"colors": [],
				"sizes": [],
				"price": get_market_price_facet(),
			},
		}
	return {
		"query": query,
		**list_products(query=query, page=page, page_size=page_size, sort=sort, **filters),
	}


def get_typeahead(query: str, limit: int = 6) -> Typeahead:
	with memoize_public_rates():
		typeahead = get_search_typeahead(query, limit)
		return {
			"query": typeahead["query"],
			"corrected_query": typeahead["corrected_query"],
			"products": get_product_cards(typeahead["products"]),
			"categories": [{"title": link["label"], "url": link["url"]} for link in typeahead["categories"]],
		}


def get_recommendations(handle: str, limit: int = 8) -> list[ProductCard]:
	product_variant = frappe.db.get_value(
		"Style Attribute Variant",
		{"route": cstr(handle), "is_published": 1},
		["item_group", "configurator"],
		as_dict=True,
	)
	if not product_variant:
		return []
	with memoize_public_rates():
		return get_product_cards(
			get_recommended_products(product_variant, limit=min(max(cint(limit), 1), MAX_PAGE_SIZE))
		)


def get_product_cards_for(item_codes: list[str] | None = None, limit: int = 8) -> list[ProductCard]:
	item_codes = [cstr(code) for code in item_codes or [] if code]
	with memoize_public_rates():
		if not item_codes:
			return get_product_cards(get_product_list(page_length=min(max(cint(limit), 1), MAX_PAGE_SIZE)))
		published_codes = frappe.get_all(
			"Style Attribute Variant", filters={"name": ("in", item_codes), "is_published": 1}, pluck="name"
		)
		if not published_codes:
			return []
		cards_by_name = {
			card["name"]: card
			for card in get_product_list(product_list=published_codes, page_length=len(published_codes))
		}
		return get_product_cards([cards_by_name[code] for code in item_codes if code in cards_by_name])


def list_brands() -> list[dict]:
	brand = frappe.qb.DocType("Brand")
	item = frappe.qb.DocType("Item")
	return (
		frappe.qb.from_(brand)
		.join(item)
		.on(item.brand == brand.name)
		.select(brand.name, brand.image)
		.where(item.disabled == 0)
		.distinct()
		.orderby(brand.name)
		.run(as_dict=True)
	)


def get_facets(filters: dict) -> dict[str, list[FacetValue]]:
	# The price filters read the market's sale price list.
	key = frappe.as_json({"filters": filters, "prices": MarketPrices.current().cache_key})
	cache_key = f"{FACETS_CACHE_PREFIX}{sha256_hash(key)}"
	facets = frappe.cache.get_value(cache_key)
	if facets is None:
		facets = {key: get_facet_values(counts) for key, counts in get_listing_facet_counts(filters).items()}
		frappe.cache.set_value(cache_key, facets, expires_in_sec=FACETS_CACHE_SECONDS)
	return facets


def get_market_price_facet() -> PriceFacet:
	from commera.b2b.settings import should_hide_prices

	prices = MarketPrices.current()
	if should_hide_prices():
		return {"min": 0.0, "max": 0.0, "currency": prices.currency, "price_hidden": True}
	facet = get_price_facet(prices.sale_price_list, prices.compare_at_price_list)
	return {**facet, "currency": prices.currency}


@redis_cache(ttl=FACETS_CACHE_SECONDS)
def get_price_facet(sale_price_list: str | None, compare_at_price_list: str | None = None) -> dict:
	price_range = get_price_range(sale_price_list, compare_at_price_list)
	return {"min": flt(price_range.get("min_price")), "max": flt(price_range.get("max_price"))}


def get_facet_values(counts: dict[str, int]) -> list[FacetValue]:
	return [{"value": value, "count": count} for value, count in counts.items()]


def get_product(handle: str, size: str | None = None) -> Product | None:
	"""A published product by its route, or None. `size` picks `selected_variant_id`, as `?size=` does."""
	detail = get_product_detail(cstr(handle), cstr(size) or None)
	if not detail:
		return None

	from commera.b2b.pricing import get_item_moqs, get_volume_pricing_tiers
	from commera.b2b.settings import is_b2b_enabled, should_hide_prices

	product_variant, item = detail["product_variant"], detail["product"]
	prices = MarketPrices.current()
	hide_prices = should_hide_prices()
	variants = get_variants(prices, detail["available_sizes"], hide_prices=hide_prices)
	if is_b2b_enabled() and not hide_prices and variants:
		item_codes = [variant["id"] for variant in variants]
		moqs = get_item_moqs(item_codes)
		tiers = get_volume_pricing_tiers(item_codes, currency=prices.currency)
		for variant in variants:
			variant["min_order_qty"] = moqs.get(variant["id"], 0.0)
			variant["volume_pricing"] = tiers.get(variant["id"], [])
	prices_paid = [variant["price"] for variant in variants if variant["price"] is not None]
	content = get_product_content(product_variant, item)
	title = content["display_name"] or item.item_name
	result = {
		"id": product_variant.name,
		"handle": product_variant.route,
		"title": title,
		"vendor": item.brand,
		"color": get_option_color(product_variant.attribute_value),
		"description_html": content["description"],
		"images": detail["images"],
		"collection": get_product_collection(product_variant.configurator),
		"currency": prices.currency,
		# No price for a product the market does not sell or when B2B hides prices from guests.
		"price": None if hide_prices else min(prices_paid, default=None),
		"unit": get_shared_unit(variant["unit"] for variant in variants),
		"available": any(variant["available"] for variant in variants),
		"options": get_options(product_variant, detail["available_sizes"], detail["option_names"]),
		"variants": variants,
		"selected_variant_id": (detail["selected_item"] or {}).get("item_code"),
		"rating": {
			"average": flt(product_variant.average_rating),
			"count": cint(product_variant.review_count),
		},
		"seo": get_seo(content["meta_title"], title, content["meta_description"], product_variant.noindex),
		"updated_at": str(product_variant.modified),
	}
	if hide_prices:
		result["price_hidden"] = True
	return result


def list_collections(menu_only: bool = True) -> list[Collection]:
	if not menu_only:
		return get_collection_shapes(
			frappe.get_all(
				"Commera Collection",
				filters=COLLECTION_FILTERS,
				fields=COLLECTION_FIELDS,
				order_by="title asc",
			)
		)

	from commera.shop_data import get_storefront_menu

	tabs = [node["collection"] for node in get_storefront_menu() if node["link_type"] == "Collection"]
	rows = {
		row.name: row
		for row in frappe.get_all(
			"Commera Collection",
			filters={**COLLECTION_FILTERS, "name": ("in", tabs)},
			fields=COLLECTION_FIELDS,
		)
	}
	return get_collection_shapes([rows[name] for name in dict.fromkeys(tabs) if name in rows])


def get_collection(handle: str) -> Collection | None:
	rows = frappe.get_all(
		"Commera Collection",
		filters={**COLLECTION_FILTERS, "route_slug": cstr(handle)},
		fields=COLLECTION_FIELDS,
		limit=1,
	)
	return get_collection_shapes(rows)[0] if rows else None


def get_subcollection(subcategory: str | None) -> Collection | None:
	subcategory = cstr(subcategory)
	if not subcategory or "," in subcategory:
		return None
	return get_collection(subcategory) or get_collection(
		frappe.db.get_value("Commera Collection", {"enabled": 1, "title": subcategory}, "route_slug") or ""
	)


def get_listing_collection(handle: str | None, product: str) -> Collection | None:
	name = handle and frappe.db.get_value(
		"Commera Collection", {**COLLECTION_FILTERS, "route_slug": cstr(handle)}
	)
	if not name or not product_in_collection(product, [name]):
		return None
	return get_collection(handle)


def get_collection_filters(handle: str) -> dict:
	name = frappe.db.get_value("Commera Collection", {**COLLECTION_FILTERS, "route_slug": cstr(handle)})
	if not name:
		frappe.throw(_("Collection {0} not found").format(handle), frappe.DoesNotExistError)
	return {"category": handle, "category_collections": [name]}


def get_collection_shapes(rows: list) -> list[Collection]:
	for row in rows:
		row.label = row.title
	translated = translate_categories(rows)
	return [get_collection_shape(row, fields) for row, fields in zip(rows, translated, strict=True)]


def get_collection_shape(row, translated: dict) -> Collection:
	return {
		"handle": row.route_slug,
		"title": translated["label"],
		"description": "",
		"image": row.og_image,
		"seo": get_seo(
			translated["meta_title"], translated["label"], translated["meta_description"], row.noindex
		),
		"updated_at": str(row.modified),
	}


def get_seo(meta_title: str | None, title: str, meta_description: str | None, noindex) -> dict:
	# `custom_title` lets a theme keep a set meta title that happens to equal the title.
	return {
		"title": meta_title or title,
		"custom_title": bool(meta_title),
		"description": meta_description or "",
		"noindex": bool(noindex),
	}


def get_product_cards(cards: list[dict]) -> list[ProductCard]:
	from commera.b2b.settings import should_hide_prices

	item_codes = [size["item_code"] for card in cards for size in card["sizes"]]
	stock = get_available_stocks(item_codes, get_ecommerce_warehouse())
	prices = MarketPrices.current()
	hide_prices = should_hide_prices()
	# A size is for sale with both a market price and stock.
	unpriced = prices.get_unavailable(item_codes)
	sellable = {code for code in item_codes if code not in unpriced and stock.get(code, {}).get("in_stock")}
	units = get_sales_units(item_codes)
	# utils.shape_product_cards titles every grid's cards; only a hand-built card lacks one.
	set_product_titles([card for card in cards if "title" not in card])
	return [get_product_card(card, sellable, prices, units, hide_prices=hide_prices) for card in cards]


def get_product_card(
	card: dict, sellable: set[str], prices: MarketPrices, units: dict[str, str], *, hide_prices: bool = False
) -> ProductCard:
	# shape_product_cards leaves no price on a product the market does not sell.
	raw_price = flt(card["effective_price"]) if card["effective_price"] is not None else None
	price = None if hide_prices else raw_price
	# default_price is the compare-at rate of the size with the card price: crossed out only above it.
	compare_at = None if hide_prices else (card["default_price"] if cint(card["has_discount"]) else None)
	result = {
		"id": card["name"],
		"handle": card["route"],
		"title": card["title"],
		"vendor": card["brand"],
		"product_type": card["item_group"],
		"color": get_option_color(card["attribute_value"]),
		"image": card["image"],
		"hover_image": card["hover_image"],
		"currency": prices.currency,
		"price": price,
		"compare_at_price": prices.compare_at(price, compare_at),
		"unit": get_shared_unit(units.get(size["item_code"]) for size in card["sizes"]),
		"available": raw_price is not None and any(size["item_code"] in sellable for size in card["sizes"]),
		"rating": {"average": flt(card["average_rating"]), "count": cint(card["review_count"])},
		"updated_at": card["modified"],
	}
	if hide_prices:
		result["price_hidden"] = True
	return result


def get_product_content(product_variant, item) -> dict[str, str]:
	# The product page shows its Item's description, translated as the product's own field.
	source = {**product_variant.as_dict(), "description": item.description}
	return translate_products([source], PRODUCT_CONTENT_FIELDS)[0]


def translate_products(
	product_variants: list, fields: tuple[str, ...] = ("display_name",)
) -> list[dict[str, str]]:
	"""Product `fields` in the request language. Cards and the product page share it, so titles always match."""
	translated = translate(product_variants, list(fields), get_localization(), doctype=PRODUCT_DOCTYPE)
	return [{field: value.value for field, value in values.items()} for values in translated]


def set_product_titles(rows: list[dict]) -> list[dict]:
	"""Set each product row's `title`: its `display_name` in the request language, else its `item_name`.
	The legacy pages and the summer theme read titles here, so they match the SDK's cards."""
	for row, content in zip(rows, translate_products(rows), strict=True):
		row["title"] = content["display_name"] or row.get("item_name") or ""
	return rows


def get_variants(prices: MarketPrices, sizes: list[dict], *, hide_prices: bool = False) -> list[dict]:
	if sizes and all("sale_rate" in size and "compare_at_rate" in size and "unit" in size for size in sizes):
		return [
			get_variant(
				prices, size, size["sale_rate"], size["compare_at_rate"], size["unit"], hide_prices=hide_prices
			)
			for size in sizes
		]
	item_codes = [size["item_code"] for size in sizes]
	compare_at_rates, sale_rates, _sale_ends = rates_by_item_code(
		item_codes, prices.compare_at_price_list, prices.sale_price_list
	)
	units = get_sales_units(item_codes)
	return [
		get_variant(
			prices,
			size,
			sale_rates.get(size["item_code"]),
			compare_at_rates.get(size["item_code"]),
			units.get(size["item_code"]),
			hide_prices=hide_prices,
		)
		for size in sizes
	]


def get_shared_unit(units) -> str | None:
	"""The one unit every size is sold in, else None: a mixed label would mislead."""
	shared = set(units)
	return shared.pop() if len(shared) == 1 else None


def get_variant(
	prices: MarketPrices,
	size: dict,
	sale: float | None,
	compare_at: float | None,
	unit: str | None,
	*,
	hide_prices: bool = False,
) -> dict:
	raw_price = prices.price(sale, compare_at)
	price = None if hide_prices else raw_price
	stock = size["stock_detail"]
	result = {
		"id": size["item_code"],
		"title": translate_term(size["size"]),
		"size": size["size"],
		"price": price,
		"compare_at_price": None if hide_prices else prices.compare_at(price, compare_at),
		"unit": unit,
		"available": raw_price is not None and bool(stock.get("in_stock")),
		"quantity_available": get_quantity_available(stock),
	}
	if hide_prices:
		result["price_hidden"] = True
	return result


def get_option_color(attribute_value: str) -> str | None:
	# A product without colours has the placeholder option "Standard": themes must not print it after the title.
	return None if attribute_value == DEFAULT_OPTION_VALUE else translate_term(attribute_value)


def get_options(product_variant, sizes: list[dict], option_names: list[str]) -> list[ProductOption]:
	"""The colour axis links sibling products; the size axis picks a variant. Fallback axes stay hidden."""
	options = []
	attribute = (
		frappe.get_cached_value(
			"Style Attribute Configurator", product_variant.configurator, "item_attribute"
		)
		if product_variant.configurator
		else None
	)
	if attribute and attribute != DEFAULT_OPTION_ATTRIBUTE:
		options.append(
			{"name": translate_term(attribute), "values": get_sibling_values(product_variant, sizes)}
		)
	if len(sizes) > 1 or (sizes and sizes[0]["size"] != DEFAULT_SIZE_VALUE):
		values = [{"name": translate_term(size["size"]), "value": size["size"]} for size in sizes]
		options.append(
			{"name": get_option_label(option_names, get_localization().language.code), "values": values}
		)
	return options


def get_sibling_values(product_variant, current_sizes: list[dict] | None = None) -> list[dict]:
	siblings = frappe.get_all(
		"Style Attribute Variant",
		filters={"configurator": product_variant.configurator, "is_published": 1},
		fields=["name", "route", "attribute_value"],
		order_by="idx asc, attribute_value asc",
	)
	current_stock = (
		{size["item_code"]: size["stock_detail"] for size in current_sizes if "stock_detail" in size}
		if current_sizes
		else {}
	)
	other_names = [s.name for s in siblings if s.name != product_variant.name]
	sizes_by_variant = sizes_for_variants(other_names) if other_names else {}
	if current_sizes is not None:
		sizes_by_variant[product_variant.name] = current_sizes
	else:
		sizes_by_variant.update(sizes_for_variants([product_variant.name]))
	other_codes = [
		size["item_code"]
		for name, sizes in sizes_by_variant.items()
		if name != product_variant.name
		for size in sizes
		if size["item_code"] not in current_stock
	]
	stock = {
		**current_stock,
		**(get_available_stocks(other_codes, get_ecommerce_warehouse()) if other_codes else {}),
	}
	swatches = get_swatch_map()
	return [
		{
			"name": translate_term(sibling.attribute_value),
			"value": sibling.attribute_value,
			"handle": sibling.route,
			"selected": sibling.name == product_variant.name,
			"available": any(
				stock.get(size["item_code"], {}).get("in_stock")
				for size in sizes_by_variant.get(sibling.name, [])
			),
			"swatch": swatches.get(sibling.attribute_value),
		}
		for sibling in siblings
	]


def translate_term(term: str | None) -> str | None:
	# Option names and values are shared terms: one Frappe Translation covers every product.
	return _(term, lang=get_localization().language.code) if term else term


def get_product_collection(product: str | None) -> dict | None:
	collection = get_first_collections([product]).get(product) if product else None
	return {"handle": collection["handle"], "title": collection["title"]} if collection else None
