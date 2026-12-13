import re
import unicodedata
from functools import lru_cache, partial
from urllib.parse import quote, urlencode

import frappe
from erpnext.selling.doctype.customer.customer import (
	get_nested_links as _get_nested_links,
)
from frappe.geo.country_info import get_all
from frappe.query_builder import Criterion, DocType
from frappe.query_builder.functions import Count, Sum
from frappe.utils import add_days, cint, create_batch, cstr, flt, get_datetime, now_datetime
from frappe.utils.background_jobs import get_job_status
from frappe.utils.caching import request_cache
from frappe.utils.data import strip_html
from pypika import Order, Table
from pypika.analytics import Count as WindowCount
from pypika.terms import ExistsCriterion, Field, ValueWrapper
from rq.job import JobStatus

from commera.core import get_address_docs, get_party, latest_committed_reads
from commera.guest import is_guest, is_guest_checkout_enabled
from commera.localization import url
from commera.order_access import get_key_access, is_shoppers_order
from commera.plugin_events import (
	SHIPPING_ADDRESS_FIELDS,
	STORE_ORDER_TYPE,
	fire_event,
	get_handlers,
	get_order_snapshot,
)
from commera.shipping.shipment import get_shipment_sales_orders

# Ceiling for any IN (...) list this app sends to MariaDB/Postgres.
IN_CLAUSE_CHUNK_SIZE = 1000
# Grid sorts and filters on the card price: these need the price inside the grid query.
PRICE_SORTS = ("price_low", "price_high", "discount")
PRICE_FILTERS = ("has_discount", "min_price", "max_price")
# Unicode 17 and 18 signs, newer than the Currency records. public/fonts/currency-signs draws them.
CURRENCY_SIGNS = {"SAR": "\u20c1", "AED": "\u20c3"}


def to_ascii_digits(text: str | None) -> str | None:
	if not text:
		return text
	return "".join(str(unicodedata.decimal(char)) if char.isdecimal() else char for char in text)


def get_untranslated_address_name(address):
	# Frappe translates Address type suffixes during autoname; identifiers must stay stable.
	suffix = f"-{address.address_type}-{frappe.generate_hash(length=10)}"
	return f"{address.address_title[: frappe.db.VARCHAR_LEN - len(suffix)]}{suffix}"


def get_address_lines(address_display):
	"""ERPNext builds address_display as HTML; the dashboard renders plain text, so <br> tags leak."""
	if not address_display:
		return None

	lines = [
		strip_html(part).strip()
		for part in re.split(r"<br\s*/?>", cstr(address_display), flags=re.IGNORECASE)
	]
	return "\n".join(line for line in lines if line) or None


def validate_document_access(doctype: str, name: str | int, key: str | None = None):
	"""Return the document only if the session owns it, holds read permission on it, or holds its order key."""
	# Sales Order names are sequential, so every refusal must read the same: a "not found" or a
	# permission log would let a guest probing order numbers tell real orders from missing ones.
	if not frappe.db.exists(doctype, name):
		raise frappe.PermissionError
	document = frappe.get_doc(doctype, name)
	if document.owner == frappe.session.user:
		return document
	if doctype == "Sales Order" and (is_shoppers_order(document) or get_key_access(document, key)):
		return document
	if frappe.has_permission(doctype, "read", document):
		return document
	# has_permission logs its refusal even with throw off, and that log alone marks the order as real.
	frappe.clear_messages()
	raise frappe.PermissionError


def get_nested_links(link_doctype, link_name):
	"`get_nested_links` from erpnext, but with permissions ignored!"
	return _get_nested_links(link_doctype, link_name, ignore_permissions=True)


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
	from commera.search import query as search_query
	from commera.search.engine_cache import get_search_engine

	if product_list is not None or search_query.use_qb_fallback(filters):
		return get_product_list_qb_with_total(
			filters, product_list, page, page_length, sort_by, include_total=include_total
		)

	ranked_names = search_query.read_or_fall_back(
		lambda: get_search_engine().search_products(filters, page, page_length, sort_by), lambda: None
	)
	if ranked_names is None:
		return get_product_list_qb_with_total(
			filters, product_list, page, page_length, sort_by, include_total=include_total
		)
	if not ranked_names:
		return [], None

	# Hydrate through the qb select for one card shape, then restore rank: frappe.qb orders by name.
	cards_by_name = {
		card["name"]: card
		for card in get_product_list_qb(product_list=ranked_names, page_length=len(ranked_names))
	}
	return [cards_by_name[name] for name in ranked_names if name in cards_by_name], None


def get_product_list_qb(filters=None, product_list=None, page=1, page_length=30, sort_by="default"):
	"""Retained frappe.qb product grid — browse, pinned lists, and the Arabic/short-term search fallback."""
	cards, _total = get_product_list_qb_with_total(
		filters, product_list, page, page_length, sort_by, include_total=False
	)
	return cards


def get_product_list_qb_with_total(
	filters=None, product_list=None, page=1, page_length=30, sort_by="default", *, include_total: bool = True
) -> tuple[list[dict], int | None]:
	from commera.card_prices import card_discount_percent
	from commera.search.record_builder import images_for_variants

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
		query = query.select(WindowCount("*").over().as_("_commera_total_count"))
	if sort_by == "price_low":
		query = query.orderby(card.effective_price, order=Order.asc)
	elif sort_by == "price_high":
		query = query.orderby(card.effective_price, order=Order.desc)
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
	"""card_prices_query's columns on `cards`, aggregated over these products only."""
	from commera.card_prices import card_prices_query, get_discount
	from commera.localization.market_prices import MarketPrices

	if not cards:
		return cards
	prices = MarketPrices.current()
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
	from commera.localization.market_prices import MarketPrices
	from commera.sdk.catalog import set_product_titles
	from commera.search.engine import CARD_COLUMNS
	from commera.search.record_builder import sizes_for_variants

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
	from commera.search import query as search_query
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
	from commera.card_prices import card_prices_query
	from commera.localization.market_prices import MarketPrices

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


def filtered_products_query(filters=None, product_list=None, *, join_sizes=True, join_item=True):
	"""Products matching every filter but the price filters. When `join_sizes=False`, sizes are checked via
	EXISTS so Style Attribute Variant stays one row per product (no GROUP BY / temp table)."""
	from commera.product_collections import variant_in_categories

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
	else:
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
		if filters.get("brands"):
			query = query.where(item.brand.isin(filters["brands"]))
		if filters.get("search"):
			query = query.where(search_condition(filters["search"]))
	return query


def search_condition(search):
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
		from commera.product_collections import variant_in_categories

		condition |= variant_in_categories(style_attribute_variant, collections)

	if search.lower().startswith("men"):
		exclusion_condition = (~style_attribute_variant.display_name.like("%women%")) & (
			~style_attribute_variant.item_group.like("%women%")
		)
		condition = condition & exclusion_condition
	return condition


def get_searched_collections(search):
	from commera.product_collections import CATEGORY

	return frappe.get_all(CATEGORY, filters={"enabled": 1, "title": search}, pluck="name")


def translated_title_matches(search):
	"""Products whose title contains `search` in a search language, shop-wide or in the request's
	market (which also overrides the default language), as a subquery. None when no title can match."""
	from commera.localization.content import SHOP_WIDE
	from commera.localization.languages import StorefrontLanguages
	from commera.search.translations import TITLE_FIELDS, get_search_languages, get_search_markets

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


def get_delivery_configuration():
	shoe_arena_settings = frappe.get_cached_doc("Commera Settings")
	if not shoe_arena_settings.shipping_rule:
		return 0, 0
	shipping_rule = frappe.get_cached_doc("Shipping Rule", shoe_arena_settings.shipping_rule)
	if not shipping_rule or not shipping_rule.conditions:
		return 0, 0
	free_condition = next(
		(condition for condition in shipping_rule.conditions if condition.free_shipping), None
	)
	if not free_condition:
		condition = shipping_rule.conditions[0]
		return condition.shipping_amount, condition.to_value
	charge = next(
		(condition.shipping_amount for condition in shipping_rule.conditions if not condition.free_shipping),
		0,
	)
	return charge, free_condition.from_value


def get_free_delivery(doc) -> dict:
	"""Judged as ERPNext's Shipping Rule judges it: on base_net_total, which is after every discount."""
	settings = frappe.get_cached_doc("Commera Settings")
	rule = frappe.get_cached_doc("Shipping Rule", settings.shipping_rule) if settings.shipping_rule else None
	# A band charging nothing is free too, ticked or not; bands naming a delivery option price only that option.
	free_bands = [
		condition
		for condition in (rule.conditions if rule and rule.calculate_based_on == "Net Total" else [])
		if (condition.free_shipping or not flt(condition.shipping_amount))
		and not condition.get("shipping_service")
	]
	free_band = min(free_bands, key=lambda condition: flt(condition.from_value), default=None)
	if not free_band:
		return {"free_delivery_above": None, "free_delivery_shortfall": 0}
	conversion_rate = flt(doc.get("conversion_rate")) or 1
	shortfall = max(flt(free_band.from_value) - flt(doc.get("base_net_total")), 0)
	return {
		"free_delivery_above": flt(flt(free_band.from_value) / conversion_rate, 2),
		"free_delivery_shortfall": flt(shortfall / conversion_rate, 2),
	}


# The leading space is historical and live orders carry it: strip before comparing, never remove it.
COD_CHARGE_DESCRIPTION = " Cash on Delivery Charges"


def get_cod_configuration():
	shoe_arena_settings = frappe.get_cached_doc("Commera Settings")
	return (
		shoe_arena_settings.cod_charge_applicable_below,
		shoe_arena_settings.cod_charge,
	)


def get_charge_account_head() -> str:
	account = frappe.get_cached_value("Commera Settings", "Commera Settings", "charge_account_head")
	if not account:
		frappe.throw(
			frappe._("Set a Charge Account Head in Commera Settings before adding charges to a cart.")
		)
	return account


def get_rounded_or_grand_total(order) -> float:
	"""ERPNext's `grand_total if is_rounded_total_disabled() else rounded_total`, for an order read as a row."""
	rounding_disabled = order.get("disable_rounded_total")
	if rounding_disabled is None:
		rounding_disabled = frappe.db.get_single_value("Global Defaults", "disable_rounded_total")
	return flt(order.grand_total if cint(rounding_disabled) else order.rounded_total)


def format_theme_css():
	# jinja's safe globals return documents as plain dicts, so controller methods are unreachable from templates
	return frappe.get_cached_doc("Commera Settings", "Commera Settings").generate_theme_css()


def get_store_company() -> str | None:
	return frappe.get_cached_value("Commera Settings", "Commera Settings", "company") or (
		frappe.defaults.get_global_default("company")
	)


def get_store_currency(company: str | None = None) -> str:
	company = company or get_store_company()
	currency = frappe.get_cached_value("Company", company, "default_currency") if company else None
	return currency or frappe.defaults.get_global_default("currency")


def get_currency_symbol(currency: str | None = None):
	"""The symbol the storefront prints. None when Global Defaults hide the symbols, as fmt_money does."""
	currency = currency or get_store_currency()
	if is_currency_symbol_hidden():
		return ""
	if currency in CURRENCY_SIGNS:
		return CURRENCY_SIGNS[currency]
	# A code needs a gap before the amount; a plain space collapses inside the flex price wrappers.
	return frappe.get_cached_value("Currency", currency, "symbol") or f"{currency}\u00a0"


def is_currency_symbol_hidden() -> bool:
	return frappe.defaults.get_global_default("hide_currency_symbol") in ("1", "Yes")


@request_cache
def get_currency_symbols() -> dict[str, str]:
	return {currency: get_currency_symbol(currency) for currency in get_selling_currencies()}


def clear_selling_currencies_cache(*_args, **_kwargs):
	from commera.storefront_cache import bump_prices_and_shop

	bump_prices_and_shop()


def get_selling_currencies() -> set[str]:
	from commera.storefront_cache import get_epoch_cached

	def _load() -> list[str]:
		currencies = frappe.get_all(
			"Price List", filters={"enabled": 1, "selling": 1}, pluck="currency", distinct=True
		)
		return sorted({*currencies, get_store_currency()})

	return set(get_epoch_cached("selling_currencies", (), ("prices", "shop"), _load, ttl=300))


def get_addresses(party=None, address_type="Billing"):
	if not party:
		party = get_party()
	addresses = get_address_docs(party=party)
	return format_addresses(addresses, address_type)


def format_addresses(addresses, address_type):
	return [
		{
			"name": address.name,
			"title": address.address_title,
			"display": ", ".join(
				[
					part
					for part in [
						address.get("address_line1", ""),
						address.get("address_line2", ""),
						address.get("city", ""),
						address.get("state", ""),
						address.get("country", ""),
						address.get("pincode", ""),
						f"Phone: {address.get('phone')}" if address.get("phone") else "",
					]
					if part
				]
			),
		}
		for address in addresses
		if address.address_type == address_type
	]


PICKUP_ADDRESS_FIELDS = (*SHIPPING_ADDRESS_FIELDS, "custom_store_location")


def get_pickup_warehouses() -> list[str]:
	return frappe.get_all(
		"Warehouse",
		filters={"custom_store_pickup": 1, "disabled": 0, "is_group": 0},
		pluck="name",
	)


def get_pickup_addresses(warehouses: list[str]) -> dict:
	"""The Shop address shoppers are sent to, per warehouse. Desk can link more than one; the most
	recently changed wins, so the dashboard edits the same address checkout shows."""
	if not warehouses:
		return {}

	links = frappe.get_all(
		"Dynamic Link",
		filters={"link_doctype": "Warehouse", "link_name": ["in", warehouses], "parenttype": "Address"},
		fields=["parent", "link_name"],
	)
	if not links:
		return {}

	warehouses_by_address = {}
	for link in links:
		warehouses_by_address.setdefault(link.parent, []).append(link.link_name)

	addresses = frappe.get_all(
		"Address",
		filters={"name": ["in", list(warehouses_by_address)], "address_type": "Shop", "disabled": 0},
		fields=["name", "address_type", *PICKUP_ADDRESS_FIELDS],
		order_by="modified desc",
	)

	pickup_addresses = {}
	for address in addresses:
		for warehouse in warehouses_by_address[address.name]:
			pickup_addresses.setdefault(warehouse, address)
	return pickup_addresses


def get_location_point(geojson) -> tuple[float, float] | None:
	"""(latitude, longitude) of the first point a Geolocation field holds; GeoJSON stores it reversed."""
	if not geojson:
		return None

	try:
		features = frappe.parse_json(geojson).get("features") or []
	except (ValueError, AttributeError):
		return None

	for feature in features:
		geometry = feature.get("geometry") or {}
		coordinates = geometry.get("coordinates") or []
		if geometry.get("type") == "Point" and len(coordinates) == 2:
			longitude, latitude = coordinates
			return flt(latitude), flt(longitude)
	return None


def get_directions_url(geojson) -> str:
	point = get_location_point(geojson)
	if not point:
		return ""
	return f"https://www.google.com/maps/dir/?api=1&destination={point[0]},{point[1]}"


@lru_cache(maxsize=2)
def get_country_list():
	country_list = get_all()
	country_list = [
		{
			"name": country,
			"code": details.get("code", "code"),
			"isd": details.get("isd", "isd"),
		}
		for country, details in country_list.items()
	]

	return country_list


def set_item_group_displayname(doc, method):
	# ERPNext's setup wizard and its fixtures insert Item Groups without knowing about commera's
	# shopper-facing name, so fall back to the group name instead of refusing the insert.
	if not doc.get("custom_displayname"):
		doc.custom_displayname = doc.item_group_name or doc.name


def prevent_welcome_email(doc, method):
	if hasattr(doc, "send_welcome_email"):
		doc.send_welcome_email = 0
	add_roles(doc, method)


def add_roles(doc, method):
	# Todo remove the accounts_user permmission and figure out how to create pe for customer
	roles_to_add = ["Customer"]

	for role in roles_to_add:
		doc.append("roles", {"role": role})


def get_same_site_path(path: str | None) -> str | None:
	"""`path` when it stays on this site, else None."""
	path = cstr(path).strip()
	# Browsers drop tabs and newlines, so "/\t/host" would become "//host".
	if any(character.isspace() or not character.isprintable() for character in path):
		return None
	# Only a path on this site: "//host" and "/\host" would leave it, and a scheme would too.
	if path.startswith("/") and not path.startswith(("//", "/\\")) and "://" not in path:
		return path
	return None


FORWARDED_PARAM_PREFIXES = ("utm_", "checkout[")


def get_next_url(return_to: str | None = None) -> str:
	forwarded_params = [
		(key, value)
		for key, value in frappe.form_dict.items()
		if key == "discount" or key.startswith(FORWARDED_PARAM_PREFIXES)
	]
	cart_url = url("/cart")
	destination = get_return_to_url(return_to, cart_url)
	if destination:
		query_string = urlencode(forwarded_params, doseq=True)
		separator = "&" if "?" in destination else "?"
		return f"{destination}{separator}{query_string}" if query_string else destination
	if not is_guest():
		forwarded_params = [("checkout", "1"), *forwarded_params]
	elif is_guest_checkout_enabled():
		cart_url = f"{cart_url}/checkout"
	query_string = urlencode(forwarded_params, doseq=True)
	return f"{cart_url}?{query_string}" if query_string else cart_url


def get_return_to_url(return_to: str | None, cart_url: str) -> str | None:
	if cstr(return_to).strip() == "cart":
		return cart_url
	return get_same_site_path(return_to)


def get_login_url_for_current_page() -> str:
	"""Login link that lands the shopper back on the page that refused them, query string intact."""
	# The login page reads `redirect-to` off its own query string: unencoded, it truncates at the first `&`.
	request = getattr(frappe.local, "request", None)
	# werkzeug always appends the separator to full_path, even with nothing after it.
	return_to = request.full_path.removesuffix("?") if request else "/"
	return f"/login?redirect-to={quote(return_to, safe='')}"


MAX_STOREFRONT_PAGE = 100000


def get_current_page():
	return min(max(cint(frappe.form_dict.get("page")), 1), MAX_STOREFRONT_PAGE)


PAGE_SIZE_OPTIONS = (12, 24, 48)
DEFAULT_PAGE_SIZE = 24


def get_page_size():
	"""The shopper's own choice for this session, else the merchant default off Commera Settings."""
	page_size = cint(frappe.form_dict.get("page_size"))
	if page_size not in PAGE_SIZE_OPTIONS:
		# A Select holds its value as text, and an unset one reads back blank.
		page_size = cint(frappe.db.get_single_value("Commera Settings", "products_per_page"))
	# Anything off the dropdown is someone editing the URL, and an unbounded page_length is a table scan.
	return page_size if page_size in PAGE_SIZE_OPTIONS else DEFAULT_PAGE_SIZE


def can_return(order_name, return_period_days):
	"""Check if the order is still within the return period."""

	return_deadline = get_return_deadline(order_name, return_period_days)
	return bool(return_deadline) and now_datetime() <= return_deadline


def get_return_deadline(order_name, return_period_days):
	delivered_on = [
		line.creation for line in get_delivery_note_lines(order_name, docstatus=1) if not line.is_return
	]
	if not delivered_on:
		return None
	return add_days(get_datetime(max(delivered_on)), cint(return_period_days))


def get_available_stock(item_code, warehouse):
	return get_available_stocks([item_code], warehouse)[cstr(item_code)]


def get_available_stocks(item_codes, warehouse):
	"""Sellable qty per item code — one joined Item+Bin query (plus POS check only when open POS invoices exist)."""
	if not warehouse:
		warehouse = "website_warehouse"
	if not item_codes:
		return {}

	item_codes = list(dict.fromkeys(cstr(item_code) for item_code in item_codes))
	item_doctype = frappe.qb.DocType("Item")
	bin_doctype = frappe.qb.DocType("Bin")
	row_by_item_code = {}
	for item_code_chunk in create_batch(item_codes, IN_CLAUSE_CHUNK_SIZE):
		rows = (
			frappe.qb.from_(item_doctype)
			.left_join(bin_doctype)
			.on((bin_doctype.item_code == item_doctype.name) & (bin_doctype.warehouse == warehouse))
			.select(
				item_doctype.name.as_("item_code"),
				item_doctype.is_stock_item,
				item_doctype.delivered_by_supplier,
				bin_doctype.actual_qty,
				bin_doctype.reserved_qty,
			)
			.where(item_doctype.name.isin(item_code_chunk))
		).run(as_dict=True)
		row_by_item_code.update({cstr(row.item_code): row for row in rows})

	pos_reserved_by_item_code = get_pos_reserved_qtys(item_codes, warehouse)

	stock_by_item_code = {}
	for item_code in item_codes:
		row = row_by_item_code.get(item_code)
		actual_qty = (
			flt(row.actual_qty if row else 0)
			- flt(row.reserved_qty if row else 0)
			- flt(pos_reserved_by_item_code.get(item_code))
		)
		unlimited = bool(row and (cint(row.delivered_by_supplier) or not cint(row.is_stock_item)))
		stock_by_item_code[item_code] = {
			"stock_qty": actual_qty,
			"in_stock": int(unlimited or actual_qty > 0),
			"unlimited": int(unlimited),
		}
	return stock_by_item_code


def get_quantity_available(stock_detail: dict) -> float | None:
	return None if stock_detail.get("unlimited") else flt(stock_detail.get("stock_qty"))


def has_open_pos_invoices() -> bool:
	from commera.storefront_cache import get_epoch_cached

	return bool(
		get_epoch_cached(
			"open_pos_invoices",
			(),
			("stock",),
			lambda: int(
				bool(frappe.db.exists("POS Invoice", {"status": ["in", ["Paid", "Return"]], "docstatus": 1}))
			),
			ttl=300,
		)
	)


def clear_pos_invoice_cache(*_args, **_kwargs):
	from commera.storefront_cache import bump_stock

	bump_stock()


def clear_stock_caches(*_args, **_kwargs):
	from commera.storefront_cache import bump_stock

	bump_stock()


def get_unlimited_item_codes(item_codes) -> set[str]:
	"""Items sold without stock: drop-shipped by the supplier, or not stock-tracked by ERPNext at all."""
	if not item_codes:
		return set()
	unlimited_item_codes = set()
	for item_code_chunk in create_batch(list(dict.fromkeys(item_codes)), IN_CLAUSE_CHUNK_SIZE):
		unlimited_item_codes.update(
			frappe.get_all(
				"Item",
				filters={"name": ["in", item_code_chunk]},
				or_filters={"delivered_by_supplier": 1, "is_stock_item": 0},
				pluck="name",
			)
		)
	return unlimited_item_codes


def get_discount_percent(default_price, sale_price):
	"""Calculate the discount percentage."""
	# A missing sale price is "not on sale", not "100% off" — only a real row may discount to zero.
	if not default_price or sale_price is None or sale_price >= default_price:
		return 0
	return ((default_price - sale_price) / default_price) * 100


def get_pos_reserved_qty(item_code, warehouse):
	return get_pos_reserved_qtys([item_code], warehouse).get(cstr(item_code), 0)


def get_pos_reserved_qtys(item_codes, warehouse):
	if not item_codes or not has_open_pos_invoices():
		return {}

	p_inv = frappe.qb.DocType("POS Invoice")
	p_item = frappe.qb.DocType("POS Invoice Item")

	reserved_by_item_code = {}
	for item_code_chunk in create_batch(list(item_codes), IN_CLAUSE_CHUNK_SIZE):
		rows = (
			frappe.qb.from_(p_inv)
			.from_(p_item)
			.select(p_item.item_code, Sum(p_item.stock_qty).as_("stock_qty"))
			.where(
				(p_inv.name == p_item.parent)
				& (p_inv.status.isin(["Paid", "Return"]))
				& (p_item.docstatus == 1)
				& (p_item.item_code.isin(item_code_chunk))
				& (p_item.warehouse == warehouse)
			)
			.groupby(p_item.item_code)
		).run(as_dict=True)
		reserved_by_item_code.update({cstr(row.item_code): flt(row.stock_qty) for row in rows})

	return reserved_by_item_code


def update_so_status_from_related_doc(doc, method):
	sales_orders = set()

	if doc.doctype == "Sales Order":
		sales_orders.add(doc.name)

	elif doc.doctype == "Sales Invoice":
		sales_orders.update([d.sales_order for d in doc.items if d.sales_order])

	elif doc.doctype == "Delivery Note":
		sales_orders.update([d.against_sales_order for d in doc.items if d.against_sales_order])

	elif doc.doctype == "Shipment":
		sales_orders.update(get_shipment_sales_orders(doc))
	for so in sales_orders:
		enqueue_ecommerce_status_update(so)


def enqueue_ecommerce_status_update(sales_order_name):
	# Decided after commit: a job already queued could otherwise run in between and miss this change.
	frappe.db.after_commit.add(partial(queue_ecommerce_status_update, sales_order_name))


def queue_ecommerce_status_update(sales_order_name):
	"""One waiting recompute per order is enough. A started one may have read the documents already,
	so a second job queues behind it instead of being dropped."""
	job_id = f"commera-order-status::{sales_order_name}"
	try:
		started = get_job_status(job_id) == JobStatus.STARTED
		frappe.enqueue(
			"commera.utils.update_sales_order_ecommerce_status",
			sales_order_name=sales_order_name,
			job_id=None if started else job_id,
			deduplicate=not started,
		)
	except Exception:
		# Runs after commit: a full queue must not fail a saved change or skip the other callbacks.
		frappe.log_error(
			title="Order status recompute not queued",
			reference_doctype="Sales Order",
			reference_name=sales_order_name,
		)


SHIPMENT_STATUS_LADDER = {
	"Draft": "Preparing for Shipment",
	"Ready To Ship": "Preparing for Shipment",
	"Pickup Scheduled": "Shipped",
	"In Transit": "Shipped",
	"Out For Delivery": "Shipped",
	"Undelivered": "Shipped",
	"Lost": "Shipped",
	"Delivered": "Delivered",
	"RTO": "Returned",
}
# A parcel can skip Shipped (a Delivery Note with no carrier), so Delivered also announces it fulfilled first.
FULFILMENT_EVENTS = {
	"Shipped": ("order_fulfilled",),
	"Delivered": ("order_fulfilled", "order_delivered"),
	"Partially Returned": ("order_fulfilled", "order_returned"),
	"Returned": ("order_fulfilled", "order_returned"),
}


def update_sales_order_ecommerce_status(sales_order_name, *, current_reads: bool = False):
	# Locked first, before any other read: two recomputes then run one after the other, and the second
	# sees what the first committed instead of writing back a status derived from older documents.
	with latest_committed_reads():
		order = frappe.db.get_value(
			"Sales Order",
			sales_order_name,
			["docstatus", "custom_ecommerce_status", "order_type", "modified", "status"],
			as_dict=True,
			for_update=True,
		)
	if not order:
		return

	if order.docstatus == 2:
		new_status = "Cancelled"
	elif order.docstatus == 0:
		new_status = "Waiting for Approval"
	else:
		new_status = get_fulfilment_status(
			sales_order_name, order_status=order.status, for_update=current_reads
		)

	# Writing an unchanged status would bump modified and fail the next save from an open form.
	if new_status != order.custom_ecommerce_status:
		frappe.db.set_value("Sales Order", sales_order_name, "custom_ecommerce_status", new_status)
		if order.order_type == STORE_ORDER_TYPE:
			fire_status_events(sales_order_name, new_status, order.modified)

	if new_status == "Delivered":
		from commera.api.payments import invoice_cod_order

		invoice_cod_order(sales_order_name)


def fire_status_events(sales_order_name, status: str, modified):
	events = list(FULFILMENT_EVENTS.get(status, ()))
	if get_handlers("commera_events", "order_updated"):
		events.append("order_updated")
	if not events:
		return

	order_snapshot = get_order_snapshot(sales_order_name)
	for event in events:
		fire_event(
			event,
			"Sales Order",
			sales_order_name,
			order_snapshot=order_snapshot,
			**get_status_event_args(event, status, modified),
		)


def get_status_event_args(event: str, status: str, modified) -> dict:
	if event == "order_updated":
		# Overlapping recounts of one move read the same modified and fire once. A later move back fires again.
		return {"data": {"status": status}, "key": f"status-{frappe.scrub(status)}-{cstr(modified)}"}
	if event != "order_returned":
		return {}
	# Keyed on the status, so a partial return and the full return that follows each fire once.
	return {
		"data": {"status": status, "partial": status == "Partially Returned"},
		"key": frappe.scrub(status),
	}


FORWARD_STATUSES = ("Order Received", "Preparing for Shipment", "Partially Shipped", "Shipped", "Delivered")


def get_fulfilment_status(
	sales_order_name, *, order_status: str | None = None, for_update: bool = False
) -> str:
	if for_update:
		with latest_committed_reads():
			soi = DocType("Sales Order Item")
			lines = (
				frappe.qb.from_(soi)
				.select(soi.delivered_by_supplier, soi.qty, soi.delivered_qty)
				.where(soi.parent == sales_order_name)
				.for_update()
				.run(as_dict=True)
			)
	else:
		lines = frappe.get_all(
			"Sales Order Item",
			filters={"parent": sales_order_name},
			fields=["delivered_by_supplier", "qty", "delivered_qty"],
		)
	supplier_lines = [line for line in lines if line.delivered_by_supplier]
	if not supplier_lines:
		return get_store_status(sales_order_name, lines, order_status=order_status, for_update=for_update)

	supplier_status = get_supplier_status(sales_order_name, supplier_lines, for_update=for_update)
	if len(supplier_lines) == len(lines):
		return supplier_status
	return get_earlier_status(
		get_store_status(
			sales_order_name,
			lines,
			from_delivery_note=True,
			order_status=order_status,
			for_update=for_update,
		),
		supplier_status,
	)


def get_supplier_status(sales_order_name, supplier_lines, *, for_update: bool = False) -> str:
	# ERPNext rolls the drop-ship Purchase Order's received qty into these lines' delivered_qty.
	if all(flt(line.delivered_qty) >= flt(line.qty) for line in supplier_lines):
		return "Delivered"
	return (
		get_carrier_status(sales_order_name, from_delivery_note=False, for_update=for_update)
		or "Order Received"
	)


def get_earlier_status(store_status: str, supplier_status: str) -> str:
	for status in (store_status, supplier_status):
		if status not in FORWARD_STATUSES:
			return status
	earlier, later = sorted((store_status, supplier_status), key=FORWARD_STATUSES.index)
	if earlier == "Order Received" and later != earlier:
		return "Preparing for Shipment"
	return earlier


def get_lines_the_store_ships(lines) -> list:
	"""Outstanding lines a Delivery Note can take. ERPNext's mapper leaves out drop-ship lines: the supplier
	ships those against a Purchase Order."""
	return [
		line
		for line in lines
		if not cint(line.delivered_by_supplier) and flt(line.delivered_qty) < flt(line.qty)
	]


def get_store_status(
	sales_order_name,
	lines,
	from_delivery_note: bool | None = None,
	*,
	order_status: str | None = None,
	for_update: bool = False,
) -> str:
	delivery_lines = get_delivery_note_lines(sales_order_name, for_update=for_update)
	submitted_lines = [line for line in delivery_lines if line.docstatus == 1]
	delivered_qty = sum(flt(line.qty) for line in submitted_lines if not line.is_return)
	returned_qty = abs(sum(flt(line.qty) for line in submitted_lines if line.is_return))

	if delivered_qty and returned_qty >= delivered_qty:
		return "Returned"
	if returned_qty:
		return "Partially Returned"

	carrier_status = get_carrier_status(sales_order_name, from_delivery_note, for_update=for_update)
	is_short_shipped = delivered_qty and get_lines_the_store_ships(lines)
	# A parcel still waiting at the store has shipped nothing, and one sent back ends that shipment.
	# A closed order ships nothing more, so what already left is the whole delivery.
	if is_short_shipped and carrier_status in (None, "Shipped", "Delivered"):
		if order_status is None:
			if for_update:
				with latest_committed_reads():
					order_status = frappe.db.get_value(
						"Sales Order", sales_order_name, "status", for_update=True
					)
			else:
				order_status = frappe.db.get_value("Sales Order", sales_order_name, "status")
		if order_status != "Closed":
			return "Partially Shipped"

	if carrier_status:
		return carrier_status

	if delivered_qty:
		if any(
			not line.is_return and cstr(line.get("custom_fulfilment_status")) == "Fulfilled"
			for line in submitted_lines
		):
			return "Shipped"
		return "Delivered"

	if any(line.docstatus == 0 and not line.is_return for line in delivery_lines):
		return "Preparing for Shipment"

	return "Order Received"


def get_carrier_status(
	sales_order_name, from_delivery_note: bool | None = None, *, for_update: bool = False
) -> str | None:
	if for_update:
		with latest_committed_reads():
			sh = DocType("Shipment")
			shipments = (
				frappe.qb.from_(sh)
				.select(sh.name, sh.custom_shipment_status)
				.where((sh.custom_sales_order == sales_order_name) & (sh.docstatus < 2))
				.orderby(sh.creation, order=Order.desc)
				.for_update()
				.run(as_dict=True)
			)
			if not shipments:
				return None
			if from_delivery_note is not None:
				sdn = DocType("Shipment Delivery Note")
				dn_shipments = set(
					frappe.qb.from_(sdn)
					.select(sdn.parent)
					.where(sdn.parent.isin([row.name for row in shipments]))
					.where(sdn.delivery_note.isnotnull() & (sdn.delivery_note != ""))
					.for_update()
					.run(pluck=True)
				)
				shipments = [row for row in shipments if (row.name in dn_shipments) == from_delivery_note]
	else:
		filters = [["custom_sales_order", "=", sales_order_name], ["docstatus", "<", 2]]
		if from_delivery_note is not None:
			filters.append(
				["Shipment Delivery Note", "delivery_note", "is", "set" if from_delivery_note else "not set"]
			)
		shipments = frappe.get_all(
			"Shipment",
			filters=filters,
			fields=["custom_shipment_status"],
			order_by="creation desc",
			limit=1,
		)
	if not shipments:
		return None
	return SHIPMENT_STATUS_LADDER.get(cstr(shipments[0].custom_shipment_status))


def get_delivery_note_lines(sales_order_name, docstatus=None, *, for_update: bool = False) -> list[dict]:
	delivery_note = DocType("Delivery Note")
	delivery_note_item = DocType("Delivery Note Item")
	query = (
		frappe.qb.from_(delivery_note_item)
		.join(delivery_note)
		.on(delivery_note.name == delivery_note_item.parent)
		.select(
			delivery_note.name,
			delivery_note.docstatus,
			delivery_note.is_return,
			delivery_note.creation,
			delivery_note.custom_fulfilment_status,
			delivery_note_item.qty,
		)
		.where((delivery_note_item.against_sales_order == sales_order_name) & (delivery_note.docstatus < 2))
	)
	if docstatus is not None:
		query = query.where(delivery_note.docstatus == docstatus)
	if for_update:
		with latest_committed_reads():
			return query.for_update().run(as_dict=True)
	return query.run(as_dict=True)


def get_first_option_photos(option_names: list) -> dict:
	"""The first gallery photo of each Style Attribute Variant, in gallery order."""
	unique_options = list(dict.fromkeys(option_names))
	if not unique_options:
		return {}
	first_photo_by_option = {}
	for chunk in create_batch(unique_options, IN_CLAUSE_CHUNK_SIZE):
		for row in frappe.get_all(
			"Website Slideshow Item",
			filters={"parent": ["in", chunk], "parenttype": "Style Attribute Variant", "idx": 1},
			fields=["parent", "image"],
		):
			if row.image:
				first_photo_by_option[row.parent] = row.image
	missing = [name for name in unique_options if name not in first_photo_by_option]
	for chunk in create_batch(missing, IN_CLAUSE_CHUNK_SIZE):
		for row in frappe.get_all(
			"Website Slideshow Item",
			filters={"parent": ["in", chunk], "parenttype": "Style Attribute Variant"},
			fields=["parent", "image"],
			order_by="idx asc",
		):
			if row.image:
				first_photo_by_option.setdefault(row.parent, row.image)
	return first_photo_by_option


def get_item_images(item_codes: list) -> dict:
	"""Matches the option on the item's attribute value, not Color Size Item: a size taken off sale loses
	its row there but still sits on old orders."""
	if not item_codes:
		return {}

	items = frappe.get_all(
		"Item", filters={"name": ["in", item_codes]}, fields=["name", "image", "variant_of"]
	)
	template_by_item_code = {row.name: row.variant_of or row.name for row in items}
	templates = list(set(template_by_item_code.values()))
	options = read_product_options(templates)
	covers = pick_product_covers(templates, options)

	photo_by_option_key = {
		(option.template, option.attribute_name, option.attribute_value): option.photo
		for option in options
		if option.photo
	}
	option_photo_by_item_code = {}
	for row in frappe.get_all(
		"Item Variant Attribute",
		filters={"parent": ["in", item_codes], "parenttype": "Item"},
		fields=["parent", "attribute", "attribute_value"],
	):
		photo = photo_by_option_key.get(
			(template_by_item_code.get(row.parent), row.attribute, row.attribute_value)
		)
		if photo:
			option_photo_by_item_code.setdefault(row.parent, photo)

	return {
		row.name: row.image
		or option_photo_by_item_code.get(row.name)
		or covers.get(template_by_item_code[row.name])
		for row in items
	}


def get_product_covers(templates: list) -> dict:
	"""A dashboard-created product never sets Item.image, so its cover is its earliest option's first photo."""
	if not templates:
		return {}
	return pick_product_covers(templates, read_product_options(templates))


def read_product_options(templates: list) -> list:
	configurators = frappe.get_all(
		"Style Attribute Configurator",
		filters={"item_template": ["in", templates]},
		fields=["name", "item_template"],
	)
	template_by_configurator = {row.name: row.item_template for row in configurators}
	if not template_by_configurator:
		return []

	options = frappe.get_all(
		"Style Attribute Variant",
		filters={"configurator": ["in", list(template_by_configurator)]},
		fields=["name", "configurator", "attribute_name", "attribute_value"],
		order_by="creation asc",
	)
	first_photo_by_option = get_first_option_photos([option.name for option in options])

	for option in options:
		option.template = template_by_configurator[option.configurator]
		option.photo = first_photo_by_option.get(option.name)
	return options


def pick_product_covers(templates: list, options: list) -> dict:
	image_by_template = dict(
		frappe.get_all("Item", filters={"name": ["in", templates]}, fields=["name", "image"], as_list=True)
	)
	covers = {}
	for template in templates:
		covers[template] = image_by_template.get(template) or next(
			(option.photo for option in options if option.template == template and option.photo), None
		)
	return covers
