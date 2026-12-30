import frappe
from frappe import _
from frappe.rate_limiter import rate_limit

from commera.catalog.product_page import get_available_sizes
from commera.catalog.stock import get_available_stocks
from commera.checkout.stock import (
	get_cart_item_codes,
	get_cart_price,
	get_cart_prices,
	get_stock_shortfalls,
)


# Guests hold carts before signing in; this reads catalogue price and stock, both already public.
@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])  # nosemgrep: guest-whitelisted-method
@rate_limit(limit=1200, seconds=60 * 60)
def get_detail_for_cart_items(items: list | str):
	items = frappe.parse_json(items)
	commera_settings = frappe.get_cached_doc("Commera Settings")
	warehouse = commera_settings.ecommerce_warehouse

	item_codes = get_cart_item_codes(items)
	stock_by_item_code = get_available_stocks(item_codes, warehouse)
	prices_by_item_code = get_cart_prices(item_codes)

	stock_data = {}
	for item_code in item_codes:
		default_price, sale_price = prices_by_item_code[item_code]
		stock_detail = stock_by_item_code.get(item_code, {})
		stock_data[item_code] = {
			"stock": (None if stock_detail.get("unlimited") else stock_detail.get("stock_qty", 0))
			if sale_price is not None
			else 0,
			"default_price": default_price,
			"sale_price": sale_price,
		}

	return {"stock_data": stock_data}


# Guests hold carts before signing in; this reads catalogue stock, which is already public.
@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])  # nosemgrep: guest-whitelisted-method
@rate_limit(limit=1200, seconds=60 * 60)
def validate_cart_stock(items: list | str):
	errors = get_stock_shortfalls(frappe.parse_json(items))
	if errors:
		return {"message": errors}

	return {"success": True}


# Guests change size on the cart before signing in; this reads catalogue sizes, price and stock,
# which are already public.
@frappe.whitelist(  # nosemgrep: guest-whitelisted-method
	allow_guest=True, methods=["GET", "POST"], rate_limit=None
)
def update_variant(product_name: str, size: str | None = None, variant: str | None = None):
	# Guests can call this: an unpublished variant's sizes and prices stay hidden, as on the product page.
	if not frappe.db.exists("Style Attribute Variant", {"name": product_name, "is_published": 1}):
		raise frappe.DoesNotExistError(_("Product not found."))
	product_variant = frappe.get_cached_doc("Style Attribute Variant", product_name)
	commera_settings = frappe.get_cached_doc("Commera Settings")
	warehouse = commera_settings.ecommerce_warehouse
	available_sizes = get_available_sizes(product_variant, warehouse)
	selected_item = next(
		(row for row in available_sizes if (row["item_code"] == variant if variant else row["size"] == size)),
		None,
	)
	if not selected_item:
		frappe.throw(_("Selected size not found."))

	default_price, sale_price = get_cart_price(selected_item["item_code"])
	if sale_price is None:
		frappe.throw(_("Selected size is not available in this market."))

	return {
		"variant": selected_item,
		"default_price": default_price,
		"price": sale_price,
	}
