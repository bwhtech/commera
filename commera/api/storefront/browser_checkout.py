"""The checkout of the Classic pages, which works on the quotation of the browser cart."""

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit

from commera.abandoned_checkout.tracker import record_checkout_activity
from commera.checkout.addresses import save_checkout_address
from commera.checkout.delivery import get_cart_shipping_options
from commera.checkout.gateways import get_checkout_payment_methods
from commera.checkout.guest import is_guest
from commera.checkout.payments import open_checkout, resolve_checkout_payment
from commera.checkout.quotation import get_cart_quotation
from commera.checkout.session import (
	choose_delivery_option,
	fill_from_cart,
	lock_for_edit,
	reset_delivery_option,
)
from commera.checkout.totals import get_delivery_summary, get_priced_checkout_summary
from commera.customers.party import get_user_email
from commera.localization.cart_currency import get_cart_delivery_configuration
from commera.platform.db import retry_on_deadlock


# Guest checkout: refuses any caller without a guest cart cookie, and is rate limited.
@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep: guest-whitelisted-method
@rate_limit(limit=100, seconds=60 * 60)
@retry_on_deadlock
def initiate_checkout_with_mode(
	payment_mode: str = "",
	delivery_option: str | None = None,
	expected_total: float | None = None,
	payment_phone: str | None = None,
):
	return open_checkout(
		get_cart_quotation(), payment_mode, delivery_option, expected_total, payment_phone=payment_phone
	)


@frappe.whitelist(methods=["POST"])
@retry_on_deadlock
def generate_quotation_for_cart(cart: dict):
	return fill_from_cart(lock_for_edit(get_cart_quotation()), cart)


# Guest checkout starts here; it creates at most one Customer per email and is rate limited.
@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep: guest-whitelisted-method
@rate_limit(limit=100, seconds=60 * 60)
@retry_on_deadlock
def update_quotation_address(address: dict, cart: dict | None = None):
	address = frappe.parse_json(address)
	email = address.get("billing_address", {}).get("email")
	quotation = save_checkout_address(address, email, browser_cart=cart, follow_cart=False)
	return get_address_saved_response(quotation)


def get_address_saved_response(quotation) -> dict:
	summary = get_priced_checkout_summary(quotation)
	return {
		"message": _("Addresses updated successfully"),
		"payment_methods": [] if summary["amount_due"] == 0 else get_checkout_payment_methods(quotation),
		"checkout_summary": summary,
	}


# Gateway return page for guests too: validate_reference_owner ties the reference to the caller's cart.
@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep: guest-whitelisted-method
@rate_limit(limit=100, seconds=60 * 60)
@retry_on_deadlock
def confirm_payment(reference_id: str, payment_mode: str | None = None):
	"""Resolve the outcome of a checkout the shopper has just come back from.

	`reference_id` is a Gateway Payment Request (name or gateway session id), or the Quotation for COD and free orders.
	"""
	return resolve_checkout_payment(reference_id, payment_mode)


# Guest checkout: refuses any caller without a guest cart cookie, and is rate limited.
@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep: guest-whitelisted-method
@rate_limit(limit=100, seconds=60 * 60)
def apply_shipping_rule():
	quotation = get_cart_quotation()
	if reset_delivery_option(quotation) and not is_guest():
		record_checkout_activity(email=get_user_email(frappe.session.user), quotation=quotation)
	return get_cart_delivery_configuration(quotation)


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
	return get_delivery_summary(choose_delivery_option(get_cart_quotation(), delivery_option))
