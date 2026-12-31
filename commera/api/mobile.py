import frappe
from frappe.rate_limiter import rate_limit

from commera.platform.phone_app import get_oauth_client_name
from commera.storefront.access import get_store_name


# nosemgrep: guest-whitelisted-method
@frappe.whitelist(allow_guest=True, methods=["GET"])
@rate_limit(limit=60, seconds=60, ip_based=True)
def get_client_id() -> dict:
	return {
		"client_id": get_oauth_client_name(),
		"store_name": get_store_name(),
	}
