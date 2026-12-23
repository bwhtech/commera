import frappe
from frappe.rate_limiter import rate_limit

from commera.mobile_oauth import get_oauth_client_name
from commera.push import DEVICE_DOCTYPE
from commera.roles import has_app_permission
from commera.storefront_access import get_store_name


# nosemgrep: guest-whitelisted-method
@frappe.whitelist(allow_guest=True, methods=["GET"])
@rate_limit(limit=60, seconds=60, ip_based=True)
def get_client_id() -> dict:
	return {
		"client_id": get_oauth_client_name(),
		"store_name": get_store_name(),
	}


@frappe.whitelist(methods=["POST"])
def register_device_token(token: str, platform: str, preferences: dict | None = None) -> dict:
	"""Called by the app on every launch, so a phone always belongs to whoever is signed in on it."""
	if not has_app_permission():
		raise frappe.PermissionError
	name = frappe.db.exists(DEVICE_DOCTYPE, {"token": token})
	device = frappe.get_doc(DEVICE_DOCTYPE, name) if name else frappe.new_doc(DEVICE_DOCTYPE, token=token)
	device.update({"user": frappe.session.user, "platform": platform})
	for preference in ("new_orders", "low_stock"):
		device.set(preference, int((preferences or {}).get(preference, True)))
	device.save(ignore_permissions=True)
	# Commera Cloud adds this same site to every notification, so the app knows which store it is for.
	site = frappe.get_single("Commera Cloud Settings").site
	return {"token": token, "platform": platform, "site": site}


@frappe.whitelist(methods=["POST"])
def unregister_device_token(token: str) -> dict:
	frappe.db.delete(DEVICE_DOCTYPE, {"token": token, "user": frappe.session.user})
	return {"token": token}
