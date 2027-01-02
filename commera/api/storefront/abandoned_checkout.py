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
from commera.checkout.guest import is_guest
from commera.customers.party import get_user_email
from commera.localization import url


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
