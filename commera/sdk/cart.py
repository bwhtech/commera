from contextlib import contextmanager

import frappe
from frappe import _
from frappe.utils.data import cint, cstr, flt

from commera.catalog.stock import get_available_stocks, get_quantity_available
from commera.catalog.variants import get_listed_items
from commera.checkout.charges import get_priced_checkout_summary, reprice_shipping_discount
from commera.checkout.guest import get_guest_cart_name, is_guest
from commera.checkout.plugin_hooks import apply_plugin_fees
from commera.checkout.prices import describe_items, validate_available
from commera.checkout.quotation import get_cart_quotation, get_open_cart_quotation_meta
from commera.checkout.state import checkout_write_lock, save_cart_quotation
from commera.checkout.stock import MAX_CART_LINES
from commera.commera.doctype.commera_cart.commera_cart import CommeraCart, get_session_cart
from commera.discounts.allocations import get_allocations
from commera.gift_cards.redemption import apply_code as apply_cart_code
from commera.gift_cards.redemption import remove_gift_card as remove_cart_gift_card
from commera.localization import get_localization
from commera.localization.market_prices import MarketPrices
from commera.plugins.fields import get_plugin_fieldnames, validate_plugin_fieldnames
from commera.sdk.lines import LineProducts
from commera.sdk.types import AppliedCodeCart, Cart, CheckoutSummary, NewCartLine, PricedCart

__all__ = [
	"add_discount_code",
	"add_lines",
	"apply_code",
	"get_cart",
	"get_priced_cart",
	"remove_discount_code",
	"remove_gift_card",
	"remove_lines",
	"set_cart_attributes",
	"set_cart_fields",
	"set_lines",
	"update_lines",
]


def get_cart() -> Cart | None:
	"""The session shopper's cart, a guest's included, or None when they have not started one."""
	quotation = get_cart_quotation()
	if quotation.is_new():
		return None

	products = LineProducts([row.item_code for row in quotation.items])
	return {
		"name": quotation.name,
		"customer": quotation.party_name if quotation.quotation_to == "Customer" else None,
		"currency": quotation.currency,
		"items": [
			{
				"item_code": row.item_code,
				"title": products.get_title(row.item_code, row.item_name),
				"qty": flt(row.qty),
				"rate": flt(row.rate),
				"amount": flt(row.amount),
				"discount": flt(row.custom_code_discount) * flt(row.qty),
				"attributes": frappe.parse_json(row.custom_line_attributes or "{}"),
			}
			for row in quotation.items
		],
		"discounts": get_allocations(quotation),
		"attributes": frappe.parse_json(quotation.custom_cart_attributes or "{}"),
		"total": flt(quotation.total),
		"grand_total": flt(quotation.grand_total),
		"plugin_fields": {
			fieldname: quotation.get(fieldname) for fieldname in get_plugin_fieldnames("Quotation")
		},
	}


def set_cart_fields(values: dict) -> CheckoutSummary:
	"""Before checkout the fields wait on the server cart; a cart in payment is refused."""
	validate_plugin_fieldnames("Quotation", values)
	quotation = get_open_cart_quotation()
	if not quotation:
		cart = get_session_cart(create=True)
		cart.set_plugin_fields(values)
		cart.save(ignore_permissions=True)
		preview = cart.get_quotation_preview()
		apply_plugin_fees(preview)
		return get_priced_checkout_summary(preview)

	with checkout_write_lock(quotation):
		quotation.update(values)
		apply_plugin_fees(quotation)
		save_cart_quotation(quotation)
		return get_priced_checkout_summary(quotation)


def get_open_cart_quotation():
	if is_guest():
		cart_name = get_guest_cart_name()
		return frappe.get_doc("Quotation", cart_name) if cart_name else None
	meta = get_open_cart_quotation_meta(["name"])
	return frappe.get_doc("Quotation", meta.name) if meta else None


def set_cart_attributes(values: dict) -> PricedCart:
	"""None removes a key; attributes reach the order as `attributes`."""
	cart = get_session_cart(create=True)
	cart.set_attributes(values)
	return save_server_cart(cart)


def get_priced_cart() -> PricedCart | None:
	cart = get_session_cart(for_update=False)
	return price_cart(cart) if cart else None


class CartChangedError(frappe.ValidationError):
	pass


def add_lines(lines: list[NewCartLine]) -> PricedCart:
	"""Only items a published product sells. The storefront shows new lines on the shopper's next page
	load."""
	if len(lines) > MAX_CART_LINES:
		frappe.throw(_("A cart holds at most {0} lines.").format(MAX_CART_LINES))
	validate_quantities(lines)
	validate_items_for_sale(lines)
	cart = get_session_cart(create=True)
	cart.add_lines(lines)
	return save_server_cart(cart)


def set_lines(lines: list[dict], revision: int | None) -> PricedCart | None:
	"""Make the cart hold exactly `lines`: `{line_id, qty}` keeps a line (0 drops it), `{item_code, qty}` adds
	one, the rest go. `revision` is the one the caller read, None for no cart; refused while paying."""
	max_entries = 2 * MAX_CART_LINES
	if len(lines) > max_entries:
		frappe.throw(_("A cart replacement accepts at most {0} entries.").format(max_entries))
	validate_quantities(lines)
	with locked_open_checkout():
		return replace_lines(lines, revision)


@contextmanager
def locked_open_checkout():
	"""The open checkout, locked in checkout_write_lock's order and refused while paying, or None."""
	quotation = get_open_cart_quotation()
	if not quotation:
		yield None
		return
	with checkout_write_lock(quotation):
		yield quotation


def validate_quantities(lines: list[dict]):
	for line in lines:
		least = 0 if line.get("line_id") else 1
		if cint(line.get("qty", 1)) < least:
			frappe.throw(_("A kept line needs a quantity of 0 or more, and a new line 1 or more."))


def replace_lines(lines: list[dict], revision: int | None) -> PricedCart | None:
	cart = get_session_cart()
	if (cint(cart.revision) if cart else None) != revision:
		frappe.throw(_("The cart changed. Read it again and retry."), CartChangedError)
	cart = cart or get_session_cart(create=True)
	kept = {line["line_id"]: cint(line["qty"]) for line in lines if line.get("line_id")}
	for line_id in kept:
		cart.get_line(line_id)
	validate_increases(cart, [{"line_id": line_id, "qty": qty} for line_id, qty in kept.items()])
	cart.update_lines([{"line_id": row.name, "qty": kept.get(row.name, 0)} for row in cart.lines])
	if new_lines := [line for line in lines if not line.get("line_id")]:
		validate_items_for_sale(new_lines)
		cart.add_lines(new_lines)
	if cart.is_new() and not cart.lines:
		return None
	return save_server_cart(cart)


def validate_items_for_sale(lines: list[dict]):
	item_codes = {cstr(line["item_code"]) for line in lines}
	if unlisted := item_codes - get_listed_items(list(item_codes), sellable_only=True):
		frappe.throw(_("{0} is not for sale.").format(describe_items(unlisted)))
	validate_market_prices(item_codes)


def validate_increases(cart: CommeraCart, lines: list[dict]):
	"""Lowering or dropping a line is always allowed; buying more needs a price in the market."""
	raised = set()
	for line in lines:
		row = cart.get_line(line["line_id"])
		if "qty" in line and cint(line["qty"]) > cint(row.qty):
			raised.add(cstr(row.item_code))
	validate_market_prices(raised)


def validate_market_prices(item_codes: set[str]):
	validate_available(MarketPrices.current(), list(item_codes))


def update_lines(lines: list[dict]) -> PricedCart:
	cart = get_existing_cart()
	validate_increases(cart, lines)
	cart.update_lines(lines)
	return save_server_cart(cart)


def remove_lines(line_ids: list[str]) -> PricedCart:
	cart = get_existing_cart()
	cart.remove_lines(line_ids)
	return save_server_cart(cart)


def add_discount_code(code: str) -> PricedCart:
	with locked_open_checkout() as quotation:
		cart = get_existing_cart()
		cart.add_discount_code(code)
		return save_cart_codes(cart, quotation)


def remove_discount_code(code: str) -> PricedCart:
	with locked_open_checkout() as quotation:
		cart = get_existing_cart()
		cart.remove_discount_code(code)
		return save_cart_codes(cart, quotation)


def apply_code(code: str, *, kind: str = "auto") -> AppliedCodeCart:
	"""Apply a discount code or gift card code to the session cart."""
	with locked_open_checkout() as quotation:
		cart = get_existing_cart()
		outcome = apply_cart_code(cart, cstr(code).strip(), kind=kind)
		return {**save_cart_codes(cart, quotation), "applied_kind": outcome["kind"]}


def remove_gift_card(gift_card_id: str) -> PricedCart:
	with locked_open_checkout() as quotation:
		cart = get_existing_cart()
		remove_cart_gift_card(cart, cstr(gift_card_id).strip())
		return save_cart_codes(cart, quotation)


def save_cart_codes(cart: CommeraCart, quotation) -> PricedCart:
	"""Sync discount codes and gift card IDs onto an open checkout quotation."""
	if quotation:
		from commera.gift_cards.redemption import allocate_gift_cards_on_quotation, attach_cart_gift_cards

		quotation.custom_discount_codes = cart.discount_codes
		card_ids = attach_cart_gift_cards(quotation, cart)
		reprice_shipping_discount(quotation)
		allocate_gift_cards_on_quotation(quotation, card_ids)
		save_cart_quotation(quotation)
	return save_server_cart(cart)


def get_existing_cart() -> CommeraCart:
	cart = get_session_cart()
	if not cart:
		frappe.throw(_("Add something to your cart first."), frappe.DoesNotExistError)
	return cart


def save_server_cart(cart: CommeraCart) -> PricedCart:
	cart.move_to_market(get_localization().market.handle)
	cart.save(ignore_permissions=True)
	return price_cart(cart)


def price_cart(cart: CommeraCart) -> PricedCart:
	"""Priced in the request's market. A read saves no switch: the next change to the cart does."""
	cart.move_to_market(get_localization().market.handle)
	priced = cart.get_priced_cart()
	line_products = LineProducts([line["item_code"] for line in priced["lines"]])
	products = line_products.get_cart_products()
	warehouse = frappe.get_cached_value("Commera Settings", "Commera Settings", "ecommerce_warehouse")
	stocks = get_available_stocks([line["item_code"] for line in priced["lines"]], warehouse)
	for line in priced["lines"]:
		line["title"] = line_products.get_title(line["item_code"], line["title"])
		line["product"] = products.get(line["item_code"])
		line["quantity_available"] = get_quantity_available(stocks[cstr(line["item_code"])])
	priced["total_quantity"] = sum(line["qty"] for line in priced["lines"])
	return priced
