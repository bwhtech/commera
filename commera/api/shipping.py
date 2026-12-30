import frappe
from frappe.rate_limiter import rate_limit

from commera.checkout.charges import (
	get_cart_shipping_options,
	get_priced_checkout_summary,
	save_delivery_option,
)
from commera.checkout.quotation import get_cart_quotation
from commera.orders.access import validate_document_access
from commera.shipping.tracking import read_order_tracking

__all__ = [
	"get_order_tracking",
	"get_shipping_options",
	"set_delivery_option",
]


# Guest checkout: refuses any caller without a guest cart cookie, and is rate limited.
@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])  # nosemgrep: guest-whitelisted-method
@rate_limit(limit=100, seconds=60 * 60)
def get_shipping_options() -> dict:
	"""Delivery options for the cart's address, plus the checkout summary so a re-quote shows its total.
	Never raises: checkout has to render even when the carrier is down."""
	quotation = get_cart_quotation()
	options = get_cart_shipping_options(quotation)
	if quotation and quotation.items:
		options["checkout_summary"] = get_priced_checkout_summary(quotation)
	return options


# Guest checkout: refuses any caller without a guest cart cookie, and is rate limited.
@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep: guest-whitelisted-method
@rate_limit(limit=100, seconds=60 * 60)
def set_delivery_option(delivery_option: str | None = None) -> dict:
	"""Persist the customer's choice and reprice the delivery fee server-side.

	The price comes from a fresh server-side quote, never the request: a client could ship for nothing.
	"""
	return save_delivery_option(get_cart_quotation(), delivery_option)


# Guests read tracking only with the order's private link key; validate_document_access compares it.
@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])  # nosemgrep: guest-whitelisted-method
@rate_limit(limit=120, seconds=60 * 60)
def get_order_tracking(sales_order: str, key: str | None = None) -> dict:
	"""Customer-facing tracking for one of their own orders, or one whose private link they hold."""
	validate_document_access("Sales Order", sales_order, key)
	return read_order_tracking(sales_order)
