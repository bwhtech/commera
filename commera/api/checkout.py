from urllib.parse import urlencode

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit
from frappe.utils.data import cstr

from commera.abandoned_checkout.recovery import (
	restore_checkout_cart,
	unsubscribe_recovery_email,
	verify_unsubscribe_token,
)
from commera.abandoned_checkout.tracker import record_checkout_activity
from commera.checkout.charges import clear_delivery_option, set_charges
from commera.checkout.guest import is_guest
from commera.checkout.quotation import get_cart_quotation
from commera.checkout.state import (
	cart_write_lock,
	get_current_cart_payment_requests,
	get_open_gateway_payment_request,
	save_cart_quotation,
)
from commera.customers.party import get_user_email
from commera.localization import url
from commera.localization.cart_currency import get_cart_delivery_configuration


# Guest checkout: refuses any caller without a guest cart cookie, and is rate limited.
@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep: guest-whitelisted-method
@rate_limit(limit=100, seconds=60 * 60)
def apply_shipping_rule():
	cart_quotation = get_cart_quotation()
	with cart_write_lock(cart_quotation):
		# Loading checkout in a second tab must not rewrite the cart a shopper is paying for in the first.
		if not cart_quotation.is_new() and (
			cart_quotation.docstatus != 0
			or get_open_gateway_payment_request(cart_quotation.name)
			or get_current_cart_payment_requests(cart_quotation.name)
		):
			return get_cart_delivery_configuration(cart_quotation)

		# Checkout opens with no delivery option chosen, so the cart must not keep billing the last one.
		clear_delivery_option(cart_quotation)
		set_charges(cart_quotation)
		save_cart_quotation(cart_quotation)
	if not is_guest():
		record_checkout_activity(email=get_user_email(frappe.session.user), quotation=cart_quotation)
	return get_cart_delivery_configuration(cart_quotation)


# Guest checkout captures email on blur so an abandoned checkout can be recovered later.
@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep: guest-whitelisted-method
@rate_limit(limit=120, seconds=60 * 60)
def capture_checkout_email(email: str | None = None, customer_name: str | None = None) -> dict:
	resolved_email = cstr(email).strip() if is_guest() else get_user_email(frappe.session.user)
	recorded = record_checkout_activity(email=resolved_email, customer_name=customer_name)
	return {"recorded": bool(recorded)}


# Recovery email CTA hands its token to this POST so link scanners never mutate cart state.
@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep: guest-whitelisted-method
@rate_limit(limit=60, seconds=60)
def restore_abandoned_checkout(token: str):
	forwarded = {
		key: cstr(value) for key, value in frappe.form_dict.items() if key.startswith("utm_") and value
	}
	location = restore_checkout_cart(cstr(token), forwarded)
	frappe.local.response["type"] = "redirect"
	frappe.local.response["location"] = location


# Unsubscribe form verifies an HMAC-signed token before recording an opt-out.
@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep: guest-whitelisted-method
@rate_limit(limit=60, seconds=60)
def confirm_abandoned_checkout_unsubscribe(email: str, token: str):
	normalized = cstr(email).strip().lower()
	if not verify_unsubscribe_token(normalized, cstr(token)):
		frappe.throw(_("This unsubscribe link is invalid or has expired."), frappe.PermissionError)
	unsubscribe_recovery_email(normalized)
	query = urlencode({"email": normalized, "token": cstr(token).strip(), "done": 1})
	frappe.local.response["type"] = "redirect"
	frappe.local.response["location"] = f"{url('/abandoned-checkout-unsubscribe')}?{query}"
