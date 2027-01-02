"""The product grid: which products a listing shows, in what order, and the cards it draws."""

import frappe
from frappe.query_builder import Criterion, DocType
from frappe.query_builder.functions import Count
from frappe.utils import cint, cstr
from pypika import Order, Table
from pypika.analytics import Count as WindowCount
from pypika.terms import ExistsCriterion, Field, Star, ValueWrapper

from commera.catalog.card_prices import card_discount_percent
from commera.catalog.collection_products import CATEGORY, variant_in_categories
from commera.catalog.option_filters import sells_options
from commera.localization.content import SHOP_WIDE
from commera.localization.languages import StorefrontLanguages
from commera.localization.market_prices import MarketPrices
from commera.search import query as search_query
from commera.search.engine import CARD_COLUMNS, bound_search_query
from commera.search.record_builder import images_for_variants, sizes_for_variants
from commera.search.translations import TITLE_FIELDS, get_search_languages, get_search_markets

# Grid sorts and filters on the card price: these need the price inside the grid query.
PRICE_SORTS = ("price_low", "price_high", "discount")
PRICE_FILTERS = ("has_discount", "min_price", "max_price")


def get_product_list(filters=None, product_list=None, page=1, page_length=30, sort_by="default"):
	"""Storefront product grid: FTS-ranked when a rankable term is searched, frappe.qb otherwise."""
	cards, _total = get_product_list_with_total(
		filters=filters,
		product_list=product_list,
		page=page,
		page_length=page_length,
		sort_by=sort_by,
		include_total=False,
	)
	return cards


def get_product_list_with_total(
	filters=None,
	product_list=None,
	page=1,
	page_length=30,
	sort_by="default",
	*,
	include_total: bool = True,
) -> tuple[list[dict], int | None]:
	"""Return `(cards, total_or_none)` where total is computed via window count on the qb grid."""
	from commera.search.engine_cache import get_search_engine

	if product_list is not None or search_query.use_qb_fallback(filters):
		return get_product_list_qb_with_total(
			filters, product_list, page, page_length, sort_by, include_total=include_total
		)

	total = None
	if filters.get("options"):
		ranked_names = search_query.get_matched_products(filters, sort_by)
		if ranked_names:
			ranked_names = keep_products_with_options(ranked_names, filters["options"])
			total = len(ranked_names)
			ranked_names = ranked_names[(page - 1) * page_length : page * page_length]
	else:
		ranked_names = search_query.read_or_fall_back(
			lambda: get_search_engine().search_products(filters, page, page_length, sort_by), lambda: None
		)
	if ranked_names is None:
		return get_product_list_qb_with_total(
			filters, product_list, page, page_length, sort_by, include_total=include_total
		)
	if not ranked_names:
		return [], total

	# Hydrate through the qb select for one card shape, then restore rank: frappe.qb orders by name.
	cards_by_name = {
		card["name"]: card
		for card in get_product_list_qb(product_list=ranked_names, page_length=len(ranked_names))
	}
	return [cards_by_name[name] for name in ranked_names if name in cards_by_name], total


def keep_products_with_options(ranked_names: list[str], options: dict) -> list[str]:
	query = filtered_products_query({"options": options}, ranked_names, join_sizes=False, join_item=False)
	matching = set(query.select(DocType("Style Attribute Variant").name).run(pluck=True))
	return [name for name in ranked_names if name in matching]


def get_product_list_qb(filters=None, product_list=None, page=1, page_length=30, sort_by="default"):
	"""Retained frappe.qb product grid — browse, pinned lists, and the Arabic/short-term search fallback."""
	cards, _total = get_product_list_qb_with_total(
		filters, product_list, page, page_length, sort_by, include_total=False
	)
	return cards


def get_product_list_qb_with_total(
	filters=None, product_list=None, page=1, page_length=30, sort_by="default", *, include_total: bool = True
) -> tuple[list[dict], int | None]:
	# Without a price sort or filter, pick the page first and price only its products.
	priced_in_sql = sort_by in PRICE_SORTS or has_price_filter(filters)
	query = get_product_base_query(
		filters, product_list, with_card_prices=priced_in_sql, join_sizes=False, join_item=True
	)
	style_attribute_variant = DocType("Style Attribute Variant")
	card = Table("card_prices")
	item = DocType("Item")

	query = (
		query.select(
			style_attribute_variant.name,
			style_attribute_variant.route,
			style_attribute_variant.item_style,
			style_attribute_variant.display_name,
			style_attribute_variant.attribute_value,
			style_attribute_variant.attribute_value.as_("color"),
			style_attribute_variant.item_group,
			style_attribute_variant.modified,
			style_attribute_variant.average_rating,
			style_attribute_variant.review_count,
			item.brand,
			item.item_name,
			item.is_stock_item,
		)
		.limit(page_length)
		.offset((page - 1) * page_length)
	)
	if priced_in_sql:
		discount_expr = card_discount_percent(card)
		query = query.select(
			card.effective_price,
			card.default_price,
			card.sale_price,
			discount_expr.as_("discount_percent"),
		)
	if include_total:
		query = query.select(WindowCount(Star()).over().as_("_commera_total_count"))
	if sort_by == "price_low":
		# Put unpriced rows last on both MariaDB and Postgres.
		query = query.orderby(card.effective_price.isnull()).orderby(card.effective_price, order=Order.asc)
	elif sort_by == "price_high":
		query = query.orderby(card.effective_price.isnull()).orderby(card.effective_price, order=Order.desc)
	elif sort_by == "name":
		query = query.orderby(style_attribute_variant.display_name, order=Order.asc)
	elif sort_by == "new_arrival":
		query = query.orderby(style_attribute_variant.modified, order=Order.desc)
	elif sort_by == "discount":
		query = query.orderby(discount_expr, order=Order.desc)
	# Ties break by name, as in the search engine, so pages never overlap.
	query = query.orderby(style_attribute_variant.name, order=Order.asc)
	cards = query.run(as_dict=True)
	total = None
	if include_total and cards:
		total = cint(cards[0].get("_commera_total_count"))
		for row in cards:
			row.pop("_commera_total_count", None)
	if cards:
		images_by_variant = images_for_variants([row["name"] for row in cards])
		for row in cards:
			imgs = images_by_variant.get(row["name"], {})
			row["image"] = imgs.get("image")
			row["hover_image"] = imgs.get("hover_image")
	shaped = _shape_product_cards(cards if priced_in_sql else set_card_prices(cards), prices_live=True)
	return shaped, total


def set_card_prices(cards):
	"""card_prices_query's columns on `cards`, sharing memoize_public_rates() when active."""
	from commera.catalog.card_prices import card_prices_query, get_card_price, get_discount

	if not cards:
		return cards
	prices = MarketPrices.current()
	if getattr(frappe.local, "commera_public_rates_cache", None) is not None:
		from commera.search.record_builder import sizes_for_variants

		unsized = [card["name"] for card in cards if card.get("sizes") is None]
		sizes_by_variant = sizes_for_variants(unsized) if unsized else {}
		card_sizes = [
			card["sizes"] if card.get("sizes") is not None else sizes_by_variant.get(card["name"], [])
			for card in cards
		]
		item_codes = [size["item_code"] for sizes in card_sizes for size in sizes]
		sale_rates, compare_at_rates = prices.get_base_rates(item_codes) if item_codes else ({}, {})
		for card, sizes in zip(cards, card_sizes, strict=True):
			size_rates = [
				(sale_rates.get(size["item_code"]), compare_at_rates.get(size["item_code"])) for size in sizes
			]
			card.update(get_card_price(size_rates))
		return cards

	rows = card_prices_query(
		prices.sale_price_list, prices.compare_at_price_list, [card["name"] for card in cards]
	).run(as_dict=True)
	rows_by_product = {row.parent: row for row in rows}
	for card in cards:
		row = rows_by_product.get(card["name"], {})
		price, default_price = row.get("effective_price"), row.get("default_price")
		card.update(
			effective_price=price,
			sale_price=row.get("sale_price"),
			default_price=default_price,
			**get_discount(price, default_price),
		)
	return cards


def shape_product_cards(cards):
	"""Give every product card the one storefront card shape, whichever grid built it.
	`title` is the product's title in the request language."""
	return _shape_product_cards(cards, prices_live=False)


def _shape_product_cards(cards, *, prices_live: bool = False):
	from commera.sdk.catalog import set_product_titles

	if not cards:
		return cards

	unsized = [card["name"] for card in cards if card.get("sizes") is None]
	sizes_by_variant = sizes_for_variants(unsized) if unsized else {}
	for card in cards:
		if card.get("sizes") is None:
			card["sizes"] = sizes_by_variant.get(card["name"], [])
		if card.get("variant_item_code") is None:
			card["variant_item_code"] = card["sizes"][0]["item_code"] if card["sizes"] else None

	# SQLite index cards keep 0 for unpriced products, so check live prices; qb cards already ran card_prices_query.
	unpriced = (
		set()
		if prices_live
		else MarketPrices.current().get_unavailable(
			[size["item_code"] for card in cards for size in card["sizes"]]
		)
	)

	for card in cards:
		for column in CARD_COLUMNS:
			card.setdefault(column, None)
		card.setdefault("average_rating", None)
		card.setdefault("review_count", None)
		# The index keeps a store price of 0 for a product no size of which is priced today: not for sale.
		if not prices_live and card["sizes"] and all(size["item_code"] in unpriced for size in card["sizes"]):
			card.update(
				effective_price=None, sale_price=None, default_price=None, discount_percent=0, has_discount=0
			)
		if card["has_discount"] is None:
			card["has_discount"] = 1 if card["default_price"] else 0
		# frappe.qb returns a datetime where the index holds a string, and the card is json.dumps'd into HTML.
		card["modified"] = cstr(card["modified"]) if card["modified"] else None
	return set_product_titles(cards)


def get_total_product_count(filters=None, product_list=None):
	"""Total products for the grid's pagination controls — from SQLite unless frappe.qb owns the grid."""
	from commera.search.engine_cache import get_search_engine

	if product_list is None and not search_query.use_qb_fallback(filters):
		return search_query.read_or_fall_back(
			lambda: get_search_engine().search_count(filters),
			lambda: get_product_count_qb(filters, product_list),
		)
	return get_product_count_qb(filters, product_list)


def get_product_count_qb(filters=None, product_list=None):
	"""Retained frappe.qb total count — used under the frappe.qb fallback and for pinned product lists."""

	query = get_product_base_query(filters, product_list, join_sizes=False, join_item=False)
	query = query.select(Count("*").as_("total_count"))
	result = query.run(as_dict=True)
	return result[0]["total_count"] if result else 0


def has_price_filter(filters) -> bool:
	return bool(filters) and any(filters.get(key) for key in PRICE_FILTERS)


def get_product_base_query(
	filters=None, product_list=None, with_card_prices=False, *, join_sizes=True, join_item=True
):
	"""Products matching `filters`, joined to `card_prices` when asked or when a price filter needs it.
	The card prices aggregate only the products the other filters let through."""
	from commera.catalog.card_prices import card_prices_query

	query = filtered_products_query(filters, product_list, join_sizes=join_sizes, join_item=join_item)
	prices = MarketPrices.current()
	priced_only = searches_a_secondary_market(filters, prices)
	if not (with_card_prices or has_price_filter(filters) or priced_only):
		return query

	style_attribute_variant = DocType("Style Attribute Variant")
	candidates = product_list or filtered_products_query(filters, join_sizes=False, join_item=False).select(
		style_attribute_variant.name
	)
	card_prices = card_prices_query(prices.sale_price_list, prices.compare_at_price_list, candidates).as_(
		"card_prices"
	)
	card, filters = Table("card_prices"), filters or {}
	# One row per product, over all its sizes: a size filter must not change the card price.
	query = query.left_join(card_prices).on(
		Field("parent", table=card_prices) == style_attribute_variant.name
	)
	if priced_only:
		query = query.where(card.effective_price.notnull())
	if filters.get("has_discount"):
		query = query.where(card.default_price.notnull())
	if filters.get("min_price"):
		query = query.where(card.effective_price >= filters["min_price"])
	if filters.get("max_price"):
		query = query.where(card.effective_price <= filters["max_price"])
	return query


def searches_a_secondary_market(filters, prices) -> bool:
	"""A search in a secondary market leaves out what that market cannot price, like the index does.
	Browsing keeps those products, shown unavailable, and so does a search in the primary market."""
	return bool(filters and filters.get("search")) and not prices.uses_store_prices


def filtered_products_query(
	filters=None, product_list=None, *, join_sizes=True, join_item=True, include_unpublished=False
):
	"""Products matching every filter but the price filters. When `join_sizes=False`, sizes are checked via
	EXISTS so Style Attribute Variant stays one row per product (no GROUP BY / temp table)."""
	style_attribute_variant = DocType("Style Attribute Variant")
	color_size_item = DocType("Color Size Item")
	item = DocType("Item")
	needs_item = join_item or bool(filters and (filters.get("brands") or filters.get("search")))

	query = frappe.qb.from_(style_attribute_variant)
	if join_sizes:
		query = query.left_join(color_size_item).on(
			(color_size_item.parent == style_attribute_variant.name)
			& (color_size_item.parenttype == "Style Attribute Variant")
		)
	if needs_item:
		query = query.left_join(item).on(item.name == style_attribute_variant.item_style)
	if product_list:
		query = query.where(style_attribute_variant.name.isin(product_list))
	# A list of names, such as recommendations, must not reveal a product unpublished since.
	if not include_unpublished:
		query = query.where(style_attribute_variant.is_published == 1)

	if filters:
		for key in ("category_collections", "subcategory_collections"):
			if filters.get(key):
				query = query.where(variant_in_categories(style_attribute_variant, filters[key]))
		if filters.get("colors"):
			query = query.where(style_attribute_variant.attribute_value.isin(filters["colors"]))
		if filters.get("sizes"):
			if join_sizes:
				query = query.where(color_size_item.size.isin(filters["sizes"]))
			else:
				size_exists = (
					frappe.qb.from_(color_size_item)
					.select(ValueWrapper(1))
					.where(
						(color_size_item.parent == style_attribute_variant.name)
						& (color_size_item.parenttype == "Style Attribute Variant")
						& color_size_item.size.isin(filters["sizes"])
					)
				)
				query = query.where(ExistsCriterion(size_exists))
		if filters.get("options"):
			query = query.where(sells_options(style_attribute_variant, filters["options"]))
		if filters.get("brands"):
			query = query.where(item.brand.isin(filters["brands"]))
		if filters.get("search"):
			query = query.where(search_condition(filters["search"]))
	return query


def search_condition(search):
	search = bound_search_query(search)
	style_attribute_variant = DocType("Style Attribute Variant")
	item = DocType("Item")
	condition = (
		(style_attribute_variant.display_name.like(f"%{search}%"))
		| (style_attribute_variant.attribute_value.like(f"%{search}%"))
		| (style_attribute_variant.name.like(f"%{search}%"))
		| (item.brand.like(f"%{search}%"))
		| (style_attribute_variant.display_name.like(f"%{search}%"))
		| (style_attribute_variant.item_group.like(f"%{search}%"))
		| (item.name.like(f"%{search}%"))
	)
	# Short terms and indexes without the term's language land here, so translated titles match too.
	if (translated := translated_title_matches(search)) is not None:
		condition |= style_attribute_variant.name.isin(translated)
	if collections := get_searched_collections(search):
		from commera.catalog.collection_products import variant_in_categories

		condition |= variant_in_categories(style_attribute_variant, collections)

	if search.lower().startswith("men"):
		exclusion_condition = (~style_attribute_variant.display_name.like("%women%")) & (
			~style_attribute_variant.item_group.like("%women%")
		)
		condition = condition & exclusion_condition
	return condition


def get_searched_collections(search):
	return frappe.get_all(CATEGORY, filters={"enabled": 1, "title": search}, pluck="name")


def translated_title_matches(search):
	"""Products whose title contains `search` in a search language, shop-wide or in the request's
	market (which also overrides the default language), as a subquery. None when no title can match."""
	languages = StorefrontLanguages.load()
	translation = DocType("Content Translation")
	conditions = [
		(translation.market == market)
		& translation.language.isin([language.code for language in languages.published])
		for market in get_search_markets()
		if market != SHOP_WIDE
	]
	if codes := [language.code for language in get_search_languages(languages)]:
		conditions.append((translation.market == SHOP_WIDE) & translation.language.isin(codes))
	if not conditions:
		return None
	return (
		frappe.qb.from_(translation)
		.select(translation.reference_name)
		.where(
			(translation.reference_doctype == "Style Attribute Variant")
			& (translation.reference_field == TITLE_FIELDS["Style Attribute Variant"])
			& Criterion.any(conditions)
			& translation.translated_value.like(f"%{search}%")
		)
	)
