import frappe
from frappe import _
from frappe.utils.data import cstr, flt

from commera.localization.market_prices import MarketPrices
from commera.utils import get_available_stocks

MAX_CART_LINES = 50


def get_cart_item_codes(items) -> list[str]:
	"""Distinct item codes of browser cart lines. Refuses more than a cart can hold."""
	if len(items) > MAX_CART_LINES:
		frappe.throw(_("A cart holds at most {0} lines.").format(MAX_CART_LINES))
	return list(
		dict.fromkeys(
			cstr(entry.get("variant", {}).get("item_code"))
			for entry in items
			if entry.get("variant", {}).get("item_code")
		)
	)


def get_cart_price(item_code: str, prices: MarketPrices | None = None) -> tuple[float | None, float | None]:
	return get_cart_prices([item_code], prices)[item_code]


def get_cart_prices(
	item_codes: list[str], prices: MarketPrices | None = None
) -> dict[str, tuple[float | None, float | None]]:
	"""(compare-at, price) by item code, read in one query."""
	prices = prices or MarketPrices.current()
	sale, compare_at = prices.get_base_rates(item_codes)
	result = {}
	for item_code in item_codes:
		price = prices.price(sale.get(item_code), compare_at.get(item_code))
		result[item_code] = (flt(compare_at.get(item_code)) if price is not None else None, price)
	return result


def get_stock_shortfalls(items) -> list[str]:
	"""Cart lines the warehouse cannot fulfil, as shopper-facing strings. Empty when the cart is sellable."""
	warehouse = frappe.get_cached_value("Commera Settings", "Commera Settings", "ecommerce_warehouse")
	stock_by_item_code = get_available_stocks(get_cart_item_codes(items), warehouse)

	shortfalls = []
	for entry in items:
		item_code = cstr(entry.get("variant", {}).get("item_code"))
		stock_detail = stock_by_item_code.get(item_code, {})
		if not item_code or stock_detail.get("unlimited"):
			continue

		available_qty = flt(stock_detail.get("stock_qty", 0))
		requested_qty = flt(entry.get("qty", 1))
		if requested_qty > available_qty:
			item_name = entry.get("item", {}).get("display_name") or item_code
			shortfalls.append(
				_("{0} - Requested: {1}, In Stock: {2}").format(
					item_name, f"{requested_qty:g}", f"{available_qty:g}"
				)
			)

	return shortfalls


def validate_stock_available(items):
	"""Refuse a cart the warehouse cannot fulfil.
	The cart page's check lives in the browser - a tampered client otherwise posts any quantity it likes."""
	shortfalls = get_stock_shortfalls(items)
	if not shortfalls:
		return

	frappe.throw(
		_("Some items are out of stock:") + "<br>" + "<br>".join(shortfalls),
		title=_("Out Of Stock"),
	)
