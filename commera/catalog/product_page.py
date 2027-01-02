import frappe
from frappe import _
from frappe.utils import cstr, flt

from commera.catalog.base_prices import get_sales_units
from commera.catalog.card_prices import get_discount_percent
from commera.catalog.option_rules import (
	DEFAULT_OPTION_ATTRIBUTE,
	SIZE_ATTRIBUTE,
	get_variant_options,
	sort_by_size_order,
)
from commera.catalog.stock import get_available_stocks
from commera.localization.market_prices import MarketPrices

DEFAULT_PRODUCT_IMAGE = "/assets/commera/images/no-image.svg"


def get_product_detail(route, selected_size=None, selected_variant=None):
	# get_doc of a missing record queues a "not found" message that reaches the response even when caught.
	name = frappe.db.get_value("Style Attribute Variant", {"route": route, "is_published": 1}, "name")
	if not name:
		return None
	product_variant = frappe.get_cached_doc("Style Attribute Variant", name)

	product = frappe.get_cached_doc("Item", product_variant.item_style)
	commera_settings = frappe.get_cached_doc("Commera Settings")
	warehouse = commera_settings.ecommerce_warehouse

	prices = MarketPrices.current()
	available_sizes = get_available_sizes(product_variant, warehouse)
	price_sizes(available_sizes, prices)
	selected_item = get_selected_item(available_sizes, selected_size, selected_variant)
	if not selected_item:
		selected_item = available_sizes[0] if available_sizes else None

	selected_price = (selected_item or {}).get("price")
	if prices.uses_store_prices:
		default_price = flt((selected_item or {}).get("compare_at_rate"))
		sale_price = (selected_item or {}).get("sale_rate")
	else:
		default_price = (selected_item or {}).get("compare_at_price")
		sale_price = selected_price

	images = [image.image for image in product_variant.images]

	return {
		"product_variant": product_variant,
		"product": product,
		"images": images,
		"available_sizes": available_sizes,
		# The size actually shown: an unknown ?size= falls back to the first size.
		"selected_size": (selected_item or {}).get("size"),
		"selected_item": selected_item,
		"default_price": default_price,
		"sale_price": sale_price,
		"selected_price": selected_price,
		"discount_percent": get_discount_percent(default_price, sale_price),
		"in_stock": bool((selected_item or {}).get("stock_detail", {}).get("in_stock")),
		"warehouse": warehouse,
		"currency": prices.currency,
		"option_names": get_option_names(product, product_variant.configurator),
	}


def get_option_names(item_template, configurator) -> list[str]:
	page_attribute = (
		frappe.get_cached_value("Style Attribute Configurator", configurator, "item_attribute")
		if configurator
		else None
	)
	return [
		row.attribute
		for row in item_template.get("attributes") or []
		if row.attribute not in (page_attribute, DEFAULT_OPTION_ATTRIBUTE)
	]


def get_option_label(option_names, lang=None) -> str:
	return " / ".join(_(name, lang=lang) for name in option_names) or _("Size", lang=lang)


def get_available_sizes(product_variant, warehouse):
	if not product_variant.sizes:
		return []
	item_codes = [size.item_code for size in product_variant.sizes]
	stocks = get_available_stocks(item_codes, warehouse)
	variant_options = get_variant_options(product_variant)
	sizes = [
		{
			"item_code": size.item_code,
			"size": size.size,
			"options": variant_options.get(size.item_code) or [{"name": SIZE_ATTRIBUTE, "value": size.size}],
			"stock_detail": stocks.get(
				cstr(size.item_code), {"stock_qty": 0.0, "in_stock": 0, "unlimited": 0}
			),
		}
		for size in product_variant.sizes
	]

	return sort_by_size_order(
		sizes,
		lambda row: next(
			(option["value"] for option in row["options"] if option["name"] == SIZE_ATTRIBUTE), None
		),
	)


def get_selected_item(available_sizes, selected_size, selected_variant=None):
	"""The item `selected_variant` or the size `selected_size` names, else the first in stock, else the first
	the market prices."""
	return (
		next(
			(row for row in available_sizes if selected_variant and row["item_code"] == selected_variant),
			None,
		)
		or next((row for row in available_sizes if row["size"] == selected_size), None)
		or next((row for row in available_sizes if row["stock_detail"].get("in_stock") == 1), None)
		or next((row for row in available_sizes if row.get("price") is not None), None)
	)


def price_sizes(sizes, prices):
	"""Price each size in the market, per its sales unit. A size with no price today is not for sale."""
	item_codes = [row["item_code"] for row in sizes]
	sale, compare_at = prices.get_base_rates(item_codes)
	units = get_sales_units(item_codes)
	for row in sizes:
		item_code = row["item_code"]
		row["unit"] = units.get(item_code)
		# None and 0.0 stay distinct: "not on this list" falls back, "free" does not.
		row["sale_rate"], row["compare_at_rate"] = sale.get(item_code), compare_at.get(item_code)
		row["price"] = prices.price(sale.get(item_code), compare_at.get(item_code))
		row["compare_at_price"] = prices.compare_at(row["price"], compare_at.get(item_code))
		if row["price"] is None:
			row["stock_detail"] = {**row["stock_detail"], "in_stock": False}
