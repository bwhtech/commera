"""The cart the Classic pages keep in the browser, and sync to the shopper's Commera Cart."""

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit
from frappe.utils.data import cint, cstr

from commera.catalog.product_page import get_available_sizes
from commera.catalog.stock import get_available_stocks
from commera.checkout.stock import (
	get_cart_item_codes,
	get_cart_price,
	get_cart_prices,
	get_stock_shortfalls,
	validate_items_listed,
)
from commera.checkout.totals import get_priced_checkout_summary
from commera.commera.doctype.commera_cart.commera_cart import (
	MAX_CART_LINES,
	CommeraCart,
	get_quantities_by_item_code,
	get_session_cart,
)
from commera.discounts.selection import get_discount_codes
from commera.localization import get_localization
from commera.sdk import cart as cart_sdk
from commera.www.cart.permalink import get_cart_lines


# Guests hold carts before signing in; the cart cookie scopes each call to the caller's own cart.
@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])  # nosemgrep: guest-whitelisted-method
@rate_limit(limit=1200, seconds=60 * 60)
def get_server_cart() -> dict | None:
	cart = get_session_cart()
	return get_cart_state(cart) if cart else None


@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep: guest-whitelisted-method
@rate_limit(limit=600, seconds=60 * 60)
def sync_server_cart(items: list | str, version: str | None = None) -> dict:
	# A stale browser version writes nothing; the server cart comes back instead.
	quantities = get_browser_quantities(items)
	selection = get_browser_selection(items)
	cart = get_session_cart(create=bool(quantities))
	if not cart:
		return {"version": None}
	# A browser that never read the cart cannot empty it: its empty list is no edit.
	if not cart.is_new() and version != cart.version and (version or not quantities):
		return {"conflict": True, **get_cart_state(cart)}

	validate_items_listed(get_raised_items(cart, quantities))
	changed = cart.set_quantities(quantities)
	if cart.set_selection(selection) or changed or cart.is_new():
		cart.move_to_market(get_localization().market.handle)
		cart.save(ignore_permissions=True)
	return {"version": cart.version}


@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep: guest-whitelisted-method
@rate_limit(limit=30, seconds=60 * 60)
def apply_discount_code(code: str) -> dict:
	return {**cart_sdk.add_discount_code(cstr(code).strip()), "checkout_summary": get_open_checkout_summary()}


@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep: guest-whitelisted-method
@rate_limit(limit=100, seconds=60 * 60)
def remove_discount_code(code: str) -> dict:
	return {
		**cart_sdk.remove_discount_code(cstr(code).strip()),
		"checkout_summary": get_open_checkout_summary(),
	}


def get_open_checkout_summary() -> dict | None:
	quotation = cart_sdk.get_open_cart_quotation()
	return get_priced_checkout_summary(quotation) if quotation else None


def get_raised_items(cart: CommeraCart, quantities: dict[str, int]) -> list[str]:
	"""New or raised lines only: an item unpublished since it was added must not block other edits."""
	current = get_quantities_by_item_code(cart.lines)
	return [item_code for item_code, qty in quantities.items() if qty > current.get(item_code, 0)]


def get_browser_quantities(items: list | str) -> dict[str, int]:
	from commera.platform.validation import parse_json_arg

	quantities = {}
	for entry in parse_json_arg(items, list, _("Cart items"), default=[]):
		if not isinstance(entry, dict):
			frappe.throw(_("Each cart line needs an item code and a quantity of at least 1."))
		item_code = cstr(entry.get("item_code")).strip()
		qty = cint(entry.get("qty"))
		if not item_code or qty < 1:
			frappe.throw(_("Each cart line needs an item code and a quantity of at least 1."))
		quantities[item_code] = quantities.get(item_code, 0) + qty
	if len(quantities) > MAX_CART_LINES:
		frappe.throw(_("A cart holds at most {0} lines.").format(MAX_CART_LINES))
	return quantities


def get_browser_selection(items: list | str) -> dict[str, bool]:
	from commera.platform.validation import parse_json_arg

	selection = {}
	for entry in parse_json_arg(items, list, _("Cart items"), default=[]):
		if not isinstance(entry, dict):
			continue
		item_code = cstr(entry.get("item_code")).strip()
		selection[item_code] = selection.get(item_code, False) or bool(cint(entry.get("selected", 1)))
	return selection


def get_cart_state(cart: CommeraCart) -> dict:
	selected_item_codes = {row.item_code for row in cart.get_selected_lines()}
	lines = get_cart_lines(get_quantities_by_item_code(cart.lines), [], keep_unavailable=True)
	for line in lines:
		line["selected"] = line["variant"]["item_code"] in selected_item_codes
	return {
		"version": cart.version,
		"lines": lines,
		"discount_codes": get_discount_codes(cart),
	}


# Guests hold carts before signing in; this reads catalogue price and stock, both already public.
@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])  # nosemgrep: guest-whitelisted-method
@rate_limit(limit=1200, seconds=60 * 60)
def get_detail_for_cart_items(items: list | str):
	from commera.platform.validation import parse_json_arg

	items = parse_json_arg(items, list, _("Cart items"), default=[])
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
	from commera.platform.validation import parse_json_arg

	errors = get_stock_shortfalls(parse_json_arg(items, list, _("Cart items"), default=[]))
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
