# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.query_builder import Order
from frappe.query_builder.functions import Count, Sum
from frappe.utils import create_batch
from frappe.utils.data import cint, cstr, flt
from pypika.analytics import Count as WindowCount
from pypika.terms import ExistsCriterion, PseudoColumn, Star

from commera.catalog.collection_products import is_product
from commera.catalog.collections import (
	build_collection_condition,
	get_collection_criterion,
	get_collection_titles,
	get_template_collections,
	product_names,
)
from commera.catalog.images import get_first_option_photos, get_product_covers
from commera.catalog.pricing import get_size_prices
from commera.catalog.variants import get_ecommerce_stock
from commera.orders.queries import get_permitted_orders_query, is_webshop_order
from commera.platform.list_query import get_list_order_by, parse_list_conditions
from commera.platform.store_config import IN_CLAUSE_CHUNK_SIZE, get_store_currency

PAGE_LENGTH = 20
TOP_PRODUCTS_LIMIT = 4
LOW_STOCK_THRESHOLD = 5

# The Products list sorts these columns in SQL; stock and price aggregate across sizes after.
PRODUCT_SORT_FIELDS = {"title": "item_name", "updated": "modified"}
PRODUCT_ROW_SORTS = {"stock": "stock", "price": "price_from"}

# The bulk pricing list sorts by when an option changed, its product's title, or its first size's rate.
PRICING_SORTS = {"updated": None, "title": None, "price": "default_rate", "discounted_price": "sale_rate"}

# What the Filter control on the Products screen may narrow by, and the values each row holds for it.
PRODUCT_FILTER_VALUES = {
	"collection": lambda product: product["collection_names"],
	"stock_status": lambda product: [product["stock_status"]] if product["stock_status"] else [],
}
STOCK_STATUSES = ("in_stock", "low", "out")
CONDITION_MATCHERS = {
	"=": lambda values, wanted: wanted in values,
	"!=": lambda values, wanted: wanted not in values,
	"in": lambda values, wanted: bool(set(values) & set(wanted)),
	"not in": lambda values, wanted: not set(values) & set(wanted),
	"is": lambda values, wanted: bool(values) == (wanted == "set"),
}


def read_product_list(
	search: str | None = None,
	collection: str | None = None,
	disabled: int | None = None,
	published: int | None = None,
	start: int = 0,
	page_length: int = PAGE_LENGTH,
	sort_by: str = "updated",
	sort_order: str = "desc",
	conditions: list | str | None = None,
) -> dict:
	"""One call, one complete Products screen with every lookup batched across rows."""
	start = cint(start)
	page_length = cint(page_length) or PAGE_LENGTH
	conditions = parse_product_conditions(conditions)
	query = get_products_query(search, collection, disabled, published)

	if sort_by in PRODUCT_SORT_FIELDS and not conditions:
		templates, total = get_template_page(query, sort_by, sort_order, start, page_length)
		products = get_product_rows(templates)
	else:
		products = get_matching_product_rows(query, conditions, sort_by, sort_order)
		total = len(products)
		products = products[start : start + page_length]

	return {
		"products": products,
		"total": total,
		"tab_counts": {"unpublished": count_unpublished(search, collection, conditions)},
		"currency": get_store_currency(),
	}


def read_pricing_rows(
	search: str | None = None,
	collection: str | None = None,
	start: int = 0,
	page_length: int = PAGE_LENGTH,
	sort_by: str = "updated",
	sort_order: str = "desc",
	conditions: list | str | None = None,
) -> dict:
	"""One row per sellable option (Style Attribute Variant) carrying each variant's default and sale rates."""
	if sort_by not in PRICING_SORTS:
		frappe.throw(_("Cannot sort by {0}.").format(sort_by))
	conditions = parse_list_conditions(conditions, ("collection",))
	currency = get_store_currency()
	start = cint(start)
	page_length = cint(page_length) or PAGE_LENGTH

	configurators = frappe.get_all("Style Attribute Configurator", fields=["name", "item_template"])
	if not configurators:
		return {"rows": [], "total": 0, "currency": currency}
	templates_by_configurator = {row.name: row.item_template for row in configurators}

	item = frappe.qb.DocType("Item")
	item_filters = [["name", "in", product_names(templates_by_configurator.values(), collection)]]
	# A gift card's price is its amount, so this screen has nothing to edit on it.
	item_filters.append(["commera_is_gift_card", "=", 0])
	item_filters += [build_collection_condition(item.name, *row[1:]) for row in conditions]
	templates = frappe.get_all("Item", filters=item_filters, fields=["name", "item_name"])
	if not templates:
		return {"rows": [], "total": 0, "currency": currency}
	title_by_template = {row.name: row.item_name for row in templates}
	listed_configurators = [
		name for name, template in templates_by_configurator.items() if template in title_by_template
	]

	variant_filters = {"configurator": ["in", listed_configurators]}
	or_filters = get_pricing_search_filters(search, templates_by_configurator, title_by_template)
	if sort_by == "updated":
		variants, total = get_pricing_page(variant_filters, or_filters, sort_order, start, page_length)
	else:
		variants = frappe.get_all(
			"Style Attribute Variant",
			filters=variant_filters,
			or_filters=or_filters,
			fields=["name", "configurator", "attribute_value", "display_name", "item_style"],
			order_by="modified desc, name desc",
		)
		total = len(variants)
	if not variants:
		return {"rows": [], "total": total, "currency": currency}

	rows = PricingRows(variants, templates_by_configurator, title_by_template)
	if sort_by == "updated":
		return {"rows": rows.get_rows(variants), "total": total, "currency": currency}
	ordered = rows.sort(variants, sort_by, sort_order)
	return {"rows": rows.get_rows(ordered[start : start + page_length]), "total": total, "currency": currency}


def get_pricing_search_filters(search, templates_by_configurator: dict, title_by_template: dict):
	"""A search matches the product title, an option's name or a size's SKU."""
	needle = cstr(search).strip()
	if not needle:
		return None
	casefolded = needle.casefold()
	titled = [
		name
		for name, template in templates_by_configurator.items()
		if casefolded in cstr(title_by_template.get(template)).casefold()
	]
	by_sku = frappe.get_all(
		"Color Size Item",
		filters={"parenttype": "Style Attribute Variant", "item_code": ["like", f"%{needle}%"]},
		pluck="parent",
	)
	or_filters = [["attribute_value", "like", f"%{needle}%"], ["display_name", "like", f"%{needle}%"]]
	if titled:
		or_filters.append(["configurator", "in", titled])
	if by_sku:
		or_filters.append(["name", "in", list(set(by_sku))])
	return or_filters


def get_pricing_page(variant_filters: dict, or_filters, sort_order: str, start: int, page_length: int):
	"""One page of options, most recently changed first, and how many match in all."""
	direction = "asc" if sort_order == "asc" else "desc"
	total = frappe.qb.get_query(
		"Style Attribute Variant", fields=[Count("*")], filters=variant_filters, or_filters=or_filters
	).run()[0][0]
	variants = frappe.get_all(
		"Style Attribute Variant",
		filters=variant_filters,
		or_filters=or_filters,
		fields=["name", "configurator", "attribute_value", "display_name", "item_style"],
		# The name breaks ties, so variants saved together cannot repeat or vanish across pages.
		order_by=f"modified {direction}, name {direction}",
		start=start,
		page_length=page_length,
	)
	return variants, total


class PricingRows:
	"""The bulk pricing screen's rows, with every size, price and photo lookup batched."""

	def __init__(self, variants: list, templates_by_configurator: dict, title_by_template: dict):
		self.templates_by_configurator = templates_by_configurator
		self.title_by_template = title_by_template
		variant_names = [row.name for row in variants]
		sizes = frappe.get_all(
			"Color Size Item",
			filters={"parent": ["in", variant_names], "parenttype": "Style Attribute Variant"},
			fields=["parent", "size", "item_code"],
			order_by="idx asc",
		)
		# The first size (by idx) stands in for the whole variant on the bulk pricing screen.
		self.first_size = {}
		self.size_count = {}
		for row in sizes:
			self.size_count[row.parent] = self.size_count.get(row.parent, 0) + 1
			self.first_size.setdefault(row.parent, row)
		item_codes = [row.item_code for row in self.first_size.values() if row.item_code]
		self.prices = get_size_prices(item_codes)
		self.variant_names = variant_names

	def get_title(self, variant) -> str:
		template = self.templates_by_configurator.get(variant.configurator)
		return self.title_by_template.get(template, template)

	def get_price(self, variant) -> dict:
		size = self.first_size.get(variant.name)
		return self.prices.get(cstr(size.item_code), {}) if size else {}

	def sort(self, variants: list, sort_by: str, sort_order: str) -> list:
		"""An option without the value, such as one with no sale price, goes last either way."""
		if sort_by == "title":
			return sorted(
				variants, key=lambda row: cstr(self.get_title(row)).casefold(), reverse=sort_order == "desc"
			)
		rate = PRICING_SORTS[sort_by]
		known = [row for row in variants if self.get_price(row).get(rate) is not None]
		unknown = [row for row in variants if self.get_price(row).get(rate) is None]
		return (
			sorted(known, key=lambda row: self.get_price(row)[rate], reverse=sort_order == "desc") + unknown
		)

	def get_rows(self, variants: list) -> list:
		photos = get_first_option_photos([row.name for row in variants])
		rows = []
		for row in variants:
			size = self.first_size.get(row.name)
			price = self.get_price(row)
			rows.append(
				{
					"name": row.name,
					"title": self.get_title(row),
					"product_name": self.templates_by_configurator.get(row.configurator) or row.item_style,
					"subtitle": row.attribute_value or row.display_name,
					"sku": size.item_code if size else None,
					"image": photos.get(row.name),
					"default_rate": price.get("default_rate"),
					"sale_rate": price.get("sale_rate"),
					"size_count": self.size_count.get(row.name, 0),
				}
			)
		return rows


def read_top_products(limit: int = TOP_PRODUCTS_LIMIT) -> dict:
	"""Home screen bestsellers, one row per product template; drafts count as webshop sales."""
	sales_order = frappe.qb.DocType("Sales Order")
	sales_order_item = frappe.qb.DocType("Sales Order Item")
	color_size_item = frappe.qb.DocType("Color Size Item")
	variant = frappe.qb.DocType("Style Attribute Variant")
	configurator = frappe.qb.DocType("Style Attribute Configurator")
	revenue = Sum(sales_order_item.base_amount)

	rows = (
		frappe.qb.from_(sales_order_item)
		.join(sales_order)
		.on(sales_order.name == sales_order_item.parent)
		.join(color_size_item)
		.on(
			(color_size_item.item_code == sales_order_item.item_code)
			& (color_size_item.parenttype == "Style Attribute Variant")
		)
		.join(variant)
		.on(variant.name == color_size_item.parent)
		.join(configurator)
		.on(configurator.name == variant.configurator)
		.select(configurator.item_template, Sum(sales_order_item.qty), revenue)
		.where(is_webshop_order(sales_order))
		.where(sales_order.name.isin(get_permitted_orders_query(["name"])))
		.groupby(configurator.item_template)
		.orderby(revenue, order=Order.desc)
		.limit(cint(limit) or TOP_PRODUCTS_LIMIT)
		.run()
	)
	currency = get_store_currency()
	if not rows:
		return {"products": [], "currency": currency}

	templates = [row[0] for row in rows]
	items_by_name = {
		row.name: row
		for row in frappe.get_all(
			"Item", filters={"name": ["in", templates]}, fields=["name", "item_name", "is_stock_item"]
		)
	}

	configurators = frappe.get_all(
		"Style Attribute Configurator",
		filters={"item_template": ["in", templates]},
		fields=["name", "item_template"],
	)
	template_by_configurator = {row.name: row.item_template for row in configurators}
	template_variants = (
		frappe.get_all(
			"Style Attribute Variant",
			filters={"configurator": ["in", list(template_by_configurator)]},
			fields=["name", "configurator"],
		)
		if configurators
		else []
	)
	template_by_variant = {
		row.name: template_by_configurator.get(row.configurator) for row in template_variants
	}
	sizes = (
		frappe.get_all(
			"Color Size Item",
			filters={"parent": ["in", list(template_by_variant)], "parenttype": "Style Attribute Variant"},
			fields=["parent", "item_code"],
		)
		if template_by_variant
		else []
	)
	item_codes_by_template = {}
	for row in sizes:
		template = template_by_variant.get(row.parent)
		if template and row.item_code:
			item_codes_by_template.setdefault(template, []).append(row.item_code)
	all_item_codes = [code for codes in item_codes_by_template.values() for code in codes]
	stock_by_item_code = get_ecommerce_stock(all_item_codes)
	covers = get_product_covers(templates)

	return {
		"products": [
			{
				"name": row[0],
				"title": items_by_name.get(row[0], {}).get("item_name") or row[0],
				"image": covers.get(row[0]),
				"units": cint(row[1]),
				"revenue": flt(row[2]),
				"tracks_stock": bool(cint(items_by_name.get(row[0], {}).get("is_stock_item", 1))),
				"stock": (
					sum(stock_by_item_code.get(code, 0) for code in item_codes_by_template.get(row[0], []))
					if cint(items_by_name.get(row[0], {}).get("is_stock_item", 1))
					else None
				),
			}
			for row in rows
		],
		"currency": currency,
	}


def get_product_chain(item_template: str | int) -> dict:
	"""One product's configurators, options and sellable size item codes in three batched queries."""
	configurators = frappe.get_all(
		"Style Attribute Configurator", filters={"item_template": item_template}, pluck="name"
	)
	variant_names = (
		frappe.get_all(
			"Style Attribute Variant", filters={"configurator": ["in", configurators]}, pluck="name"
		)
		if configurators
		else []
	)
	sizes = (
		frappe.get_all(
			"Color Size Item",
			filters={"parent": ["in", variant_names], "parenttype": "Style Attribute Variant"},
			fields=["item_code"],
		)
		if variant_names
		else []
	)

	return {
		"configurators": configurators,
		"variants": variant_names,
		"item_codes": list({row.item_code for row in sizes if row.item_code}),
	}


class ProductSummaries:
	"""Each listed product's options, prices, stock and collections, read in batched queries."""

	def __init__(self, item_templates: list):
		self.collections = get_template_collections(item_templates)
		self.collection_titles = get_collection_titles(
			{name for names in self.collections.values() for name in names}
		)
		self.variants_by_template = get_list_variants(item_templates)
		variant_names = [row.name for rows in self.variants_by_template.values() for row in rows]
		self.item_codes_by_variant = get_item_codes_by_variant(variant_names)
		item_codes = [code for codes in self.item_codes_by_variant.values() for code in codes]
		self.prices = get_size_prices(item_codes)
		self.stock = get_ecommerce_stock(item_codes)
		self.low_levels = get_low_stock_levels(item_codes)
		# A dashboard-created product never sets Item.image, so it falls back to the first option image.
		self.photos = get_first_option_photos(variant_names)

	def get_row(self, template) -> dict:
		variants = self.variants_by_template.get(template.name, [])
		item_codes = [code for row in variants for code in self.item_codes_by_variant.get(row.name, [])]
		tracks_stock = bool(cint(template.get("is_stock_item", 1)))
		quantities = {code: self.stock.get(code, 0) for code in item_codes} if tracks_stock else {}
		stock_info = (
			self.get_stock(quantities)
			if tracks_stock
			else {"stock": None, "variants_out": 0, "variants_low": 0, "stock_status": None}
		)
		return {
			"name": template.name,
			"title": template.item_name,
			"image": template.image
			or next((self.photos[row.name] for row in variants if row.name in self.photos), None),
			"category": template.item_group,
			"collections": [self.collection_titles[name] for name in self.collections.get(template.name, [])],
			"collection_names": self.collections.get(template.name, []),
			"disabled": bool(template.disabled),
			"tracks_stock": tracks_stock,
			"updated": template.modified,
			"variant_count": len(variants),
			"published_count": sum(1 for row in variants if row.is_published),
			**self.get_price_range(item_codes),
			**stock_info,
			"variants": [
				{
					"name": row.name,
					"option": row.attribute_value or row.display_name,
					"is_published": bool(row.is_published),
					"route": row.route,
					"size_count": len(self.item_codes_by_variant.get(row.name, [])),
				}
				for row in variants
			],
		}

	def get_price_range(self, item_codes: list) -> dict:
		"""What shoppers pay, from lowest to highest, and the struck-through list price when every size
		sells at one price below one list price."""
		prices = [self.prices[code] for code in item_codes if code in self.prices]
		rates = [
			price["default_rate"] if price["sale_rate"] is None else price["sale_rate"] for price in prices
		]
		rates = [rate for rate in rates if rate is not None]
		if not rates:
			return {"price_from": None, "price_to": None, "compare_at": None}
		list_prices = {price["default_rate"] for price in prices}
		list_price = list_prices.pop() if len(list_prices) == 1 else None
		single_rate = min(rates) == max(rates)
		on_sale = single_rate and list_price is not None and list_price > rates[0]
		return {
			"price_from": min(rates),
			"price_to": max(rates),
			"compare_at": list_price if on_sale else None,
		}

	def get_stock(self, quantities: dict) -> dict:
		"""The total on hand, how many sizes are out or at their low-stock level, and the status they add
		up to: out when no size can sell, low when any size is out or low."""
		out = [code for code, quantity in quantities.items() if quantity <= 0]
		low = [
			code
			for code, quantity in quantities.items()
			if 0 < quantity <= self.low_levels.get(code, LOW_STOCK_THRESHOLD)
		]
		if len(out) == len(quantities):
			status = "out"
		else:
			status = "low" if out or low else "in_stock"
		return {
			"stock": sum(quantities.values()),
			"variants_out": len(out),
			"variants_low": len(low),
			"stock_status": status,
		}


def count_unpublished(search, collection, conditions: list) -> int:
	"""The Not published tab's size under the screen's search and filters: drafts waiting on the merchant."""
	query = get_products_query(search, collection, disabled=0, published=0)
	if conditions:
		return len(get_matching_product_rows(query, conditions, "updated", "desc"))
	return cint(query.select(Count("*")).run()[0][0])


def get_products_query(search, collection, disabled, published):
	"""The products the tabs, the search and a collection link narrow the list to."""
	sac = frappe.qb.DocType("Style Attribute Configurator")
	item = frappe.qb.DocType("Item")
	sav = frappe.qb.DocType("Style Attribute Variant")

	query = frappe.qb.from_(item).where(is_product(item))
	if collection:
		query = query.where(get_collection_criterion(collection))
	if published is not None:
		is_published = ExistsCriterion(
			frappe.qb.from_(sav)
			.join(sac)
			.on(sac.name == sav.configurator)
			.select(1)
			.where((sac.item_template == item.name) & (sav.is_published == 1))
		)
		query = query.where(is_published if cint(published) else is_published.negate())
	if search:
		query = query.where(item.item_name.like(f"%{search}%"))
	if disabled is not None:
		query = query.where(item.disabled == cint(disabled))
	return query


def select_templates(query, sort_by: str, sort_order: str):
	item = frappe.qb.DocType("Item")
	order_by = get_list_order_by(PRODUCT_SORT_FIELDS, sort_by, sort_order)
	return query.select(
		item.name,
		item.item_name,
		item.image,
		item.item_group,
		item.disabled,
		item.is_stock_item,
		item.modified,
	).orderby(PseudoColumn(order_by))


def get_template_page(query, sort_by: str, sort_order: str, start: int, page_length: int):
	"""One page of products sorted by a column of their own, and how many match in all."""
	templates = (
		select_templates(query, sort_by, sort_order)
		.select(WindowCount(Star()).over().as_("_total_count"))
		.limit(page_length)
		.offset(start)
	).run(as_dict=True)
	if templates:
		return templates, cint(templates[0]._total_count)
	return [], 0 if start == 0 else cint(query.select(Count("*")).run()[0][0])


def get_matching_product_rows(query, conditions: list, sort_by: str, sort_order: str) -> list:
	"""Every matching product as a row, for a filter or a sort on what its sizes add up to."""
	if sort_by not in PRODUCT_SORT_FIELDS and sort_by not in PRODUCT_ROW_SORTS:
		frappe.throw(_("Cannot sort by {0}.").format(sort_by))
	column = sort_by if sort_by in PRODUCT_SORT_FIELDS else "updated"
	# ponytail: reads every product the tabs and search leave, page in SQL if catalogs outgrow this
	products = get_product_rows(select_templates(query, column, sort_order).run(as_dict=True))
	products = [product for product in products if matches_conditions(product, conditions)]
	if sort_by in PRODUCT_ROW_SORTS:
		products = sort_product_rows(products, PRODUCT_ROW_SORTS[sort_by], sort_order)
	return products


def sort_product_rows(products: list, key: str, sort_order: str) -> list:
	"""A product without the value, such as one with no price yet, goes last either way."""
	known = [product for product in products if product[key] is not None]
	unknown = [product for product in products if product[key] is None]
	return sorted(known, key=lambda product: product[key], reverse=sort_order == "desc") + unknown


def parse_product_conditions(conditions: list | str | None) -> list:
	"""The Filter control's rows, limited to the fields, operators and stock statuses the list knows."""
	parsed = parse_list_conditions(conditions, tuple(PRODUCT_FILTER_VALUES))
	for fieldname, operator, value in parsed:
		if operator not in CONDITION_MATCHERS:
			frappe.throw(_("Cannot filter by {0} with {1}.").format(fieldname, operator))
		wanted = value if isinstance(value, list) else [value]
		if operator != "is" and fieldname == "stock_status" and not set(wanted) <= set(STOCK_STATUSES):
			frappe.throw(_("Unknown stock status {0}.").format(value))
	return parsed


def matches_conditions(product: dict, conditions: list) -> bool:
	return all(
		CONDITION_MATCHERS[operator](PRODUCT_FILTER_VALUES[fieldname](product), value)
		for fieldname, operator, value in conditions
	)


def get_product_rows(templates: list) -> list:
	"""The Products list's rows, in the order of `templates`."""
	if not templates:
		return []
	summaries = ProductSummaries([row.name for row in templates])
	return [summaries.get_row(template) for template in templates]


def get_list_variants(item_templates: list) -> dict:
	"""Each product's Style Attribute Variant rows, keyed by product."""
	configurators = frappe.get_all(
		"Style Attribute Configurator",
		filters={"item_template": ["in", item_templates]},
		fields=["name", "item_template"],
	)
	template_by_configurator = {row.name: row.item_template for row in configurators}
	if not template_by_configurator:
		return {}

	variants_by_template = {}
	for row in frappe.get_all(
		"Style Attribute Variant",
		filters={"configurator": ["in", list(template_by_configurator)]},
		fields=["name", "configurator", "attribute_value", "display_name", "is_published", "route"],
	):
		variants_by_template.setdefault(template_by_configurator[row.configurator], []).append(row)
	return variants_by_template


def get_item_codes_by_variant(variant_names: list) -> dict:
	if not variant_names:
		return {}
	item_codes_by_variant = {}
	for row in frappe.get_all(
		"Color Size Item",
		filters={"parent": ["in", variant_names], "parenttype": "Style Attribute Variant"},
		fields=["parent", "item_code"],
	):
		if row.item_code:
			item_codes_by_variant.setdefault(row.parent, []).append(cstr(row.item_code))
	return item_codes_by_variant


def get_size_stock(item_codes) -> dict:
	"""On-hand and committed (Bin.reserved_qty) for a set of sizes, keyed by item_code."""
	if not item_codes:
		return {}

	warehouse = frappe.get_cached_value("Commera Settings", "Commera Settings", "ecommerce_warehouse")
	if not warehouse:
		return {}

	rows = frappe.get_all(
		"Bin",
		filters={"item_code": ["in", item_codes], "warehouse": warehouse},
		fields=["item_code", "actual_qty", "reserved_qty"],
	)
	return {
		cstr(row.item_code): {"stock": flt(row.actual_qty), "committed": flt(row.reserved_qty)}
		for row in rows
	}


def get_low_stock_levels(item_codes) -> dict:
	"""The level each size is judged low at: Item.safety_stock where set, the store default otherwise."""
	if not item_codes:
		return {}

	levels = {}
	for item_code_chunk in create_batch(list(item_codes), IN_CLAUSE_CHUNK_SIZE):
		for row in frappe.get_all(
			"Item", filters={"name": ["in", item_code_chunk]}, fields=["name", "safety_stock"]
		):
			levels[cstr(row.name)] = cint(row.safety_stock) or LOW_STOCK_THRESHOLD
	return levels


def get_shared_level(low_stock_levels: dict) -> int | None:
	"""The level this product is called low at, or None when its sizes do not share one."""
	levels = set(low_stock_levels.values())
	return levels.pop() if len(levels) == 1 else None
