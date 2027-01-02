import frappe

from commera.events.push import DEVICE_DOCTYPE, can_notify


def execute():
	"""A phone of someone whose access ended would start to ring again once they get it back."""
	users = frappe.get_all(DEVICE_DOCTYPE, pluck="user", distinct=True)
	if without_access := [user for user in users if not can_notify(user)]:
		frappe.db.delete(DEVICE_DOCTYPE, {"user": ["in", without_access]})
