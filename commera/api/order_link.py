import frappe
from frappe.rate_limiter import rate_limit

from commera.orders.access import email_order_link


# Guest lookup: the answer never says whether the order exists, and the link only goes to the order's own email.
@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep: guest-whitelisted-method
@rate_limit(limit=10, seconds=60 * 60)
def send_order_link(order_number: str, email: str) -> str:
	return email_order_link(order_number, email)
