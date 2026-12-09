# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import itertools
import math

import frappe
from erpnext.controllers.item_variant import create_variant
from frappe import _
from frappe.query_builder import Case, Order
from frappe.query_builder.functions import Count, Sum
from frappe.utils import add_days, create_batch, nowdate
from frappe.utils.data import cint, cstr, flt
from pypika.analytics import Count as WindowCount
from pypika.terms import ExistsCriterion, PseudoColumn

from commera import telemetry
from commera.api.variant_pricing import (
	get_base_price_rows_by_key,
	get_selling_price_lists,
	get_size_item_codes,
	set_variant_prices,
)
from commera.base_prices import get_public_rates
from commera.commera_ecommerce.doctype.ecommerce_category.ecommerce_category import root_filter
from commera.data.product_taxonomy import (
	SUPERSEDED_VALUES,
	find_category,
	get_category_options,
	get_store_category_groups,
	search_categories,
)
from commera.plugin_events import add_changed_products
from commera.product_collections import (
	CATEGORY,
	COLLECTION_FILTERS,
	COLLECTION_PRODUCT,
	STORE_COLLECTIONS,
	add_collection_products,
	add_store_collections_parent,
	get_collections_by_product,
	get_product_configurators,
	get_seeded_item_groups,
	is_product,
	remove_collection_products,
	save_legacy_collections,
	set_collections,
)
from commera.product_options import (
	MAX_PRODUCT_OPTIONS,
	OPTION_ROW_FIELDS,
	OPTION_VALUES_FIELD,
	VARIANT_OPTION_VALUE,
)
from commera.shipping.item_specs import (
	SPEC_KEYS,
	get_shared_specs,
	get_shipping_specs,
	save_package_specs,
)
from commera.storefront_cache import bump_catalog
from commera.swatches import (
	COLOUR_ATTRIBUTE,
	DUPLICATE_COLOUR_ATTRIBUTE,
	ensure_default_swatch,
	get_default_colour,
	get_swatch_map,
)
from commera.utils import (
	IN_CLAUSE_CHUNK_SIZE,
	get_first_option_photos,
	get_product_covers,
	get_store_currency,
)

PAGE_LENGTH = 20
BULK_PRODUCT_LIMIT = 100

# Every doctype that makes a product historical, in the order a merchant would recognise. Storefront
# Analytics Event is a plain Link to Item that hooks.py deliberately does not ignore on delete.
HISTORY_BLOCKERS = (
	"Sales Order Item",
	"Delivery Note Item",
	"Sales Invoice Item",
	"Packing Slip Item",
	"Quotation Item",
	"Material Request Item",
	"Stock Ledger Entry",
	"Storefront Analytics Event",
)

# ERPNext's Item.on_trash deletes these itself, before the framework's link check ever runs, so an
# up-front check that counted them would refuse a product the real delete would have taken.
CLEARED_ON_ITEM_TRASH = ("Bin", "Item Price", "Ecommerce Category")


# The Products list sorts these columns in SQL. Stock and price are a sum and a minimum across a
# product's sizes, so the list works them out per product and sorts on them after.
PRODUCT_SORT_FIELDS = {"title": "item_name", "updated": "modified"}
PRODUCT_ROW_SORTS = {"stock": "stock", "price": "price_from"}

# What the Filter control on the Products screen may narrow by, and the values each row holds for it.
PRODUCT_FILTER_VALUES = {
	"collection": lambda product: product["collection_names"],
	"stock_status": lambda product: [product["stock_status"]],
}
STOCK_STATUSES = ("in_stock", "low", "out")
CONDITION_MATCHERS = {
	"=": lambda values, wanted: wanted in values,
	"!=": lambda values, wanted: wanted not in values,
	"in": lambda values, wanted: bool(set(values) & set(wanted)),
	"not in": lambda values, wanted: not set(values) & set(wanted),
	"is": lambda values, wanted: bool(values) == (wanted == "set"),
}


@frappe.whitelist()
@frappe.read_only()
def get_products(
	search: str | None = None,
	collection: str | None = None,
	disabled: int | None = None,
	published: int | None = None,
	start: int = 0,
	page_length: int = PAGE_LENGTH,
	sort_by: str = "updated",
	sort_order: str = "desc",
	conditions: list | str | None = None,
):
	"""One call, one complete Products screen.

	Every lookup is batched across the products it reads, so adding a column never costs a query per row.
	"""
	frappe.has_permission("Item", ptype="read", throw=True)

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
	row = frappe.qb.DocType(COLLECTION_PRODUCT)

	query = frappe.qb.from_(item).where(is_product(item))
	if collection:
		query = query.where(
			ExistsCriterion(
				frappe.qb.from_(row)
				.join(sac)
				.on(sac.name == row.product)
				.select(1)
				.where(
					(sac.item_template == item.name)
					& (row.parenttype == CATEGORY)
					& (row.parent == collection)
				)
			)
		)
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
	from commera.api.admin.orders import get_list_order_by

	item = frappe.qb.DocType("Item")
	order_by = get_list_order_by(PRODUCT_SORT_FIELDS, sort_by, sort_order)
	return query.select(
		item.name, item.item_name, item.image, item.item_group, item.disabled, item.modified
	).orderby(PseudoColumn(order_by))


def get_template_page(query, sort_by: str, sort_order: str, start: int, page_length: int):
	"""One page of products sorted by a column of their own, and how many match in all."""
	templates = (
		select_templates(query, sort_by, sort_order)
		.select(WindowCount("*").over().as_("_total_count"))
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
	from commera.api.admin.orders import parse_list_conditions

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


class ProductSummaries:
	"""Each listed product's options, prices, stock and collections, read in batched queries."""

	def __init__(self, item_templates: list):
		from commera.api.admin.inventory import get_low_stock_levels

		self.collections = get_template_collections(item_templates)
		self.collection_titles = get_collection_display_names(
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
		quantities = {code: self.stock.get(code, 0) for code in item_codes}
		return {
			"name": template.name,
			"title": template.item_name,
			"image": template.image
			or next((self.photos[row.name] for row in variants if row.name in self.photos), None),
			"category": template.item_group,
			"collections": [self.collection_titles[name] for name in self.collections.get(template.name, [])],
			"collection_names": self.collections.get(template.name, []),
			"disabled": bool(template.disabled),
			"updated": template.modified,
			"variant_count": len(variants),
			"published_count": sum(1 for row in variants if row.is_published),
			**self.get_price_range(item_codes),
			**self.get_stock(quantities),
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
		from commera.api.admin.inventory import LOW_STOCK_THRESHOLD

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


def get_default_rates(item_codes):
	if not item_codes:
		return {}

	default_price_list, _sale_price_list = get_selling_price_lists()
	price_rows_by_key = get_base_price_rows_by_key(item_codes, [default_price_list])
	return {
		item_code: flt(row.price_list_rate) for (item_code, _price_list), row in price_rows_by_key.items()
	}


def get_selling_rates(item_codes):
	"""The rate a shopper actually pays: the sale rate where one is set, the default otherwise.
	get_default_rates() is the list price - quoting that advertises the struck-through figure."""
	if not item_codes:
		return {}

	default_price_list, sale_price_list = get_selling_price_lists()
	price_rows_by_key = get_base_price_rows_by_key(item_codes, [default_price_list, sale_price_list])

	rates = {}
	for (item_code, price_list), row in price_rows_by_key.items():
		if price_list == sale_price_list:
			rates[item_code] = flt(row.price_list_rate)
		elif price_list == default_price_list:
			rates.setdefault(item_code, flt(row.price_list_rate))
	return rates


def get_ecommerce_stock(item_codes):
	if not item_codes:
		return {}

	warehouse = frappe.get_cached_value("Commera Settings", "Commera Settings", "ecommerce_warehouse")
	if not warehouse:
		# ponytail: stock reads as zero until the warehouse is set, revisit if multi-warehouse lands
		return {}

	rows = frappe.get_all(
		"Bin",
		filters={"item_code": ["in", item_codes], "warehouse": warehouse},
		fields=["item_code", "actual_qty"],
	)
	return {cstr(row.item_code): flt(row.actual_qty) for row in rows}


def get_size_prices(item_codes):
	if not item_codes:
		return {}

	default_price_list, sale_price_list = get_selling_price_lists()
	price_rows_by_key = get_base_price_rows_by_key(item_codes, [default_price_list, sale_price_list])

	prices = {}
	for (item_code, price_list), row in price_rows_by_key.items():
		bucket = prices.setdefault(item_code, {"default_rate": None, "sale_rate": None})
		if price_list == default_price_list:
			bucket["default_rate"] = flt(row.price_list_rate)
		elif price_list == sale_price_list:
			bucket["sale_rate"] = flt(row.price_list_rate)
	return prices


def get_size_stock(item_codes):
	"""On-hand and committed (Bin.reserved_qty) for a set of sizes, keyed by item_code - a superset
	of get_ecommerce_stock() above, which only serves the list screen's summed total."""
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


def get_restock_level(item_codes):
	"""The level this product is called low at, or None when its sizes do not share one. Reads
	inventory.get_low_stock_levels(), so the Stock screen cannot judge a size by a different number."""
	from commera.api.admin.inventory import get_low_stock_levels

	if not item_codes:
		return None

	levels = set(get_low_stock_levels(item_codes).values())
	return levels.pop() if len(levels) == 1 else None


def get_product_chain(item_template: str | int):
	"""One product's configurators, options and sellable size item codes, in three batched queries -
	the same traversal get_product() walks, shared by the whole-product operations below."""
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


def get_category(category: str) -> str:
	"""A product's category is a leaf Item Group: ERPNext files the product's accounting under it."""
	item_group = frappe.db.get_value(
		"Item Group", cstr(category).strip(), ["name", "lft", "rgt"], as_dict=True
	)
	if not item_group:
		frappe.throw(_("Category {0} does not exist.").format(category))
	if item_group.rgt != item_group.lft + 1:
		frappe.throw(
			_("{0} holds other categories, so products cannot be filed under it.").format(item_group.name)
		)
	return item_group.name


def get_collection(collection: str) -> str:
	name = frappe.db.get_value(CATEGORY, {"name": cstr(collection).strip(), **COLLECTION_FILTERS}, "name")
	if not name:
		frappe.throw(_("Collection {0} does not exist.").format(collection))
	return name


def parse_collections(collections: list | str | None) -> list:
	collections = frappe.parse_json(collections) if isinstance(collections, str) else collections
	if collections is None:
		return []
	if not isinstance(collections, list):
		frappe.throw(_("Collections could not be read."))
	names = list(dict.fromkeys(cstr(name).strip() for name in collections if cstr(name).strip()))
	if not names:
		return []
	found = set(frappe.get_all(CATEGORY, filters={"name": ["in", names], **COLLECTION_FILTERS}, pluck="name"))
	for name in names:
		if name not in found:
			frappe.throw(_("Collection {0} does not exist.").format(name))
	return names


def parse_item_templates(item_templates: list | str) -> list:
	item_templates = frappe.parse_json(item_templates)
	if not isinstance(item_templates, list) or not item_templates:
		frappe.throw(_("Select at least one product."))
	if len(item_templates) > BULK_PRODUCT_LIMIT:
		frappe.throw(_("Change at most {0} products at a time.").format(BULK_PRODUCT_LIMIT))
	return list(dict.fromkeys(cstr(name) for name in item_templates))


def get_collection_templates(collection: str) -> list:
	"""The collection's products in display order, as Item templates."""
	row = frappe.qb.DocType(COLLECTION_PRODUCT)
	sac = frappe.qb.DocType("Style Attribute Configurator")
	return (
		frappe.qb.from_(row)
		.join(sac)
		.on(sac.name == row.product)
		.select(sac.item_template)
		.where((row.parenttype == CATEGORY) & (row.parent == collection))
		.orderby(row.idx)
	).run(pluck=True)


def product_names(item_templates, collection: str | None = None) -> list:
	"""The given products, narrowed to those in `collection` when one is given."""
	item_templates = set(item_templates)
	if collection:
		item_templates &= set(get_collection_templates(collection))
	return list(item_templates)


def get_template_collections(item_templates) -> dict[str, list[str]]:
	"""Each product's collections, in tree order."""
	configurators = get_product_configurators(item_templates)
	collections_by_product = get_collections_by_product(configurators.values())
	return {
		template: collections_by_product.get(configurator, [])
		for template, configurator in configurators.items()
	}


def get_collection_display_names(collections) -> dict[str, str]:
	if not collections:
		return {}
	return dict(
		frappe.get_all(
			CATEGORY,
			filters={"name": ["in", list(collections)]},
			fields=["name", "display_name"],
			as_list=True,
		)
	)


def get_variant_names(item_templates: list) -> list:
	"""Every option of a set of products, in two queries however many products are passed."""
	if not item_templates:
		return []

	configurators = frappe.get_all(
		"Style Attribute Configurator", filters={"item_template": ["in", item_templates]}, pluck="name"
	)
	if not configurators:
		return []
	return frappe.get_all(
		"Style Attribute Variant", filters={"configurator": ["in", configurators]}, pluck="name"
	)


def save_variant_collections(item_templates: list) -> None:
	"""Re-file the products' pages under their category and re-index the rest.
	update_item_group() only fills Style Attribute Variant.item_group while it is blank."""
	for variant_name in get_variant_names(item_templates):
		# ponytail: one save per option so update_item_group and the search sync hooks run; move to
		# a background job if a store ever files more options at once than a request can carry.
		variant = frappe.get_doc("Style Attribute Variant", variant_name)
		variant.item_group = None
		variant.save()


@frappe.whitelist()
@frappe.read_only()
def get_pricing_rows(
	search: str | None = None,
	collection: str | None = None,
	start: int = 0,
	page_length: int = PAGE_LENGTH,
):
	"""One row per sellable option (Style Attribute Variant) - the unit Pricing.vue prices. Reuses
	get_products()'s batched joins at variant grain, carrying each variant's own default_rate/sale_rate."""
	frappe.has_permission("Item", ptype="read", throw=True)

	currency = get_store_currency()

	start = cint(start)
	page_length = cint(page_length) or PAGE_LENGTH

	configurators = frappe.get_all("Style Attribute Configurator", fields=["name", "item_template"])
	if not configurators:
		return {"rows": [], "total": 0, "currency": currency}
	templates_by_configurator = {row.name: row.item_template for row in configurators}

	item_filters = {"name": ["in", product_names(templates_by_configurator.values(), collection)]}
	if search:
		item_filters["item_name"] = ["like", f"%{search}%"]

	templates = frappe.get_all("Item", filters=item_filters, fields=["name", "item_name"])
	if not templates:
		return {"rows": [], "total": 0, "currency": currency}
	title_by_template = {row.name: row.item_name for row in templates}
	template_names = set(title_by_template)
	page_configurators = [
		name for name, template in templates_by_configurator.items() if template in template_names
	]

	variant_filters = {"configurator": ["in", page_configurators]}
	total = frappe.db.count("Style Attribute Variant", variant_filters)
	variants = frappe.get_all(
		"Style Attribute Variant",
		filters=variant_filters,
		fields=["name", "configurator", "attribute_value", "display_name"],
		order_by="modified desc",
		start=start,
		page_length=page_length,
	)
	if not variants:
		return {"rows": [], "total": total, "currency": currency}

	variant_names = [row.name for row in variants]
	sizes = frappe.get_all(
		"Color Size Item",
		filters={"parent": ["in", variant_names], "parenttype": "Style Attribute Variant"},
		fields=["parent", "size", "item_code"],
		order_by="idx asc",
	)

	# The first size (by idx) stands in for the whole variant - the same "one price for what is
	# really N size-level prices" convention VariantEditor.vue's matrix editor already uses.
	first_size_by_variant = {}
	size_count_by_variant = {}
	for row in sizes:
		size_count_by_variant[row.parent] = size_count_by_variant.get(row.parent, 0) + 1
		first_size_by_variant.setdefault(row.parent, row)

	item_codes = [row.item_code for row in first_size_by_variant.values() if row.item_code]
	prices_by_item_code = get_size_prices(item_codes)

	first_image_by_variant = get_first_option_photos(variant_names)

	rows = []
	for row in variants:
		template = templates_by_configurator.get(row.configurator)
		size = first_size_by_variant.get(row.name)
		price = prices_by_item_code.get(cstr(size.item_code), {}) if size else {}
		rows.append(
			{
				"name": row.name,
				"title": title_by_template.get(template, template),
				"subtitle": row.attribute_value or row.display_name,
				"sku": size.item_code if size else None,
				"image": first_image_by_variant.get(row.name),
				"default_rate": price.get("default_rate"),
				"sale_rate": price.get("sale_rate"),
				"size_count": size_count_by_variant.get(row.name, 0),
			}
		)

	return {"rows": rows, "total": total, "currency": currency}


@frappe.whitelist()
@frappe.read_only()
def get_product(item_template: str):
	"""Everything one product's edit screen needs, in one call."""
	frappe.has_permission("Item", doc=item_template, ptype="read", throw=True)

	template = frappe.db.get_value(
		"Item",
		item_template,
		["name", "item_name", "image", "item_group", "description", "disabled", "modified", "has_variants"],
		as_dict=True,
	)
	if not template:
		frappe.throw(_("Product {0} not found").format(item_template))

	configurators = frappe.get_all(
		"Style Attribute Configurator",
		filters={"item_template": item_template},
		fields=["name", "item_attribute"],
	)
	variants = (
		frappe.get_all(
			"Style Attribute Variant",
			filters={"configurator": ["in", [row.name for row in configurators]]},
			fields=["name", "attribute_value", "display_name", "is_published", "route", "creation"],
			order_by="creation asc, name asc",
		)
		if configurators
		else []
	)
	variant_names = [row.name for row in variants]

	sizes = (
		sort_by_size_order(
			frappe.get_all(
				"Color Size Item",
				filters={"parent": ["in", variant_names], "parenttype": "Style Attribute Variant"},
				fields=["parent", "size", "item_code"],
				order_by="idx asc",
			),
			lambda row: row.size,
		)
		if variant_names
		else []
	)
	images = (
		frappe.get_all(
			"Website Slideshow Item",
			filters={"parent": ["in", variant_names], "parenttype": "Style Attribute Variant"},
			fields=["parent", "image"],
			order_by="idx asc",
		)
		if variant_names
		else []
	)

	item_codes = [row.item_code for row in sizes if row.item_code]
	option_attribute = configurators[0].item_attribute if configurators else None
	values_by_item = get_variant_values(item_codes)
	page_rank = {name: rank for rank, name in enumerate(variant_names)}
	options = get_current_options(
		option_attribute,
		[row.item_code for row in sorted(sizes, key=lambda row: page_rank[row.parent]) if row.item_code],
		values_by_item,
	)
	prices_by_item_code = get_size_prices(item_codes)
	stock_by_item_code = get_size_stock(item_codes)
	specs_by_item_code = get_shipping_specs(item_codes)
	restock_level = get_restock_level(item_codes)

	sizes_by_variant = {}
	for row in sizes:
		price = prices_by_item_code.get(cstr(row.item_code), {})
		stock = stock_by_item_code.get(cstr(row.item_code), {})
		specs = specs_by_item_code.get(cstr(row.item_code), {})
		sizes_by_variant.setdefault(row.parent, []).append(
			{
				"size": row.size,
				"item_code": row.item_code,
				"values": [
					values_by_item.get(row.item_code, {}).get(attribute) for attribute, _values in options
				],
				# default_rate is the MRP shown struck through once a sale_rate is set - product_detail.py's
				# get_discount_percent treats sale_rate as what the shopper actually pays.
				"default_rate": price.get("default_rate"),
				"sale_rate": price.get("sale_rate"),
				"stock": stock.get("stock", 0),
				"committed": stock.get("committed", 0),
				**{key: specs.get(key) for key in SPEC_KEYS},
			}
		)

	images_by_variant = {}
	for row in images:
		images_by_variant.setdefault(row.parent, []).append(row.image)

	variants = [
		row
		for row in variants
		if not (
			option_attribute != DEFAULT_OPTION_ATTRIBUTE
			and row.attribute_value == DEFAULT_OPTION_VALUE
			and not sizes_by_variant.get(row.name)
		)
	]
	variants = sort_by_first_item(variants, sizes_by_variant)
	blockers = get_publish_blockers([row.name for row in variants])

	return {
		"name": template.name,
		"title": template.item_name,
		"image": template.image,
		"category": template.item_group,
		"collections": get_collections_by_product([row.name for row in configurators]).get(
			configurators[0].name if configurators else None, []
		),
		"description": template.description,
		"disabled": bool(template.disabled),
		"updated": template.modified,
		"restock_level": restock_level,
		"option_attribute": option_attribute,
		"options": [{"attribute": attribute, "values": values} for attribute, values in options],
		"can_edit_options": bool(template.has_variants and configurators)
		and len(options) <= MAX_PRODUCT_OPTIONS,
		# In the Size attribute's order: from sparse colours alone, Red S/M and Blue S/L would merge as
		# S, L, M.
		"size_order": list(dict.fromkeys(row.size for row in sizes)),
		"variants": [
			{
				"name": row.name,
				"option": row.attribute_value or row.display_name,
				"is_published": bool(row.is_published),
				"route": row.route,
				"storefront_url": f"/products/{row.route}" if row.route else None,
				"sizes": sizes_by_variant.get(row.name, []),
				"images": images_by_variant.get(row.name, []),
				"blockers": blockers[row.name],
			}
			for row in variants
		],
		"recent_sales": get_recent_product_sales(item_codes),
	}


def sort_by_first_item(variants: list, sizes_by_variant: dict) -> list:
	"""Colours in the order the seller added them: generate_variants groups colour rows in no set order, so
	a colour's first item is the truer clock, and a colour with no items falls back to its own creation."""
	item_codes = [
		size["item_code"] for sizes in sizes_by_variant.values() for size in sizes if size["item_code"]
	]
	created = dict(
		frappe.get_all(
			"Item", filters={"name": ["in", item_codes]}, fields=["name", "creation"], as_list=True
		)
	)

	def first_created(variant):
		times = [
			created[size["item_code"]]
			for size in sizes_by_variant.get(variant.name, [])
			if size["item_code"] in created
		]
		return (min(times) if times else variant.creation, variant.name)

	return sorted(variants, key=first_created) if item_codes else variants


def get_recent_product_sales(item_codes, window_days: int = 30):
	"""Units/orders/revenue for one product's own sizes over the trailing window - a single query
	scoped to one product's item codes, not the store-wide scan orders.get_overview() runs."""
	if not item_codes:
		return {"window_days": window_days, "units_sold": 0, "order_count": 0, "revenue": 0}

	sales_order = frappe.qb.DocType("Sales Order")
	sales_order_item = frappe.qb.DocType("Sales Order Item")
	rows = (
		frappe.qb.from_(sales_order_item)
		.join(sales_order)
		.on(sales_order.name == sales_order_item.parent)
		.select(sales_order_item.qty, sales_order_item.amount, sales_order.name)
		.where(
			(sales_order_item.item_code.isin(item_codes))
			& (sales_order.docstatus == 1)
			& (sales_order.transaction_date >= add_days(nowdate(), -window_days))
		)
		.run(as_dict=True)
	)

	return {
		"window_days": window_days,
		"units_sold": sum(flt(row.qty) for row in rows),
		"order_count": len({row.name for row in rows}),
		"revenue": sum(flt(row.amount) for row in rows),
	}


TOP_PRODUCTS_LIMIT = 4


@frappe.whitelist()
@frappe.read_only()
def get_top_products(limit: int = TOP_PRODUCTS_LIMIT):
	"""Home screen bestsellers, one row per product template. A Sales Order Item's item_code is a single
	size, so this walks size -> variant -> configurator and sums in SQL; drafts count, as is_webshop_order does."""
	frappe.has_permission("Item", ptype="read", throw=True)

	from commera.api.admin.orders import is_webshop_order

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
		for row in frappe.get_all("Item", filters={"name": ["in", templates]}, fields=["name", "item_name"])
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
				"stock": sum(
					stock_by_item_code.get(code, 0) for code in item_codes_by_template.get(row[0], [])
				),
			}
			for row in rows
		],
		"currency": currency,
	}


def get_item_templates_by_item_code(item_codes):
	"""One batched hop from a sellable size (Sales Order Item.item_code / Bin.item_code) up to its product
	template - the same size -> variant -> configurator join get_top_products does inline."""
	if not item_codes:
		return {}

	color_size_item = frappe.qb.DocType("Color Size Item")
	variant = frappe.qb.DocType("Style Attribute Variant")
	configurator = frappe.qb.DocType("Style Attribute Configurator")
	rows = (
		frappe.qb.from_(color_size_item)
		.join(variant)
		.on(variant.name == color_size_item.parent)
		.join(configurator)
		.on(configurator.name == variant.configurator)
		.select(color_size_item.item_code, configurator.item_template)
		.where(color_size_item.parenttype == "Style Attribute Variant")
		.where(color_size_item.item_code.isin(item_codes))
		.run()
	)
	return {row[0]: row[1] for row in rows}


def get_publish_blockers(variant_names: list) -> dict[str, list[str]]:
	"""What keeps each color off the store, by Style Attribute Variant name: no sizes, or a size a shopper
	cannot pay for. Every publish path asks here, so the rules live in one place."""
	if not variant_names:
		return {}

	item_codes_by_variant = {name: [] for name in variant_names}
	for chunk in create_batch(list(item_codes_by_variant), IN_CLAUSE_CHUNK_SIZE):
		for row in frappe.get_all(
			"Color Size Item",
			filters={"parent": ["in", chunk], "parenttype": "Style Attribute Variant"},
			fields=["parent", "item_code"],
		):
			item_codes_by_variant[row.parent].append(cstr(row.item_code))

	rates = get_buyable_rates([code for codes in item_codes_by_variant.values() for code in codes])
	blockers = {}
	for name, item_codes in item_codes_by_variant.items():
		if not item_codes:
			blockers[name] = [_("Add at least one size")]
		elif any(rates.get(item_code, 0) <= 0 for item_code in item_codes):
			blockers[name] = [_("Add a price before publishing")]
		else:
			blockers[name] = []
	return blockers


def get_buyable_rates(item_codes: list) -> dict[str, float]:
	"""The rate a shopper pays today per item, as the storefront reads it (template rows included): the
	sale list where it has a row, else the default list. An item with neither is missing."""
	settings = frappe.get_cached_doc("Commera Settings")
	sale_rates, default_rates = {}, {}
	for row in get_public_rates(item_codes, [settings.default_price_list, settings.sale_price_list]):
		rates = sale_rates if row.price_list == settings.sale_price_list else default_rates
		rates[cstr(row.item_code)] = flt(row.rate)
	return {**default_rates, **sale_rates}


@frappe.whitelist()
def get_categories(search_text: str | None = None):
	frappe.has_permission("Item Group", ptype="read", throw=True)

	item_group = frappe.qb.DocType("Item Group")
	query = (
		get_store_collections_query(item_group, search_text)
		.select(item_group.name)
		.orderby(item_group.name)
		.limit(100)
	)
	return query.run(pluck=True)


def get_store_collections_query(item_group, search: str | None = None):
	"""Leaf Item Groups under Store Collections, plus any a product is filed under outside it.
	ERPNext's preset groups stay out, as add_to_store_collections leaves them where they are."""
	store_collections = frappe.qb.DocType("Item Group").as_("store_collections")
	item = frappe.qb.DocType("Item")
	filed = frappe.qb.from_(item).select(item.item_group).where(is_product(item))
	under_store_collections = (item_group.lft > store_collections.lft) & (
		item_group.rgt < store_collections.rgt
	)
	filed_outside = item_group.name.isin(filed) & item_group.name.notin(get_seeded_item_groups())
	query = (
		frappe.qb.from_(item_group)
		.left_join(store_collections)
		.on(store_collections.name == STORE_COLLECTIONS)
		.where(item_group.rgt == item_group.lft + 1)
		.where(under_store_collections | filed_outside)
	)
	if search:
		query = query.where(item_group.name.like(f"%{cstr(search)}%"))
	return query


@frappe.whitelist()
def get_default_category() -> str | None:
	"""Where a new product most likely goes: the category the last product was filed under, else the
	category the store made last."""
	frappe.has_permission("Item Group", ptype="read", throw=True)

	item_group = frappe.qb.DocType("Item Group")
	item = frappe.qb.DocType("Item")
	sac = frappe.qb.DocType("Style Attribute Configurator")

	last_used = (
		get_store_collections_query(item_group)
		.join(item)
		.on(item.item_group == item_group.name)
		.join(sac)
		.on(sac.item_template == item.name)
		.select(item.item_group)
		.orderby(item.creation, order=Order.desc)
		.limit(1)
	).run(pluck=True)
	if last_used:
		return last_used[0]

	newest = (
		get_store_collections_query(item_group)
		.select(item_group.name)
		.orderby(item_group.creation, order=Order.desc)
		.limit(1)
	).run(pluck=True)
	return newest[0] if newest else None


@frappe.whitelist(methods=["POST"])
def create_category(title: str):
	frappe.has_permission("Item Group", ptype="create", throw=True)
	return save_category(title)


def save_category(title: str):
	"""A new category is a leaf Item Group under Store Collections, and on_item_group_update gives it a
	hidden collection of the same name."""
	title = cstr(title).strip()
	if not title:
		frappe.throw(_("Enter a category name"))
	if frappe.db.exists("Item Group", title):
		frappe.throw(_("A category with this name already exists."), frappe.DuplicateEntryError)
	category = frappe.new_doc("Item Group")
	category.item_group_name = title
	category.parent_item_group = add_store_collections_parent()
	# custom_displayname is a site customization (mandatory, shopper-facing).
	category.custom_displayname = title
	category.insert()
	return {"name": category.name}


@frappe.whitelist()
def get_collections(search_text: str | None = None):
	"""Every collection as a picker option, labelled with its parents."""
	frappe.has_permission(CATEGORY, ptype="read", throw=True)

	options = []

	def walk(nodes, path):
		for node in nodes:
			label = f"{path} / {node['label']}" if path else node["label"]
			options.append({"value": node["name"], "label": label})
			walk(node["children"], label)

	walk(get_collection_tree(), "")
	needle = cstr(search_text).strip().lower()
	if needle:
		options = [option for option in options if needle in option["label"].lower()]
	return options[:100]


@frappe.whitelist()
def get_collection_nodes():
	frappe.has_permission(CATEGORY, ptype="read", throw=True)
	return get_collection_tree()


def get_collection_tree() -> list:
	"""Collections nested as the Collections page shows them. One under a menu entry shows at the top."""
	rows = frappe.get_all(
		CATEGORY,
		filters=COLLECTION_FILTERS,
		fields=["name", "display_name", "parent_ecommerce_category", "item_group"],
		order_by="display_order asc, display_name asc, name asc",
	)
	counts = get_collection_product_counts([row.name for row in rows])
	nodes = {
		row.name: {
			"name": row.name,
			"label": row.display_name,
			"count": counts.get(row.name, 0),
			"category": row.item_group,
			"children": [],
		}
		for row in rows
	}
	roots = []
	for row in rows:
		parent = nodes.get(row.parent_ecommerce_category)
		(parent["children"] if parent else roots).append(nodes[row.name])
	return roots


@frappe.whitelist()
def list_collections(search: str | None = None, start: int = 0, page_length: int = PAGE_LENGTH):
	start = cint(start)
	page_length = cint(page_length) or PAGE_LENGTH

	options = get_collections(search)
	page = options[start : start + page_length]
	counts = get_collection_product_counts([option["value"] for option in page])
	return {
		"collections": [
			{"name": option["value"], "title": option["label"], "count": counts.get(option["value"], 0)}
			for option in page
		],
		"total": len(options),
	}


def get_collection_product_counts(collection_names):
	"""How many products sit in each collection, in one grouped query regardless of how many collections."""
	if not collection_names:
		return {}

	row = frappe.qb.DocType(COLLECTION_PRODUCT)
	rows = (
		frappe.qb.from_(row)
		.select(row.parent, Count(row.product).distinct().as_("count"))
		.where((row.parenttype == CATEGORY) & row.parent.isin(collection_names))
		.groupby(row.parent)
	).run(as_dict=True)

	return {row.parent: row.count for row in rows}


@frappe.whitelist()
def get_collection_detail(collection: str):
	frappe.has_permission(CATEGORY, ptype="read", throw=True)

	collection = get_collection(collection)
	details = frappe.db.get_value(
		CATEGORY, collection, ["display_name", "parent_ecommerce_category", "item_group"], as_dict=True
	)
	templates = get_collection_templates(collection)
	items = (
		{
			row.name: row
			for row in frappe.get_all(
				"Item",
				filters={"name": ["in", templates]},
				fields=["name", "item_name", "image", "item_group", "disabled"],
			)
		}
		if templates
		else {}
	)
	covers = get_product_covers([name for name in templates if name in items and not items[name].image])
	return {
		"name": collection,
		"title": details.display_name,
		"parent": details.parent_ecommerce_category,
		"category": details.item_group,
		"products": [
			{
				"name": name,
				"title": items[name].item_name,
				"image": items[name].image or covers.get(name),
				"category": items[name].item_group,
				"disabled": bool(items[name].disabled),
			}
			for name in templates
			if name in items
		],
	}


@frappe.whitelist(methods=["POST"])
def create_collection(title: str, parent: str | None = None):
	collection = save_collection(title, parent)
	telemetry.capture("collection_created")
	return collection


def save_collection(title: str, parent: str | None = None):
	from commera.commera_ecommerce.doctype.commera_settings.navbar.navbar_manager import (
		get_unique_category_name,
		mark_as_group,
	)

	frappe.has_permission(CATEGORY, ptype="create", throw=True)

	parent = get_collection(parent) if cstr(parent).strip() else None
	title = get_collection_title(title, parent)
	collection = frappe.new_doc(CATEGORY)
	collection.category_name = get_unique_category_name(parent, title)
	collection.display_name = title
	collection.parent_ecommerce_category = parent
	collection.show_in_menu = 0
	collection.enabled = 1
	collection.display_order = len(get_collection_siblings(parent)) + 1
	mark_as_group(parent)
	collection.insert()
	return {"name": collection.name, "title": title}


@frappe.whitelist(methods=["POST"])
def rename_collection(collection: str, title: str):
	frappe.has_permission(CATEGORY, ptype="write", throw=True)

	collection = get_collection(collection)
	parent = frappe.db.get_value(CATEGORY, collection, "parent_ecommerce_category")
	title = get_collection_title(title, parent, collection)
	frappe.db.set_value(CATEGORY, collection, "display_name", title)
	bump_catalog()
	return {"name": collection, "title": title}


@frappe.whitelist(methods=["POST"])
def move_collection(collection: str, parent: str | None = None, index: int | str = 0):
	"""Nest a collection under `parent` (none: the top level) at position `index` among its siblings."""
	from commera.commera_ecommerce.doctype.commera_settings.navbar.navbar_manager import (
		apply_order,
		mark_as_group,
	)

	frappe.has_permission(CATEGORY, ptype="write", throw=True)

	collection = get_collection(collection)
	parent = get_collection(parent) if cstr(parent).strip() else None
	doc = frappe.get_doc(CATEGORY, collection)
	if (doc.parent_ecommerce_category or None) != parent:
		doc.parent_ecommerce_category = parent
		mark_as_group(parent)
		doc.save()

	siblings = [name for name in get_collection_siblings(parent) if name != collection]
	siblings.insert(max(0, min(cint(index), len(siblings))), collection)
	apply_order(siblings)
	bump_catalog()
	return get_collection_tree()


@frappe.whitelist(methods=["POST"])
def delete_collection(collection: str):
	frappe.has_permission(CATEGORY, ptype="delete", throw=True)

	collection = get_collection(collection)
	if frappe.db.exists(CATEGORY, {"parent_ecommerce_category": collection}):
		frappe.throw(_("This collection holds other collections. Move or delete them first."))
	templates = get_collection_templates(collection)
	frappe.delete_doc(CATEGORY, collection)
	if templates:
		save_legacy_collections(templates)


def get_collection_siblings(parent: str | None) -> list:
	return frappe.get_all(
		CATEGORY,
		filters={"parent_ecommerce_category": parent if parent else root_filter(), **COLLECTION_FILTERS},
		order_by="display_order asc, display_name asc, name asc",
		pluck="name",
	)


def get_collection_title(title: str, parent: str | None, collection: str | None = None) -> str:
	title = cstr(title).strip()
	if not title:
		frappe.throw(_("Enter a collection name"))
	taken = frappe.get_all(
		CATEGORY,
		filters={
			"display_name": title,
			"parent_ecommerce_category": parent if parent else root_filter(),
			"name": ["!=", collection or ""],
			**COLLECTION_FILTERS,
		},
		limit=1,
	)
	if taken:
		frappe.throw(_("A collection with this name already exists."), frappe.DuplicateEntryError)
	return title


@frappe.whitelist(methods=["POST"])
def add_products_to_collection(item_templates: list | str, collection: str):
	"""Add a selection of products to one more collection, at its end. Their other collections stay."""
	collection = get_collection(collection)
	configurators = get_writable_configurators(item_templates)
	present = set(get_collection_templates(collection))
	add_collection_products({collection: list(configurators.values())})
	save_legacy_collections(list(configurators))
	return {
		"updated": [name for name in configurators if name not in present],
		"collection": frappe.db.get_value(CATEGORY, collection, "display_name"),
	}


@frappe.whitelist(methods=["POST"])
def remove_products_from_collection(item_templates: list | str, collection: str):
	collection = get_collection(collection)
	configurators = get_writable_configurators(item_templates)
	present = set(get_collection_templates(collection))
	row = frappe.qb.DocType(COLLECTION_PRODUCT)
	(
		frappe.qb.from_(row)
		.delete()
		.where((row.parenttype == CATEGORY) & (row.parent == collection))
		.where(row.product.isin(list(configurators.values())))
	).run()
	save_legacy_collections(list(configurators))
	return {
		"updated": [name for name in configurators if name in present],
		"collection": frappe.db.get_value(CATEGORY, collection, "display_name"),
	}


@frappe.whitelist(methods=["POST"])
def save_collection_order(collection: str, item_templates: list | str):
	"""Set the display order. Products left out keep their order after the ones given."""
	frappe.has_permission(CATEGORY, ptype="write", throw=True)

	collection = get_collection(collection)
	given = frappe.parse_json(item_templates)
	if not isinstance(given, list):
		frappe.throw(_("Products could not be read."))
	current = get_collection_templates(collection)
	ordered = list(dict.fromkeys([*(name for name in given if name in current), *current]))
	configurators = get_product_configurators(ordered)

	row = frappe.qb.DocType(COLLECTION_PRODUCT)
	for chunk_start in range(0, len(ordered), IN_CLAUSE_CHUNK_SIZE):
		chunk = [configurators[name] for name in ordered[chunk_start : chunk_start + IN_CLAUSE_CHUNK_SIZE]]
		idx = Case()
		for position, configurator in enumerate(chunk, start=chunk_start + 1):
			idx = idx.when(row.product == configurator, position)
		(
			frappe.qb.update(row)
			.set(row.idx, idx)
			.where((row.parenttype == CATEGORY) & (row.parent == collection) & row.product.isin(chunk))
		).run()
	bump_catalog()
	return ordered


def get_writable_configurators(item_templates: list | str) -> dict[str, str]:
	frappe.has_permission("Item", ptype="write", throw=True)
	frappe.has_permission(CATEGORY, ptype="write", throw=True)
	return get_product_configurators(parse_item_templates(item_templates))


def save_product_collections(item_template: str, collections: list) -> None:
	"""Give a product exactly these collections. Its rows in menu entries are left alone."""
	configurator = get_product_configurators([item_template]).get(item_template)
	if not configurator:
		return
	current = get_collections_by_product([configurator]).get(configurator, [])
	if stale := [name for name in current if name not in collections]:
		remove_collection_products(configurator, stale)
	add_collection_products({name: [configurator] for name in collections if name not in current})
	save_legacy_collections([item_template])


@frappe.whitelist()
def get_attribute_values(attribute: str):
	"""The colours and sizes this store already uses, so the create form suggests instead of retypes."""
	frappe.has_permission("Item Attribute", doc=attribute, ptype="read", throw=True)

	from commera.product_detail import size_sort_key

	values = frappe.get_all(
		"Item Attribute Value",
		filters={"parent": attribute, "parenttype": "Item Attribute"},
		order_by="idx asc",
		pluck="attribute_value",
	)
	values = sorted(
		(value for value in values if not is_placeholder_value(attribute, value)),
		key=size_sort_key,
	)
	swatches = get_swatch_map(attribute)
	usage = get_value_usage_counts([attribute])

	rows = [
		decorate_value_with_swatch(value, swatches, usage.get((attribute, value), 0))
		for value in get_picker_values(attribute, values, usage)
	]
	if attribute == COLOUR_ATTRIBUTE:
		# A colour added without a swatch (an import, older demo data) still gets its dot from its name.
		for row in rows:
			if not row["color"] and not row["image"]:
				row["color"] = get_default_colour(row["value"])
	return rows


def get_picker_values(attribute: str, values: list, usage_by_value: dict) -> list:
	superseded = SUPERSEDED_VALUES.get(attribute)
	if not superseded:
		return values
	value_keys = {cstr(value).casefold() for value in values}
	return [
		value
		for value in values
		if value not in superseded
		or superseded[value].casefold() not in value_keys
		or usage_by_value.get((attribute, value))
	]


def decorate_value_with_swatch(
	value: str, swatches: dict, used_by: int = 0, used_in: list | None = None
) -> dict:
	swatch = swatches.get(value) or {}
	return {
		"value": value,
		"color": swatch.get("color"),
		"image": swatch.get("image"),
		"used_by": used_by,
		"used_in": used_in or [],
	}


@frappe.whitelist()
def get_attributes():
	"""The Attributes screen: every Item Attribute with its values, swatches and a live usage count.
	Three queries however many attributes exist; never per attribute."""
	frappe.has_permission("Item Attribute", ptype="read", throw=True)

	attribute_names = frappe.get_all(
		"Item Attribute",
		filters={"name": ["!=", DEFAULT_OPTION_ATTRIBUTE]},
		pluck="name",
		order_by="name asc",
	)
	if not attribute_names:
		return []

	value_rows = frappe.get_all(
		"Item Attribute Value",
		filters={"parent": ["in", attribute_names], "parenttype": "Item Attribute"},
		fields=["parent", "attribute_value", "abbr"],
		order_by="parent asc, idx asc",
	)
	values_by_attribute = {}
	for row in value_rows:
		if not is_placeholder_value(row.parent, row.attribute_value):
			values_by_attribute.setdefault(row.parent, []).append(row.attribute_value)

	usage_by_attribute = get_attribute_usage_counts(attribute_names)
	usage_by_value, products_by_value = get_value_usage(attribute_names)
	swatches_by_attribute = get_swatches_for_attributes(attribute_names)

	return [
		{
			"name": name,
			"values": [
				decorate_value_with_swatch(
					value,
					swatches_by_attribute.get(name, {}),
					usage_by_value.get((name, value), 0),
					products_by_value.get((name, value)),
				)
				for value in get_picker_values(name, values_by_attribute.get(name, []), usage_by_value)
			],
			"used_by": usage_by_attribute.get(name, 0),
			"is_colour": name == COLOUR_ATTRIBUTE,
			"is_option": is_option_attribute(name, attribute_names),
		}
		for name in attribute_names
	]


def is_placeholder_value(attribute: str, value: str) -> bool:
	"""The hidden value a product with no sizes (One Size) or no options (Standard) sells on. Never offered
	as a pick: chosen next to real sizes it makes a variant the product page then hides."""
	return (attribute, value) in (
		(SIZE_ATTRIBUTE, DEFAULT_SIZE_VALUE),
		(DEFAULT_OPTION_ATTRIBUTE, DEFAULT_OPTION_VALUE),
	)


def is_option_attribute(name: str, attribute_names: list) -> bool:
	"""Whether a product can vary by this attribute. Size is the fixed second axis, the placeholder only
	holds products with no options, and ERPNext's British "Colour" is a second spelling of Color."""
	if name in (SIZE_ATTRIBUTE, DEFAULT_OPTION_ATTRIBUTE):
		return False
	return not (name == DUPLICATE_COLOUR_ATTRIBUTE and COLOUR_ATTRIBUTE in attribute_names)


def get_swatches_for_attributes(attribute_names):
	"""Every swatch across the listed attributes in one query, grouped by attribute."""
	rows = frappe.get_all(
		"Swatch",
		filters={"attribute": ["in", attribute_names]},
		fields=["attribute", "attribute_value", "color", "image"],
	)
	grouped = {}
	for row in rows:
		grouped.setdefault(row.attribute, {})[row.attribute_value] = {
			"color": row.color,
			"image": row.image,
		}
	return grouped


def get_attribute_usage_counts(attribute_names):
	"""Distinct product templates using each attribute, in one grouped query — not one per attribute."""
	item_variant_attribute = frappe.qb.DocType("Item Variant Attribute")
	item = frappe.qb.DocType("Item")

	rows = (
		frappe.qb.from_(item_variant_attribute)
		.join(item)
		.on(item.name == item_variant_attribute.parent)
		.select(item_variant_attribute.attribute, Count(item.variant_of).distinct().as_("used_by"))
		.where(item_variant_attribute.attribute.isin(attribute_names))
		.where(item.variant_of.isnotnull())
		.groupby(item_variant_attribute.attribute)
	).run(as_dict=True)

	return {row.attribute: row.used_by for row in rows}


def get_value_usage_counts(attribute_names):
	"""Distinct product templates using each (attribute, value) pair, in one grouped query.
	The Attributes screen needs this per value, not per attribute, to know which names are safe to rename."""
	item_variant_attribute = frappe.qb.DocType("Item Variant Attribute")
	item = frappe.qb.DocType("Item")

	rows = (
		frappe.qb.from_(item_variant_attribute)
		.join(item)
		.on(item.name == item_variant_attribute.parent)
		.select(
			item_variant_attribute.attribute,
			item_variant_attribute.attribute_value,
			Count(item.variant_of).distinct().as_("used_by"),
		)
		.where(item_variant_attribute.attribute.isin(attribute_names))
		.where(item.variant_of.isnotnull())
		.groupby(item_variant_attribute.attribute, item_variant_attribute.attribute_value)
	).run(as_dict=True)

	return {(row.attribute, row.attribute_value): row.used_by for row in rows}


def get_value_usage(attribute_names, limit: int = 2):
	item_variant_attribute = frappe.qb.DocType("Item Variant Attribute")
	item = frappe.qb.DocType("Item")
	template = frappe.qb.DocType("Item").as_("template")

	rows = (
		frappe.qb.from_(item_variant_attribute)
		.join(item)
		.on(item.name == item_variant_attribute.parent)
		.join(template)
		.on(template.name == item.variant_of)
		.select(
			item_variant_attribute.attribute,
			item_variant_attribute.attribute_value,
			template.name,
			template.item_name,
		)
		.distinct()
		.where(item_variant_attribute.attribute.isin(attribute_names))
		.orderby(template.item_name)
	).run(as_dict=True)

	usage_by_value, products_by_value = {}, {}
	for row in rows:
		key = (row.attribute, row.attribute_value)
		usage_by_value[key] = usage_by_value.get(key, 0) + 1
		products = products_by_value.setdefault(key, [])
		if len(products) < limit:
			products.append(row.item_name or row.name)
	return usage_by_value, products_by_value


def check_abbreviations_are_distinct(attribute_doc, abbreviation: str, skip_row_name: str | None = None):
	"""Refuse a colliding abbreviation up front: two values sharing one generate the same item code, and the
	variant insert dies with DuplicateEntryError. Case-insensitive, as Item Attribute.validate_duplication is."""
	taken = {
		cstr(row.abbr).casefold() for row in attribute_doc.item_attribute_values if row.name != skip_row_name
	}
	if cstr(abbreviation).casefold() in taken:
		frappe.throw(
			_("Abbreviation {0} is already used by another value on {1}.").format(
				abbreviation, attribute_doc.name
			)
		)


@frappe.whitelist(methods=["POST"])
def create_attribute(name: str, values: list | str | None = None):
	"""A new attribute, with as many starting values as the owner typed, comma separated.
	Abbreviations are always auto-generated here (make_unique_abbreviation), so a collision cannot occur."""
	frappe.has_permission("Item Attribute", ptype="create", throw=True)

	name = cstr(name).strip()
	if not name:
		frappe.throw(_("Enter an attribute name"))

	attribute = frappe.new_doc("Item Attribute")
	attribute.attribute_name = name

	taken = set()
	seen = set()
	for raw_value in cstr(values or "").split(","):
		value = raw_value.strip()
		if not value or value.casefold() in seen:
			continue
		seen.add(value.casefold())
		abbreviation = make_unique_abbreviation(value, taken)
		taken.add(abbreviation.casefold())
		attribute.append("item_attribute_values", {"attribute_value": value, "abbr": abbreviation})

	attribute.insert()

	for row in attribute.item_attribute_values:
		ensure_default_swatch(attribute.name, row.attribute_value)

	return {"name": attribute.name}


@frappe.whitelist(methods=["POST"])
def add_attribute_value(attribute: str, value: str, abbreviation: str | None = None):
	"""Add one value to an existing attribute. An explicit abbreviation is refused on collision (see
	check_abbreviations_are_distinct); omit it and one is auto-generated, which cannot collide."""
	frappe.has_permission("Item Attribute", doc=attribute, ptype="write", throw=True)

	value = cstr(value).strip()
	if not value:
		frappe.throw(_("Enter a value"))

	attribute_doc = frappe.get_doc("Item Attribute", attribute)
	if any(row.attribute_value.casefold() == value.casefold() for row in attribute_doc.item_attribute_values):
		frappe.throw(_("{0} already has a value called {1}.").format(attribute, value))

	if abbreviation:
		abbreviation = cstr(abbreviation).strip().upper()
		check_abbreviations_are_distinct(attribute_doc, abbreviation)
	else:
		taken = {cstr(row.abbr).casefold() for row in attribute_doc.item_attribute_values}
		abbreviation = make_unique_abbreviation(value, taken)

	attribute_doc.append("item_attribute_values", {"attribute_value": value, "abbr": abbreviation})
	attribute_doc.save()

	ensure_default_swatch(attribute, value)

	swatches = get_swatch_map(attribute)
	return {
		"name": attribute_doc.name,
		"values": [
			decorate_value_with_swatch(row.attribute_value, swatches)
			for row in attribute_doc.item_attribute_values
		],
	}


@frappe.whitelist(methods=["POST"])
def set_swatch(attribute: str, value: str, color: str | None = None, image: str | None = None):
	"""Give one attribute value a swatch — a colour, an image, or both."""
	frappe.has_permission("Item Attribute", doc=attribute, ptype="write", throw=True)

	value = cstr(value).strip()
	if not value:
		frappe.throw(_("Enter a value"))

	color = cstr(color).strip() or None
	image = cstr(image).strip() or None

	existing = frappe.db.exists("Swatch", {"attribute": attribute, "attribute_value": value})
	swatch = frappe.get_doc("Swatch", existing) if existing else frappe.new_doc("Swatch")
	swatch.attribute = attribute
	swatch.attribute_value = value
	swatch.color = color
	swatch.image = image
	swatch.save()

	return {"value": value, "color": swatch.color, "image": swatch.image}


@frappe.whitelist(methods=["POST"])
def rename_attribute_value(attribute: str, value: str, new_value: str):
	"""Rename one value. Refused once a product uses it: the value text is copied onto every variant,
	and its item code and storefront route are built from the old word and do not move."""
	frappe.has_permission("Item Attribute", doc=attribute, ptype="write", throw=True)

	new_value = cstr(new_value).strip()
	if not new_value:
		frappe.throw(_("Enter a value"))
	if new_value == value:
		return {"value": value}

	used_by = get_value_usage_counts([attribute]).get((attribute, value), 0)
	if used_by:
		frappe.throw(
			_("{0} is used by {1} products. Renaming it would leave their SKUs and links saying {0}.").format(
				frappe.bold(value), used_by
			)
		)

	attribute_doc = frappe.get_doc("Item Attribute", attribute)
	row = next(
		(row for row in attribute_doc.item_attribute_values if row.attribute_value == value),
		None,
	)
	if not row:
		frappe.throw(_("{0} has no value called {1}.").format(attribute, value))
	if any(
		other.attribute_value.casefold() == new_value.casefold()
		for other in attribute_doc.item_attribute_values
		if other.name != row.name
	):
		frappe.throw(_("{0} already has a value called {1}.").format(attribute, new_value))

	row.attribute_value = new_value
	attribute_doc.save()

	existing = frappe.db.exists("Swatch", {"attribute": attribute, "attribute_value": value})
	if existing:
		swatch = frappe.get_doc("Swatch", existing)
		swatch.attribute_value = new_value
		swatch.save()
		frappe.rename_doc("Swatch", existing, f"{attribute}-{new_value}", force=True)

	return {"value": new_value}


@frappe.whitelist(methods=["POST"])
def clear_swatch(attribute: str, value: str):
	"""Drop the swatch for one value. The value itself stays."""
	frappe.has_permission("Item Attribute", doc=attribute, ptype="write", throw=True)

	existing = frappe.db.exists("Swatch", {"attribute": attribute, "attribute_value": cstr(value).strip()})
	if existing:
		frappe.delete_doc("Swatch", existing)

	return {"value": value, "color": None, "image": None}


@frappe.whitelist()
def get_product_types(category: str):
	frappe.has_permission("Item Attribute", ptype="read", throw=True)

	return get_store_category_groups(cstr(category).strip())


@frappe.whitelist()
def get_option_suggestions(product_type: str):
	frappe.has_permission("Item Attribute", ptype="read", throw=True)

	category = find_category(cstr(product_type))
	return get_category_options(category) if category else []


@frappe.whitelist()
def search_product_categories(query: str, limit: int = 20, excluded_verticals: str | list | None = None):
	frappe.has_permission("Item Attribute", ptype="read", throw=True)

	return search_categories(
		cstr(query),
		min(max(cint(limit), 1), MAX_CATEGORY_RESULTS),
		frozenset(cstr(vertical) for vertical in frappe.parse_json(excluded_verticals or "[]")),
	)


# A product that sells as a single item still needs both variant axes present: Color Size Item.size is
# reqd, checkout drops a line whose Item has no "Size" attribute row, and empty sizes unpublish a variant.
SIZE_ATTRIBUTE = "Size"
DEFAULT_OPTION_ATTRIBUTE = "Title"
DEFAULT_OPTION_VALUE = "Standard"
DEFAULT_SIZE_VALUE = "One Size"
MAX_PRODUCT_VARIANTS = 100
MAX_CATEGORY_RESULTS = 100


# Item code and name are 140-character columns: past that, ERPNext refuses in its own words ("Item Code
# ... will get truncated"), naming a field the seller never saw.
TITLE_MAX_LENGTH = 140


def check_title_length(title: str, limit: int = TITLE_MAX_LENGTH):
	if len(title) > limit:
		frappe.throw(_("Use {0} characters or fewer for the title.").format(limit))


def check_option_names_fit(item_template: str, option_attribute: str | None, options) -> None:
	"""Edit options names a new "<template> <option>" and "<template> - <value>" too, so a value the product's
	name leaves no room for is refused in plain words, not as a database error."""
	room = TITLE_MAX_LENGTH - len(item_template)
	if option_attribute and len(f" {option_attribute}") > room:
		frappe.throw(_("This product's name is too long to switch to {0}.").format(option_attribute))
	for option in options:
		if len(f" - {option}") > room:
			frappe.throw(
				_("“{0}” is too long for this product. Use {1} characters or fewer.").format(option, room - 3)
			)


def get_new_product_title_limit(option_attribute: str, options: list) -> int:
	"""A new product also names "<title> <option>" (its configurator) and "<title> - <value>" (each value's
	page), so the longest of those must fit in 140 as well. Mirrors newProductTitleLimit() in product.js."""
	suffixes = [f" {option_attribute}", *(f" - {option}" for option in options)]
	return TITLE_MAX_LENGTH - max(len(suffix) for suffix in suffixes)


@frappe.whitelist(methods=["POST"])
def create_product(
	title: str,
	category: str | None = None,
	collections: list | str | None = None,
	options: list | str | None = None,
	price: float | str | None = None,
	sale_price: float | str | None = None,
	combinations: list | str | None = None,
	new_category: str | None = None,
):
	product = save_product(
		title, category, collections, options, price, sale_price, combinations, new_category
	)
	telemetry.capture("product_created", {"source": "options" if frappe.parse_json(options) else "manual"})
	return product


def save_product(
	title: str,
	category: str | None = None,
	collections: list | str | None = None,
	options: list | str | None = None,
	price: float | str | None = None,
	sale_price: float | str | None = None,
	combinations: list | str | None = None,
	new_category: str | None = None,
):
	frappe.has_permission("Item", ptype="create", throw=True)

	title = cstr(title).strip()
	if not title:
		frappe.throw(_("Enter a product title"))

	# An Item is named after its title (autoname "field:item_code"), so a reserved "New Item" prefix and a
	# repeat title both surface from inside insert() as messages a shop owner cannot act on.
	if title.startswith("New Item"):
		frappe.throw(
			_(
				'A product title cannot start with "New Item" - Frappe reserves that wording for documents it has not saved yet. Try another title.'
			)
		)

	if frappe.db.exists("Item", title):
		frappe.throw(
			_("A product called {0} already exists. Give this one a different title.").format(title),
			frappe.DuplicateEntryError,
		)

	if new_category and not frappe.db.exists("Item Group", cstr(new_category).strip()):
		category = save_category(new_category)["name"]
	if not cstr(category).strip():
		frappe.throw(_("Choose a category."))
	category = get_category(category)
	collections = parse_collections(collections)
	combinations = frappe.parse_json(combinations) if combinations is not None else None
	if combinations is not None and not isinstance(combinations, list):
		frappe.throw(_("Combinations could not be read"))
	# A store that has never sold a garment has no "Size" attribute, and the hidden size still
	# needs one to live on — otherwise a book is uncreatable on a fresh site.
	ensure_attribute_exists(SIZE_ATTRIBUTE, DEFAULT_SIZE_VALUE, "OS")
	options = parse_options(options, None if combinations is None else len(combinations))
	axes = get_option_axes(
		options, title_pages=[attribute for attribute, _values in options] in ([], [SIZE_ATTRIBUTE])
	)
	check_title_length(title, get_new_product_title_limit(*axes[0]))
	wanted = get_wanted_combinations(options, axes, combinations)

	item_template = frappe.new_doc("Item")
	item_template.item_code = title
	item_template.item_name = title
	set_collections(item_template, [category])
	item_template.stock_uom = get_default_stock_uom()
	item_template.is_stock_item = 1
	item_template.has_variants = 1
	item_template.variant_based_on = "Item Attribute"
	for attribute, _values in axes:
		item_template.append("attributes", {"attribute": attribute})
	item_template.insert()

	configurator = frappe.new_doc("Style Attribute Configurator")
	configurator.item_template = item_template.name
	configurator.item_attribute = axes[0][0]
	configurator.flags.skip_variant_generation = True
	configurator.insert()
	set_product_variants(
		item_template.name, configurator, [attribute for attribute, _values in axes], wanted, []
	)

	if flt(price) > 0 or flt(sale_price) > 0:
		set_variant_prices(item_template.name, default_rate=price, sale_rate=sale_price)

	if collections:
		add_collection_products({name: [configurator.name] for name in collections})
		save_legacy_collections([item_template.name])

	return {"name": item_template.name}


def parse_options(options: list | str | None, variant_count: int | None = None) -> list:
	rows = frappe.parse_json(options) if options else []
	if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
		frappe.throw(_("Options could not be read"))
	if len(rows) > MAX_PRODUCT_OPTIONS:
		frappe.throw(_("A product can have at most {0} options").format(MAX_PRODUCT_OPTIONS))

	parsed = []
	picked = set()
	for row in rows:
		attribute = cstr(row.get("attribute")).strip()
		if row.get("is_new") and attribute and not frappe.db.exists("Item Attribute", attribute):
			attribute = create_attribute(attribute)["name"]
		if attribute == DEFAULT_OPTION_ATTRIBUTE or not frappe.db.exists("Item Attribute", attribute):
			frappe.throw(_("{0} cannot be an option of a product").format(attribute))
		if attribute.casefold() in picked:
			frappe.throw(_("{0} is picked twice. Pick each option once.").format(attribute))
		picked.add(attribute.casefold())

		values = []
		taken = set()
		for raw_value in row.get("values") if isinstance(row.get("values"), list) else []:
			value = cstr(raw_value).strip()
			if value and value.casefold() not in taken:
				values.append(value)
				taken.add(value.casefold())
		if not values:
			frappe.throw(_("Pick at least one value for {0}").format(attribute))
		parsed.append((attribute, values))

	if variant_count is None:
		variant_count = math.prod(len(values) for _attribute, values in parsed)
	if parsed and variant_count > MAX_PRODUCT_VARIANTS:
		frappe.throw(
			_("These options make {0} variants. A product can have at most {1}.").format(
				variant_count, MAX_PRODUCT_VARIANTS
			)
		)

	return [(attribute, add_missing_attribute_values(attribute, values)) for attribute, values in parsed]


def get_option_axes(options: list, title_pages: bool) -> list:
	axes = list(options)
	if title_pages:
		axes.insert(0, get_hidden_axis(DEFAULT_OPTION_ATTRIBUTE, DEFAULT_OPTION_VALUE, "STD"))
	if len(axes) == 1 and axes[0][0] != SIZE_ATTRIBUTE:
		axes.append(get_hidden_axis(SIZE_ATTRIBUTE, DEFAULT_SIZE_VALUE, "OS"))
	return axes


def get_hidden_axis(attribute: str, value: str, abbreviation: str) -> tuple:
	ensure_attribute_exists(attribute, value, abbreviation)
	return (attribute, add_missing_attribute_values(attribute, [value]))


def get_wanted_combinations(options: list, axes: list, combinations: list | None) -> dict:
	if combinations is None:
		return {
			get_combination_key(values): values
			for values in itertools.product(*(values for _attribute, values in axes))
		}

	values_by_attribute = {
		attribute: {value.casefold(): value for value in values} for attribute, values in options
	}
	wanted = {}
	for combination in combinations:
		if not isinstance(combination, list) or len(combination) != len(options):
			frappe.throw(_("Combinations could not be read"))
		picked = dict(
			zip(values_by_attribute, (cstr(value).strip().casefold() for value in combination), strict=True)
		)
		values = tuple(
			values_by_attribute[attribute].get(picked[attribute]) if attribute in picked else hidden[0]
			for attribute, hidden in axes
		)
		if None in values:
			frappe.throw(_("Combinations could not be read"))
		wanted.setdefault(get_combination_key(values), values)
	return wanted


def get_size_label(values: list) -> str:
	return " / ".join(value for value in values if value) or DEFAULT_SIZE_VALUE


def resolve_option_sizes(option_attribute: str, size_attribute: str, option_sizes: list):
	"""Swap what the owner typed for the spelling the Item Attribute already holds."""
	typed_options = [option for option, _sizes in option_sizes]
	typed_sizes = []
	taken = set()
	for _option, sizes in option_sizes:
		for size in sizes:
			if size.casefold() not in taken:
				typed_sizes.append(size)
				taken.add(size.casefold())

	canonical_options = add_missing_attribute_values(option_attribute, typed_options)
	canonical_sizes = add_missing_attribute_values(size_attribute, typed_sizes)
	size_by_typed = dict(zip(typed_sizes, canonical_sizes, strict=True))

	return [
		(canonical_options[index], [size_by_typed[size] for size in sizes])
		for index, (_option, sizes) in enumerate(option_sizes)
	]


def add_missing_attribute_values(attribute: str, values: list):
	"""Let the owner type a new colour without visiting the Item Attribute form. ERPNext compares attribute
	values case-insensitively, so "red" beside "Red" appends a duplicate."""
	attribute_doc = frappe.get_doc("Item Attribute", attribute)
	canonical_by_key = {
		cstr(row.attribute_value).casefold(): cstr(row.attribute_value)
		for row in attribute_doc.item_attribute_values
	}

	resolved = []
	taken = {cstr(row.abbr).casefold() for row in attribute_doc.item_attribute_values}
	added = False
	for value in values:
		canonical = canonical_by_key.get(cstr(value).casefold())
		if canonical:
			resolved.append(canonical)
			continue

		abbreviation = make_unique_abbreviation(value, taken)
		taken.add(abbreviation.casefold())
		canonical_by_key[cstr(value).casefold()] = value
		attribute_doc.append("item_attribute_values", {"attribute_value": value, "abbr": abbreviation})
		resolved.append(value)
		added = True

	if added:
		attribute_doc.save()
		for value in resolved:
			ensure_default_swatch(attribute_doc.name, value)

	return resolved


@frappe.whitelist(methods=["POST"])
def save_product_options(
	item_template: str | int,
	add: list | str | None = None,
	remove: list | str | None = None,
	option_attribute: str | None = None,
	options: list | str | None = None,
):
	frappe.has_permission("Item", doc=item_template, ptype="write", throw=True)
	frappe.has_permission("Item", ptype="create", throw=True)
	configurator = get_option_configurator(item_template)

	if options is not None:
		attributes, wanted, replaced_codes = get_wanted_options(item_template, configurator, options)
	else:
		attributes, wanted, replaced_codes = get_wanted_pairs(
			item_template, configurator, add, remove, option_attribute
		)
	result = set_product_variants(item_template, configurator, attributes, wanted, replaced_codes)
	add_changed_products([item_template], "options")
	return result


def get_option_configurator(item_template: str | int) -> dict:
	if not frappe.db.get_value("Item", item_template, "has_variants"):
		frappe.throw(
			_("Product {0} is a single item without variants, so it has no options to edit").format(
				item_template
			)
		)

	configurator = frappe.db.get_value(
		"Style Attribute Configurator",
		{"item_template": item_template},
		["name", "item_attribute"],
		as_dict=True,
	)
	if not configurator:
		frappe.throw(_("Product {0} has no options to edit").format(item_template))
	return configurator


def get_wanted_options(item_template: str | int, configurator: dict, options: list | str) -> tuple:
	options = parse_options(options)
	if not options:
		frappe.throw(_("Keep at least one option. A product cannot sell with none."))

	page_attribute = configurator.item_attribute
	first_attribute, first_values = options[0]
	current_options = get_current_options(page_attribute, get_listed_item_codes(configurator.name))
	keeps_title_pages = (
		page_attribute == DEFAULT_OPTION_ATTRIBUTE
		and bool(current_options)
		and current_options[0][0] == first_attribute
	)
	switching = page_attribute == DEFAULT_OPTION_ATTRIBUTE and not keeps_title_pages
	if not switching and not keeps_title_pages and first_attribute != page_attribute:
		frappe.throw(
			_("{0} makes the pages of this product, so it stays the first option").format(page_attribute)
		)

	check_option_names_fit(
		item_template, first_attribute if switching else None, [] if keeps_title_pages else first_values
	)
	replaced_codes = (
		switch_option_attribute(item_template, configurator, first_attribute) if switching else []
	)

	axes = get_option_axes(options, title_pages=keeps_title_pages)
	wanted = get_wanted_combinations(options, axes, None)
	return [attribute for attribute, _values in axes], wanted, replaced_codes


def get_wanted_pairs(
	item_template: str | int, configurator: dict, add, remove, option_attribute: str | None
) -> tuple:
	option_attribute = cstr(option_attribute).strip()
	switching = option_attribute and option_attribute != configurator.item_attribute
	add_rows = parse_option_size_pairs(add)
	check_option_names_fit(
		item_template, option_attribute if switching else None, {option for option, _size in add_rows}
	)
	if switching and option_attribute == SIZE_ATTRIBUTE:
		frappe.throw(_("{0} cannot be an option of a product").format(option_attribute))
	replaced_codes = (
		switch_option_attribute(item_template, configurator, option_attribute) if switching else []
	)

	if not has_editable_options(get_template_attributes(item_template), configurator.item_attribute):
		frappe.throw(
			_(
				"The options of product {0} come from its item attributes in ERPNext, so change them there"
			).format(item_template)
		)

	remove_keys = {get_combination_key(pair) for pair in parse_option_size_pairs(remove)}
	if not add_rows and not remove_keys:
		frappe.throw(_("Nothing to change"))

	attributes = [configurator.item_attribute, SIZE_ATTRIBUTE]
	sizes_by_option = {}
	for option, size in add_rows:
		sizes_by_option.setdefault(option, []).append(size)
	option_sizes = (
		resolve_option_sizes(attributes[0], SIZE_ATTRIBUTE, list(sizes_by_option.items()))
		if sizes_by_option
		else []
	)

	listed = {} if replaced_codes else get_listed_combinations(item_template, configurator.name, attributes)
	wanted = {key: values for key, values in listed.items() if key not in remove_keys}
	for option, sizes in option_sizes:
		for size in sizes:
			wanted.setdefault(get_combination_key((option, size)), (option, size))
	return attributes, wanted, replaced_codes


def set_product_variants(
	item_template: str | int, configurator: dict, attributes: list, wanted: dict, replaced_codes: list
) -> dict:
	if not wanted:
		frappe.throw(_("Keep at least one variant on sale. A product cannot sell with none."))

	add_template_attributes(item_template, attributes)
	items_by_key = get_variant_items_by_combination(item_template, attributes)
	listed_codes_by_page = get_listed_item_codes_by_page(configurator.name)
	wanted_codes = {items_by_key[key].name for key in wanted if key in items_by_key}
	enabled_codes = set(
		frappe.get_all("Item", filters={"variant_of": item_template, "disabled": 0}, pluck="name")
	)

	disabled_codes = [
		item_code
		for item_codes in listed_codes_by_page.values()
		for item_code in item_codes
		if item_code not in wanted_codes and item_code in enabled_codes
	]
	restored_codes = [item_code for item_code in wanted_codes if item_code not in enabled_codes]
	if disabled_codes:
		frappe.db.set_value("Item", {"name": ["in", disabled_codes]}, "disabled", 1)
	if restored_codes:
		frappe.db.set_value("Item", {"name": ["in", restored_codes]}, "disabled", 0)
	if disabled_codes or restored_codes:
		from commera.storefront_cache import bump_catalog

		bump_catalog()

	item_code_by_key = {key: items_by_key[key].name for key in wanted if key in items_by_key}
	created_codes = add_variant_items(item_template, attributes, wanted, item_code_by_key)

	pages_with_new_variants = sync_variant_options(
		configurator.name, item_template, attributes, wanted, item_code_by_key, set(created_codes)
	)
	price_new_variants(item_template, pages_with_new_variants, listed_codes_by_page)
	if created_codes:
		sibling_codes = [code for codes in listed_codes_by_page.values() for code in codes]
		save_package_specs(created_codes, get_shared_specs(list(get_shipping_specs(sibling_codes).values())))

	return {
		"created": len(created_codes),
		"disabled": len(disabled_codes) + len(replaced_codes),
		"restored": len(restored_codes),
	}


def add_variant_items(
	item_template: str | int, attributes: list, wanted: dict, item_code_by_key: dict
) -> list:
	title = frappe.db.get_value("Item", item_template, "item_name")
	created_codes = []
	for key, values in wanted.items():
		if key in item_code_by_key:
			continue
		variant_item = create_variant(item_template, dict(zip(attributes, values, strict=True)))
		variant_item.item_name = get_variant_title(title, values)
		fit_variant_names(variant_item, item_template, title)
		variant_item.insert()
		item_code_by_key[key] = variant_item.name
		created_codes.append(variant_item.name)
	return created_codes


def get_combination_key(values) -> tuple:
	return tuple(cstr(value).casefold() for value in values)


def get_variant_values(item_codes: list) -> dict:
	values_by_item = {}
	for chunk in create_batch(list(item_codes), IN_CLAUSE_CHUNK_SIZE):
		for row in frappe.get_all(
			"Item Variant Attribute",
			filters={"parenttype": "Item", "parent": ["in", chunk]},
			fields=["parent", "attribute", "attribute_value"],
			order_by="idx asc",
		):
			values_by_item.setdefault(row.parent, {})[row.attribute] = cstr(row.attribute_value)
	return values_by_item


def get_current_options(page_attribute: str, item_codes: list, values_by_item: dict | None = None) -> list:
	if values_by_item is None:
		values_by_item = get_variant_values(item_codes)

	values_by_attribute = {}
	for item_code in item_codes:
		for attribute, value in values_by_item.get(item_code, {}).items():
			if attribute == DEFAULT_OPTION_ATTRIBUTE:
				continue
			values = values_by_attribute.setdefault(attribute, [])
			if value not in values:
				values.append(value)

	if page_attribute != SIZE_ATTRIBUTE and values_by_attribute.get(SIZE_ATTRIBUTE) == [DEFAULT_SIZE_VALUE]:
		del values_by_attribute[SIZE_ATTRIBUTE]
	return sorted(values_by_attribute.items(), key=lambda option: option[0] != page_attribute)


def add_template_attributes(item_template: str | int, attributes: list) -> None:
	template = frappe.get_doc("Item", item_template)
	missing = [
		attribute
		for attribute in attributes
		if attribute not in {row.attribute for row in template.attributes}
	]
	if not missing:
		return
	for attribute in missing:
		template.append("attributes", {"attribute": attribute})
	template.flags.dont_update_variants = True
	template.save()


def get_template_attributes(item_template: str | int) -> list:
	return frappe.get_all(
		"Item Variant Attribute",
		filters={"parent": item_template, "parenttype": "Item"},
		pluck="attribute",
		order_by="idx asc",
	)


def has_editable_options(template_attributes: list, option_attribute: str) -> bool:
	attributes = set(template_attributes)
	editable = {option_attribute, SIZE_ATTRIBUTE}
	return option_attribute != SIZE_ATTRIBUTE and editable <= attributes <= editable | {
		DEFAULT_OPTION_ATTRIBUTE
	}


def switch_option_attribute(item_template: str | int, configurator: dict, option_attribute: str) -> list:
	if configurator.item_attribute != DEFAULT_OPTION_ATTRIBUTE:
		frappe.throw(
			_("Product {0} already varies by {1}, so its options are edited, not replaced").format(
				item_template, configurator.item_attribute
			)
		)
	if option_attribute == DEFAULT_OPTION_ATTRIBUTE or not frappe.db.exists(
		"Item Attribute", option_attribute
	):
		frappe.throw(_("{0} cannot be an option of a product").format(option_attribute))

	add_template_attributes(item_template, [option_attribute])
	frappe.db.set_value("Style Attribute Configurator", configurator.name, "item_attribute", option_attribute)
	configurator.item_attribute = option_attribute

	switched_codes = frappe.get_all(
		"Item", filters={"variant_of": item_template, "disabled": 0}, pluck="name"
	)
	if switched_codes:
		frappe.db.set_value("Item", {"name": ["in", switched_codes]}, "disabled", 1)
	from commera.storefront_cache import bump_catalog

	bump_catalog()
	return switched_codes


def fit_variant_names(size_item, item_template: str, title: str):
	if len(size_item.item_code) > TITLE_MAX_LENGTH:
		suffix = size_item.item_code[len(item_template) :]
		stem = item_template[: TITLE_MAX_LENGTH - len(suffix)]
		size_item.item_code = stem + suffix
		if frappe.db.exists("Item", size_item.item_code):
			unique = f"-{frappe.generate_hash(length=4).upper()}"
			size_item.item_code = stem[: -len(unique)] + unique + suffix


def get_variant_title(title: str, values: list) -> str:
	shown_values = [
		cstr(value) for value in values if cstr(value) not in ("", DEFAULT_OPTION_VALUE, DEFAULT_SIZE_VALUE)
	]
	name = " - ".join(part for part in (title, *shown_values[:1], " / ".join(shown_values[1:])) if part)
	if len(name) <= TITLE_MAX_LENGTH:
		return name
	suffix = name[len(title) :]
	return (title[: max(TITLE_MAX_LENGTH - len(suffix) - 1, 0)] + "…" + suffix)[:TITLE_MAX_LENGTH]


def parse_option_size_pairs(pairs: list | str | None) -> list:
	rows = frappe.parse_json(pairs) if pairs else []
	if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
		frappe.throw(_("Colours and sizes could not be read"))

	parsed = []
	for row in rows:
		option, size = cstr(row.get("option")).strip(), cstr(row.get("size")).strip()
		if not option or not size:
			frappe.throw(_("Each variant needs both an option and a size"))
		parsed.append((option, size))
	return parsed


def get_variant_items_by_combination(item_template: str | int, attributes: list) -> dict:
	items = frappe.get_all("Item", filters={"variant_of": item_template}, fields=["name", "disabled"])
	values_by_item = get_variant_values([item.name for item in items])
	placeholder = (
		{DEFAULT_OPTION_ATTRIBUTE: DEFAULT_OPTION_VALUE} if DEFAULT_OPTION_ATTRIBUTE in attributes else {}
	)

	items_by_key = {}
	for item in sorted(items, key=lambda item: not item.disabled):
		values = {**placeholder, **values_by_item.get(item.name, {})}
		if set(values) == set(attributes):
			item.combination = tuple(values[attribute] for attribute in attributes)
			items_by_key[get_combination_key(item.combination)] = item
	return items_by_key


def get_listed_item_codes_by_page(configurator: str) -> dict:
	pages = frappe.get_all("Style Attribute Variant", filters={"configurator": configurator}, pluck="name")
	codes_by_page = {page: [] for page in pages}
	for row in frappe.get_all(
		"Color Size Item",
		filters={"parenttype": "Style Attribute Variant", "parent": ["in", pages]},
		fields=["parent", "item_code"],
		order_by="idx asc",
	):
		if row.item_code:
			codes_by_page[row.parent].append(row.item_code)
	return codes_by_page


def get_listed_item_codes(configurator: str) -> list:
	return [code for codes in get_listed_item_codes_by_page(configurator).values() for code in codes]


def get_listed_combinations(item_template: str | int, configurator: str, attributes: list) -> dict:
	listed_codes = set(get_listed_item_codes(configurator))
	return {
		key: item.combination
		for key, item in get_variant_items_by_combination(item_template, attributes).items()
		if item.name in listed_codes
	}


def sync_variant_options(
	configurator: str,
	item_template: str | int,
	attributes: list,
	wanted: dict,
	item_code_by_key: dict,
	created_codes: set,
) -> list:
	rows_by_page = get_page_rows(attributes, wanted, item_code_by_key)
	option_rows_by_page = get_page_option_rows(attributes, wanted, item_code_by_key)
	variants = frappe.get_all(
		"Style Attribute Variant",
		filters={"configurator": configurator},
		fields=["name", "attribute_value"],
	)
	current_rows = frappe.get_all(
		"Color Size Item",
		filters={"parenttype": "Style Attribute Variant", "parent": ["in", [row.name for row in variants]]},
		fields=["parent", "size", "item_code"],
		order_by="idx asc",
	)
	current_by_variant = {}
	for row in current_rows:
		current_by_variant.setdefault(row.parent, []).append((row.size, row.item_code))
	current_option_rows = frappe.get_all(
		VARIANT_OPTION_VALUE,
		filters={"parenttype": "Style Attribute Variant", "parent": ["in", [row.name for row in variants]]},
		fields=["parent", *OPTION_ROW_FIELDS],
		order_by="idx asc",
	)
	current_options_by_variant = {}
	for row in current_option_rows:
		current_options_by_variant.setdefault(row.parent, []).append(
			tuple(row[field] for field in OPTION_ROW_FIELDS)
		)

	pages_with_new_variants = []
	for variant in variants:
		page_key = cstr(variant.attribute_value).casefold()
		_value, listed = rows_by_page.pop(page_key, (None, []))
		option_rows = option_rows_by_page.get(page_key, [])
		if any(item_code in created_codes for _label, item_code in listed):
			pages_with_new_variants.append(variant.name)
		if listed == current_by_variant.get(
			variant.name, []
		) and option_rows == current_options_by_variant.get(variant.name, []):
			continue

		variant_doc = frappe.get_doc("Style Attribute Variant", variant.name)
		variant_doc.sizes = []
		for label, item_code in listed:
			variant_doc.append("sizes", {"size": label, "item_code": item_code})
		variant_doc.set(
			OPTION_VALUES_FIELD, [dict(zip(OPTION_ROW_FIELDS, row, strict=True)) for row in option_rows]
		)
		variant_doc.save()

	display_name = frappe.db.get_value("Item", item_template, "item_name") or item_template
	for value, listed in rows_by_page.values():
		page = frappe.get_doc(
			{
				"doctype": "Style Attribute Variant",
				"display_name": display_name,
				"configurator": configurator,
				"attribute_value": value,
				"attribute_name": value,
				"is_published": 0,
				"sizes": [{"size": label, "item_code": item_code} for label, item_code in listed],
				OPTION_VALUES_FIELD: [
					dict(zip(OPTION_ROW_FIELDS, row, strict=True))
					for row in option_rows_by_page.get(cstr(value).casefold(), [])
				],
			}
		).insert()
		pages_with_new_variants.append(page.name)

	return pages_with_new_variants


def get_page_option_rows(attributes: list, wanted: dict, item_code_by_key: dict) -> dict:
	rows_by_page = {}
	for key, values in wanted.items():
		rows_by_page.setdefault(cstr(values[0]).casefold(), []).extend(
			(item_code_by_key[key], attribute, value, position)
			for position, (attribute, value) in enumerate(
				zip(attributes[1:], values[1:], strict=True), start=2
			)
		)
	return rows_by_page


def get_page_rows(attributes: list, wanted: dict, item_code_by_key: dict) -> dict:
	ranks = get_value_ranks(attributes[1:])
	rows_by_page = {cstr(values[0]).casefold(): (values[0], []) for values in wanted.values()}
	for values in sorted(
		wanted.values(),
		key=lambda values: [
			rank.get(cstr(value).casefold(), len(rank)) for rank, value in zip(ranks, values[1:], strict=True)
		],
	):
		rows_by_page[cstr(values[0]).casefold()][1].append(
			(get_size_label(list(values[1:])), item_code_by_key[get_combination_key(values)])
		)
	return rows_by_page


def get_value_ranks(attributes: list) -> list:
	rows = frappe.get_all(
		"Item Attribute Value",
		filters={"parent": ["in", attributes]},
		fields=["parent", "attribute_value"],
		order_by="idx asc",
	)
	ranks = {attribute: {} for attribute in attributes}
	for row in rows:
		rank = ranks[row.parent]
		rank.setdefault(cstr(row.attribute_value).casefold(), len(rank))
	return [ranks[attribute] for attribute in attributes]


def sort_by_size_order(rows: list, get_size) -> list:
	"""Sizes in the Size attribute's own order (S, M, L), not the order their items were made in. A
	size the attribute does not list keeps its place after the listed ones."""
	size_rank = {
		cstr(value).casefold(): rank
		for rank, value in enumerate(
			frappe.get_all(
				"Item Attribute Value",
				filters={"parent": SIZE_ATTRIBUTE},
				order_by="idx asc",
				pluck="attribute_value",
			)
		)
	}
	return sorted(rows, key=lambda row: size_rank.get(cstr(get_size(row)).casefold(), len(size_rank)))


def price_new_variants(item_template: str | int, page_names: list, listed_codes_by_page: dict) -> None:
	if not page_names:
		return

	prices = get_size_prices([code for codes in listed_codes_by_page.values() for code in codes])
	if not prices:
		return
	product_price = next(iter(prices.values()), {})
	for page_name in page_names:
		page_price = next(
			(prices[code] for code in listed_codes_by_page.get(page_name, []) if code in prices),
			product_price,
		)
		set_variant_prices(
			item_template,
			default_rate=get_copyable_compare_at(page_price),
			sale_rate=page_price.get("sale_rate"),
			style_attribute_variant_list=[page_name],
		)


def get_copyable_compare_at(size_price: dict) -> float | None:
	compare_at, price = size_price.get("default_rate"), size_price.get("sale_rate")
	if compare_at and price and compare_at < price:
		return None
	return compare_at


def ensure_attribute_exists(attribute_name: str, seed_value: str, abbreviation: str):
	"""An axis a product falls back to, created on first use. generate_variants() skips a product whose
	configurator axis is empty, leaving it with no storefront page at all."""
	if not frappe.db.exists("Item Attribute", attribute_name):
		attribute_doc = frappe.new_doc("Item Attribute")
		attribute_doc.attribute_name = attribute_name
		attribute_doc.append("item_attribute_values", {"attribute_value": seed_value, "abbr": abbreviation})
		attribute_doc.insert()

	return attribute_name


def make_unique_abbreviation(value: str, taken: set, base: str | None = None):
	base = (
		base
		or "".join(
			next((char for char in part if char.isalnum()), "") for part in cstr(value).split()
		).upper()
		or "X"
	)
	if base.casefold() not in taken:
		return base

	suffix = 2
	while f"{base}{suffix}".casefold() in taken:
		suffix += 1
	return f"{base}{suffix}"


def get_default_stock_uom():
	return frappe.db.get_single_value("Stock Settings", "stock_uom") or "Nos"


@frappe.whitelist(methods=["POST"])
def update_product(
	item_template: str,
	title: str | None = None,
	category: str | None = None,
	description: str | None = None,
	disabled: int | str | None = None,
	collections: list | str | None = None,
):
	"""`collections` replaces the product's collections; `category` only changes its Item Group."""
	frappe.has_permission("Item", doc=item_template, ptype="write", throw=True)

	item = frappe.get_doc("Item", item_template)
	if title is not None:
		# Item.validate backfills a blank item_name from item_code, so a cleared title silently survives.
		title = cstr(title).strip()
		if not title:
			frappe.throw(_("Title is required."))
		check_title_length(title)
		item.item_name = title
	previous_category = item.item_group
	if category is not None:
		item.item_group = get_category(category)
	if collections is not None:
		collections = parse_collections(collections)
	if description is not None:
		item.description = description
	if disabled is not None:
		item.disabled = cint(disabled)
	item.save()

	if collections is not None:
		save_product_collections(item.name, collections)
	if item.item_group != previous_category:
		save_variant_collections([item.name])

	return {"name": item.name}


def check_product_has_no_history(title: str, item_codes: list) -> None:
	"""Refuse a product any document still refers to, one query per doctype however many sizes it has.
	A cancelled order still carries its lines, so docstatus is deliberately not filtered on."""
	messages = {
		"Sales Order Item": _("{0} has been ordered before, so it cannot be deleted."),
		"Delivery Note Item": _("{0} has been shipped before, so it cannot be deleted."),
		"Sales Invoice Item": _("{0} has been invoiced before, so it cannot be deleted."),
		"Packing Slip Item": _("{0} is on a packing slip, so it cannot be deleted."),
		"Quotation Item": _("{0} has been quoted before, so it cannot be deleted."),
		"Material Request Item": _("{0} is on a material request, so it cannot be deleted."),
		"Stock Ledger Entry": _("{0} has stock movement against it, so it cannot be deleted."),
		"Storefront Analytics Event": _("{0} has been viewed by shoppers, so it cannot be deleted."),
	}
	for doctype in HISTORY_BLOCKERS:
		for item_code_chunk in create_batch(item_codes, IN_CLAUSE_CHUNK_SIZE):
			if frappe.get_all(doctype, filters={"item_code": ["in", item_code_chunk]}, limit=1):
				frappe.throw(
					f"{messages[doctype].format(title)} {_('Archive it instead.')}",
					title=_("This product has a history"),
				)


def check_product_chain_is_deletable(chain: dict, item_template: str | int) -> None:
	"""Ask the framework whether every document in the chain may go, before any of them does.
	frappe.delete_doc deletes attachments before it checks links, and the rollback restores SQL, not disk."""
	from frappe.model.delete_doc import get_linked_docs, raise_link_exists_exception

	documents = [
		*(("Style Attribute Variant", name) for name in chain["variants"]),
		*(("Style Attribute Configurator", name) for name in chain["configurators"]),
		*(("Item", item_code) for item_code in chain["item_codes"]),
		("Item", cstr(item_template)),
	]
	doomed = {(doctype, cstr(name)) for doctype, name in documents}

	for doctype, name in documents:
		# ponytail: one load per document because the framework's link reader takes a document, and
		# delete_doc loads each of them again anyway; batch it if a product ever carries enough
		# options that the double load shows up.
		document = frappe.get_doc(doctype, name)
		for link in get_linked_docs(document):
			reference = (link["reference_doctype"], cstr(link["reference_docname"]))
			if reference in doomed or link["reference_doctype"] in CLEARED_ON_ITEM_TRASH:
				continue
			raise_link_exists_exception(document, link["reference_doctype"], link["reference_docname"])


@frappe.whitelist(methods=["POST"])
def delete_product(item_template: str | int):
	"""Remove a product nothing refers to, options and sellable sizes included.
	A product with any history stays - see check_product_has_no_history."""
	frappe.has_permission("Item", doc=item_template, ptype="delete", throw=True)

	title = frappe.db.get_value("Item", item_template, "item_name")
	if title is None:
		frappe.throw(_("Product {0} not found").format(item_template))

	chain = get_product_chain(item_template)
	chain["item_codes"] = list(
		{*chain["item_codes"], *frappe.get_all("Item", filters={"variant_of": item_template}, pluck="name")}
	)
	check_product_has_no_history(title, [cstr(item_template), *chain["item_codes"]])
	check_product_chain_is_deletable(chain, item_template)

	# Options first, then their configurators, then the sellable items, then the product itself -
	# each link is deleted before the row it points at.
	for variant_name in chain["variants"]:
		frappe.delete_doc("Style Attribute Variant", variant_name)
	for configurator in chain["configurators"]:
		frappe.delete_doc("Style Attribute Configurator", configurator)
	for item_code in chain["item_codes"]:
		frappe.delete_doc("Item", item_code)
	frappe.delete_doc("Item", item_template)

	return {"deleted": item_template}


@frappe.whitelist(methods=["POST"])
def set_restock_level(item_template: str | int, level: int | str):
	"""The stock level this product reads as low at, written to Item.safety_stock on every size.
	Deliberately not ERPNext's reorder/auto_indent - nothing here raises a purchase."""
	frappe.has_permission("Item", doc=item_template, ptype="write", throw=True)

	level = cint(level)
	if level < 0:
		frappe.throw(_("A restock level cannot be negative."))

	item_codes = get_product_chain(item_template)["item_codes"]
	if not item_codes:
		frappe.throw(_("This product has no sizes to watch yet."))

	frappe.db.set_value("Item", {"name": ["in", item_codes]}, "safety_stock", level)
	from commera.storefront_cache import bump_catalog

	bump_catalog()

	return {"item_codes": item_codes, "level": level}


@frappe.whitelist(methods=["POST"])
def set_variant_published(style_attribute_variant: str, publish: int | str):
	variant = frappe.get_doc("Style Attribute Variant", style_attribute_variant)
	variant.check_permission("write")

	publish = cint(publish)
	if publish:
		blockers = get_publish_blockers([variant.name])[variant.name]
		if blockers:
			frappe.throw(_("Cannot publish yet: {0}").format(", ".join(blockers)))

	was_published = variant.is_published
	variant.is_published = publish
	variant.save()
	if publish and not was_published:
		telemetry.capture("product_published")

	return {"name": variant.name, "is_published": bool(variant.is_published)}


@frappe.whitelist(methods=["POST"])
def add_product_images(style_attribute_variant: str, file_urls: list | str):
	"""Attach already-uploaded files to an option, then report what still blocks publishing."""
	variant = frappe.get_doc("Style Attribute Variant", style_attribute_variant)
	variant.add_images(file_urls)
	variant.reload()

	return {
		"name": variant.name,
		"images": [row.image for row in variant.images],
		"blockers": get_publish_blockers([variant.name])[variant.name],
	}


@frappe.whitelist(methods=["POST"])
def remove_product_image(style_attribute_variant: str, file_url: str):
	variant = frappe.get_doc("Style Attribute Variant", style_attribute_variant)
	variant.remove_image(file_url)
	variant.reload()

	return {
		"name": variant.name,
		"images": [row.image for row in variant.images],
		"blockers": get_publish_blockers([variant.name])[variant.name],
	}


@frappe.whitelist(methods=["POST"])
def move_product_image(style_attribute_variant: str, file_url: str, position: int | str = 0):
	"""Put one photo at a position, 0 being the cover. Undoing a removal puts the photo back where it was."""
	variant = frappe.get_doc("Style Attribute Variant", style_attribute_variant)
	variant.check_permission("write")
	moved = next((row for row in variant.images if row.image == file_url), None)
	if not moved:
		frappe.throw(_("Image not found on this variant: {0}").format(file_url))

	rows = [row for row in variant.images if row is not moved]
	rows.insert(max(0, min(cint(position), len(rows))), moved)
	for index, row in enumerate(rows, start=1):
		row.idx = index
	variant.images = rows
	variant.save()

	return {"name": variant.name, "images": [row.image for row in variant.images]}


@frappe.whitelist(methods=["POST"])
def save_product_prices(style_attribute_variant: str, size_prices: list | str):
	"""Edit the per-size default and sale prices of one option."""
	variant = frappe.get_doc("Style Attribute Variant", style_attribute_variant)
	return variant.save_size_prices(size_prices)


@frappe.whitelist(methods=["POST"])
def set_variant_price(
	style_attribute_variant: str,
	default_rate: float | str | None = None,
	sale_rate: float | str | None = None,
):
	for rate in (default_rate, sale_rate):
		if rate is not None and flt(rate) <= 0:
			frappe.throw(_("Enter a price above zero. A price cannot be removed once it is set."))

	variant = frappe.get_doc("Style Attribute Variant", style_attribute_variant)
	variant.check_permission("write")

	return set_variant_prices(
		variant.item_style,
		default_rate=default_rate,
		sale_rate=sale_rate,
		overwrite_existing=1,
		style_attribute_variant_list=[style_attribute_variant],
	)


@frappe.whitelist(methods=["POST"])
def save_all_variant_values(
	item_template: str,
	default_rate: float | str | None = None,
	sale_rate: float | str | None = None,
	weight: float | str | None = None,
	length: float | str | None = None,
	width: float | str | None = None,
	height: float | str | None = None,
):
	frappe.has_permission("Item", doc=item_template, ptype="write", throw=True)
	for rate in (default_rate, sale_rate):
		if rate is not None and flt(rate) <= 0:
			frappe.throw(_("Enter a price above zero. A price cannot be removed once it is set."))
	specs = {
		key: flt(value)
		for key, value in {"weight": weight, "length": length, "width": width, "height": height}.items()
		if value is not None
	}
	if any(value < 0 for value in specs.values()):
		frappe.throw(_("Weight and package size cannot be negative."))

	if default_rate is not None or sale_rate is not None:
		set_variant_prices(
			item_template, default_rate=default_rate, sale_rate=sale_rate, overwrite_existing=1
		)
	if specs:
		save_package_specs(get_size_item_codes(item_template), specs)


@frappe.whitelist(methods=["POST"])
def receive_product_stock(
	style_attribute_variant: str, received_quantities: dict | str, valuation_rates: dict | str | None = None
):
	"""Take stock in against one option - a submitted Material Receipt into the shop warehouse."""
	variant = frappe.get_doc("Style Attribute Variant", style_attribute_variant)
	return {"stock_entry": variant.receive_stock(received_quantities, valuation_rates)}


@frappe.whitelist(methods=["POST"])
def set_product_published(item_template: str, publish: int | str):
	"""Publish or unpublish every option of a product in one go.

	Options that are not ready are skipped rather than failing the whole request, and come back named.
	"""
	result, went_live = save_product_published(item_template, publish)
	if went_live:
		telemetry.capture("product_published")
	return result


def save_product_published(item_template: str, publish: int | str) -> tuple[dict, bool]:
	frappe.has_permission("Item", doc=item_template, ptype="write", throw=True)

	publish = cint(publish)
	configurators = frappe.get_all(
		"Style Attribute Configurator", filters={"item_template": item_template}, pluck="name"
	)
	if not configurators:
		return {"updated": [], "skipped": []}, False

	variants = frappe.get_all(
		"Style Attribute Variant",
		filters={"configurator": ["in", configurators]},
		fields=["name", "attribute_value", "display_name", "is_published"],
	)
	variant_names = [row.name for row in variants]

	blockers = get_publish_blockers(variant_names) if publish else {}

	updated = []
	skipped = []
	for row in variants:
		label = row.attribute_value or row.display_name
		if blockers.get(row.name):
			skipped.append({"option": label, "blockers": blockers[row.name]})
			continue

		# ponytail: one save per option so validation and route generation still run,
		# move to a background job if a product ever carries more than a few dozen options
		variant = frappe.get_doc("Style Attribute Variant", row.name)
		variant.is_published = publish
		variant.save()
		updated.append(label)

	went_live = bool(publish) and any(not row.is_published and not blockers.get(row.name) for row in variants)
	return {"updated": updated, "skipped": skipped}, went_live


def get_unpublishable_options(limit: int = 5):
	"""Options that cannot go live yet, with the reason, across the whole catalogue.
	`limit=0` returns every one, so a caller showing a preview can still count the rest in one pass."""
	variants = frappe.get_all(
		"Style Attribute Variant",
		filters={"is_published": 0},
		fields=["name", "configurator", "attribute_value", "display_name"],
		order_by="modified desc",
	)
	if not variants:
		return []

	blockers_by_variant = get_publish_blockers([row.name for row in variants])

	templates_by_configurator = {
		row.name: row.item_template
		for row in frappe.get_all(
			"Style Attribute Configurator",
			filters={"name": ["in", list({row.configurator for row in variants if row.configurator})]},
			fields=["name", "item_template"],
		)
	}
	titles = {
		row.name: row.item_name
		for row in frappe.get_all(
			"Item",
			filters={"name": ["in", list(set(templates_by_configurator.values()))]},
			fields=["name", "item_name"],
		)
	}

	blocked = []
	for row in variants:
		blockers = blockers_by_variant[row.name]
		if not blockers:
			continue

		template = templates_by_configurator.get(row.configurator)
		if not template:
			# An option whose configurator or template is gone has no product screen to link to.
			continue

		blocked.append(
			{
				"variant": row.name,
				"product": template,
				"title": titles.get(template) or template,
				"option": row.attribute_value or row.display_name,
				"blockers": blockers,
			}
		)
		if cint(limit) and len(blocked) >= cint(limit):
			break

	return blocked
