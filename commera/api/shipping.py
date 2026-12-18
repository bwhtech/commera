import frappe
from frappe.rate_limiter import rate_limit

from commera.cart_charges import (
	get_cart_shipping_options,
	get_priced_checkout_summary,
	save_delivery_option,
)
from commera.core import get_cart_quotation
from commera.shipping.shipment import get_order_shipments
from commera.utils import validate_document_access

__all__ = [
	"get_order_tracking",
	"get_shipping_options",
	"read_order_tracking",
	"set_delivery_option",
]


# Guest checkout: refuses any caller without a guest cart cookie, and is rate limited.
@frappe.whitelist(allow_guest=True)  # nosemgrep: guest-whitelisted-method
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
@frappe.whitelist(allow_guest=True)  # nosemgrep: guest-whitelisted-method
@rate_limit(limit=120, seconds=60 * 60)
def get_order_tracking(sales_order: str, key: str | None = None) -> dict:
	"""Customer-facing tracking for one of their own orders, or one whose private link they hold."""
	validate_document_access("Sales Order", sales_order, key)
	return read_order_tracking(sales_order)


def read_order_tracking(sales_order: str) -> dict:
	shipments = get_order_shipments(
		sales_order, fields=["name", "awb_number", "carrier", "custom_shipment_status", "tracking_url"]
	)
	if not shipments or not shipments[0].awb_number:
		return {"has_tracking": False}

	shipment = shipments[0]
	events = frappe.get_all(
		"Shipping Tracking Event",
		filters={"parent": shipment.name, "parenttype": "Shipment"},
		fields=["timestamp", "status", "location", "message"],
		order_by="timestamp desc",
	)
	return {
		"has_tracking": True,
		"awb": shipment.awb_number,
		"carrier": shipment.carrier,
		"status": shipment.custom_shipment_status,
		"tracking_url": shipment.tracking_url,
		"events": events,
	}
