import frappe
from frappe.utils import flt, get_url

from commera.catalog.stock import get_available_stocks
from commera.emails.notifications import (
	get_back_in_stock_context,
	is_customer_email_enabled,
	send_customer_email,
)
from commera.localization import StorefrontLanguages
from commera.platform.store_config import get_ecommerce_warehouse
from commera.platform.transaction_batch import get_transaction_batch

RESTOCK_VOUCHER_TYPES = ("Stock Entry", "Purchase Receipt", "Stock Reconciliation")
RESTOCKED_ITEMS_FLAG = "commera_restocked_items"


def send_product_back_in_stock_email(doc, method):
	if doc.is_cancelled or doc.voucher_type not in RESTOCK_VOUCHER_TYPES or not adds_stock(doc):
		return
	if doc.warehouse != get_ecommerce_warehouse():
		return
	get_transaction_batch(RESTOCKED_ITEMS_FLAG, set, enqueue_restocked_items).add(doc.item_code)


def adds_stock(entry) -> bool:
	# ERPNext inserts a reconciliation entry with no actual_qty and the counted stock as its balance.
	if entry.voucher_type == "Stock Reconciliation" and entry.get("qty_after_transaction") is not None:
		return flt(entry.qty_after_transaction) > 0
	return flt(entry.actual_qty) > 0


def enqueue_restocked_items():
	# One job for the whole transaction: a voucher writes one ledger entry for each of its rows.
	item_codes = frappe.local.flags.pop(RESTOCKED_ITEMS_FLAG, None)
	if item_codes:
		frappe.enqueue(notify_restocked_items, item_codes=sorted(item_codes))


def notify_restocked_items(item_codes: list[str]):
	for item_code in item_codes:
		notify_users_if_item_in_stock(item_code)


def notify_users_if_item_in_stock(item_code):
	if not is_customer_email_enabled("back_in_stock"):
		return
	color_size_item = frappe.get_all(
		"Color Size Item",
		{"item_code": item_code, "parenttype": "Style Attribute Variant"},
		limit=1,
		pluck="parent",
	)
	if not color_size_item:
		return
	style_attribute_variant = frappe.get_cached_doc(
		"Style Attribute Variant",
		color_size_item[0],
		fields=["route", "is_published", "display_name"],
	)
	if not style_attribute_variant.is_published or not is_in_stock(item_code):
		return
	user_subscriptions = frappe.get_all(
		"OOS Notify Subscription",
		filters={"item": item_code, "notified": False},
		pluck="user",
	)
	if not user_subscriptions:
		return

	context = get_back_in_stock_context(item_code, style_attribute_variant)
	subscribers = {
		user.name: user
		for user in frappe.get_all(
			"User",
			filters={"name": ("in", user_subscriptions)},
			fields=["name", "email", "first_name", "language"],
		)
	}
	languages = StorefrontLanguages.load()
	for user in user_subscriptions:
		# Claimed before sending: two stock updates for the same item run this at once, and only the job
		# that flips the flag sends the email.
		if not claim_oos_subscription(item_code, user):
			continue
		subscriber = subscribers.get(user) or frappe._dict()
		language = languages.find(subscriber.language) or languages.default
		try:
			send_customer_email(
				"back_in_stock",
				[subscriber.email or user],
				{
					**context,
					"first_name": subscriber.first_name,
					"product_url": get_url(
						f"/{language.code.lower()}/products/{style_attribute_variant.route}"
					),
				},
				language=subscriber.language,
				now=True,
			)
		except Exception as e:
			set_oos_notified(item_code, user, notified=False)
			frappe.log_error(
				title="Error sending Item in stock email",
				message=e,
				reference_doctype="OOS Notify Subscription",
				reference_name=user,
			)


def is_in_stock(item_code: str) -> bool:
	return bool(
		get_available_stocks([item_code], get_ecommerce_warehouse()).get(item_code, {}).get("in_stock")
	)


def claim_oos_subscription(item_code: str, user: str) -> bool:
	return set_oos_notified(item_code, user, notified=True)


def set_oos_notified(item_code: str, user: str, notified: bool) -> bool:
	subscription = frappe.qb.DocType("OOS Notify Subscription")
	(
		frappe.qb.update(subscription)
		.set(subscription.notified, int(notified))
		.where(
			(subscription.item == item_code)
			& (subscription.user == user)
			& (subscription.notified == int(not notified))
		)
	).run()
	# The update row-locks the subscription until this job commits, so a second job waits, then matches
	# nothing.
	return frappe.db._cursor.rowcount > 0


def delete_notified_oos():
	frappe.db.delete("OOS Notify Subscription", {"notified": True})
