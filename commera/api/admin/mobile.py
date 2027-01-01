import frappe

from commera.events.push import DEVICE_DOCTYPE
from commera.platform.roles import has_app_permission

MAX_DEVICES_PER_USER = 10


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
	remove_oldest_devices(frappe.session.user)
	# Commera Cloud adds this same site to every notification, so the app knows which store it is for.
	site = frappe.get_single("Commera Cloud Settings").site
	return {"token": token, "platform": platform, "site": site}


def remove_oldest_devices(user: str):
	devices = frappe.get_all(DEVICE_DOCTYPE, filters={"user": user}, order_by="modified desc", pluck="name")
	if oldest_devices := devices[MAX_DEVICES_PER_USER:]:
		frappe.db.delete(DEVICE_DOCTYPE, {"name": ("in", oldest_devices)})


@frappe.whitelist(methods=["POST"])
def unregister_device_token(token: str) -> dict:
	frappe.db.delete(DEVICE_DOCTYPE, {"token": token, "user": frappe.session.user})
	return {"token": token}
