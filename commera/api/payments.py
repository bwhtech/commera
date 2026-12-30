import frappe
from frappe.rate_limiter import rate_limit

from commera.checkout.addresses import save_guest_cart, save_quotation_address
from commera.checkout.guest import get_guest_cart_name, is_guest
from commera.checkout.payments import open_checkout, resolve_checkout_payment
from commera.checkout.quotation import get_cart_quotation
from commera.checkout.state import (
	checkout_payment_start_lock,
	checkout_write_lock,
	checkout_write_lock_by_name,
	get_checkout_cart,
	get_quotation_for_cart,
)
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
	quotation = get_cart_quotation()
	with checkout_payment_start_lock(quotation) as pending_requests:
		return open_checkout(
			quotation,
			payment_mode,
			delivery_option,
			expected_total,
			payment_phone=payment_phone,
			pending_requests=pending_requests,
		)


@frappe.whitelist(methods=["POST"])
@retry_on_deadlock
def generate_quotation_for_cart(cart: dict):
	quotation = get_cart_quotation()
	with checkout_write_lock(quotation):
		return get_quotation_for_cart(get_checkout_cart(cart), quotation)


# Guest checkout starts here; it creates at most one Customer per email and is rate limited.
@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep: guest-whitelisted-method
@rate_limit(limit=100, seconds=60 * 60)
@retry_on_deadlock
def update_quotation_address(address: dict, cart: dict | None = None):
	address = frappe.parse_json(address)
	if is_guest():
		email = address.get("billing_address", {}).get("email")
		if cart_name := get_guest_cart_name():
			with checkout_write_lock_by_name(cart_name) as quotation:
				quotation = save_guest_cart(
					cart,
					email,
					defer_save=True,
					billing_address=address.get("billing_address"),
					existing_quotation=quotation,
				)
				return save_quotation_address(quotation, address, guarded=True)
		quotation = save_guest_cart(
			cart, email, defer_save=True, billing_address=address.get("billing_address")
		)
		return save_quotation_address(quotation, address)
	else:
		quotation = get_cart_quotation()
	with checkout_write_lock(quotation):
		return save_quotation_address(quotation, address, guarded=True)


# Gateway return page for guests too: validate_reference_owner ties the reference to the caller's cart.
@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep: guest-whitelisted-method
@rate_limit(limit=100, seconds=60 * 60)
@retry_on_deadlock
def confirm_payment(reference_id: str, payment_mode: str | None = None):
	"""Resolve the outcome of a checkout the shopper has just come back from.

	`reference_id` is a Gateway Payment Request (name or gateway session id), or the Quotation for COD and free orders.
	"""
	return resolve_checkout_payment(reference_id, payment_mode)
