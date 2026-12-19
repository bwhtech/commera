import frappe
from frappe import _
from frappe.utils.data import cstr

from commera.sdk.account import get_shopper

__all__ = ["notify_when_in_stock"]

SUBSCRIPTION_DOCTYPE = "OOS Notify Subscription"


def notify_when_in_stock(item_code: str) -> None:
	shopper = get_shopper()
	item_code = get_published_size(item_code)
	subscription = frappe.db.exists(SUBSCRIPTION_DOCTYPE, {"user": shopper, "item": item_code})
	if subscription:
		frappe.db.set_value(SUBSCRIPTION_DOCTYPE, subscription, "notified", 0)
		return
	frappe.get_doc({"doctype": SUBSCRIPTION_DOCTYPE, "user": shopper, "item": item_code}).insert(
		ignore_permissions=True
	)


def get_published_size(item_code: str) -> str:
	item_code = cstr(item_code)
	if not frappe.get_all(
		"Style Attribute Variant",
		filters=[["is_published", "=", 1], ["Color Size Item", "item_code", "=", item_code]],
		limit=1,
	):
		frappe.throw(_("Product {0} not found").format(item_code), frappe.DoesNotExistError)
	return item_code
