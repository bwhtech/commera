import frappe
import requests
from frappe import _
from frappe.utils import cint, create_batch, fmt_money, get_url, nowdate
from frappe.utils.data import sha256_hash

from commera.cloud.client import call_cloud
from commera.cloud.urls import PUSH_PATH
from commera.roles import has_app_permission
from commera.sdk.events import CommeraEvent
from commera.storefront_access import get_store_name

HANDLER = "commera.push.send"
DEVICE_DOCTYPE = "Commera Push Device"
LOG_DOCTYPE = "Commera Push Log"
TOKENS_PER_CALL = 100
IMAGE_WIDTH = 640
LOG_STATUSES = {"sent": "Sent", "retry": "Retrying", "dead": "Dead", "failed": "Failed"}


class PushDeliveryError(Exception):
	pass


def has_devices() -> bool:
	return bool(frappe.db.count(DEVICE_DOCTYPE))


def is_cloud_on() -> bool:
	return bool(frappe.get_single("Commera Cloud Settings").site_key_value)


def send(event: CommeraEvent):
	"""Notify every phone that has no Sent log for the event yet, so a retry only reaches the ones that failed."""
	if not is_cloud_on():
		return
	message = get_message(event)
	errors = []
	for devices in create_batch(get_pending_devices(event), TOKENS_PER_CALL):
		for device, result in zip(devices, send_batch(devices, message), strict=True):
			save_result(event, device, result)
			if result["status"] == "retry":
				errors.append(result["error"])
		# A later batch that fails must not roll back the logs of phones already notified.
		# nosemgrep: frappe-manual-commit  # deliveries run in jobs and record each attempt on its own
		frappe.db.commit()
	if errors:
		raise PushDeliveryError("; ".join(dict.fromkeys(errors)))


def schedule_low_stock_check(sales_order: str):
	"""A `commera_order_confirmed` handler: a cash on delivery order takes no stock until it is confirmed."""
	if is_cloud_on() and has_devices():
		frappe.enqueue(fire_low_stock, sales_order=sales_order, enqueue_after_commit=True)


def fire_low_stock(sales_order: str):
	"""Fire stock_low for the order's items that are low or sold out, once a day for each item and state."""
	# Imported here: these modules import this one.
	from commera.catalog.listing import get_low_stock_levels
	from commera.plugin_events import fire_event, get_ecommerce_warehouse
	from commera.utils import get_available_stocks

	item_codes = frappe.get_all(
		"Sales Order Item", filters={"parent": sales_order}, pluck="item_code", distinct=True
	)
	levels = get_low_stock_levels(item_codes)
	for item_code, stock in get_available_stocks(item_codes, get_ecommerce_warehouse()).items():
		if stock["unlimited"] or stock["stock_qty"] > levels[item_code]:
			continue
		state = "low" if stock["in_stock"] else "out"
		fire_event(
			"stock_low",
			"Item",
			item_code,
			data={"available_qty": stock["stock_qty"]},
			key=f"{state}-{nowdate()}-{sha256_hash(item_code)[:20]}",
		)


def get_message(event: CommeraEvent) -> dict:
	data = {"event": event.name}
	if event.reference_doctype == "Sales Order":
		data["sales_order"] = event.reference_name
	return {
		"title": get_title(event).format(get_store_name()),
		"body": get_body(event),
		"tag": event.reference_name,
		"data": data,
		**get_image(event),
	}


def get_image(event: CommeraEvent) -> dict:
	"""The first product's photo, resized because Firebase drops pictures over 1 MB."""
	# Imported here: these modules import this one.
	from commera.sdk.format import image_url, is_resizable
	from commera.utils import get_item_images

	if event.name not in ("order_placed", "order_cancelled"):
		return {}
	item_code = frappe.db.get_value(
		"Sales Order Item", {"parent": event.reference_name}, "item_code", order_by="idx"
	)
	image = get_item_images([item_code]).get(item_code) if item_code else None
	return {"image": get_url(image_url(image, IMAGE_WIDTH))} if is_resizable(image) else {}


def get_title(event: CommeraEvent) -> str:
	if event.name == "stock_low":
		return _("Low stock at {0}") if event.data["available_qty"] > 0 else _("Out of stock at {0}")
	return {
		"order_placed": _("New order at {0}"),
		"order_cancelled": _("Order cancelled at {0}"),
		"order_returned": _("Return received at {0}"),
	}[event.name]


def get_body(event: CommeraEvent) -> str:
	if event.name == "stock_low":
		item_name = frappe.db.get_value("Item", event.reference_name, "item_name")
		return _("{0} left · {1}").format(max(cint(event.data["available_qty"]), 0), item_name)
	return (
		f"{get_order_label(event)} · {fmt_money(event.data['grand_total'], currency=event.data['currency'])}"
	)


def get_order_label(event: CommeraEvent) -> str:
	"""The products of the order, or its number for a return, which can hold only some of them."""
	item_names = frappe.get_all(
		"Sales Order Item", filters={"parent": event.reference_name}, pluck="item_name", order_by="idx"
	)
	if not item_names or event.name == "order_returned":
		return event.reference_name
	if len(item_names) == 1:
		return item_names[0]
	return _("{0} + {1} more").format(item_names[0], len(item_names) - 1)


def get_pending_devices(event: CommeraEvent) -> list:
	notified = frappe.get_all(LOG_DOCTYPE, filters={"event_id": event.id, "status": "Sent"}, pluck="device")
	preference = "low_stock" if event.name == "stock_low" else "new_orders"
	devices = frappe.get_all(DEVICE_DOCTYPE, filters={preference: 1}, fields=["name", "token", "user"])
	return [device for device in devices if device.name not in notified and can_notify(device.user)]


def can_notify(user: str) -> bool:
	return bool(frappe.get_cached_value("User", user, "enabled")) and has_app_permission(user)


def send_batch(devices: list, message: dict) -> list[dict]:
	try:
		response = call_cloud(PUSH_PATH, {"tokens": [device.token for device in devices], **message})
		return get_batch_results(response, len(devices))
	except (requests.RequestException, frappe.ValidationError) as exception:
		error = str(exception)
	except (ValueError, KeyError, TypeError):
		error = "Commera Cloud sent an unexpected push response"
	return [{"status": "retry", "error": error}] * len(devices)


def get_batch_results(response: dict, count: int) -> list[dict]:
	results = response["results"]
	if not isinstance(results, list) or len(results) != count:
		raise ValueError("push results do not match the tokens sent")
	for result in results:
		if result["status"] not in LOG_STATUSES:
			raise ValueError(f"unknown push status {result['status']!r}")
	return results


def save_result(event: CommeraEvent, device, result: dict):
	# Imported here: commera.plugin_events imports this module.
	from commera.plugin_events import RETRY_DELAYS_IN_MINUTES

	key = {"event_id": event.id, "device": device.name}
	name = frappe.db.exists(LOG_DOCTYPE, key)
	log = frappe.get_doc(LOG_DOCTYPE, name) if name else frappe.get_doc({"doctype": LOG_DOCTYPE, **key})
	status = LOG_STATUSES[result["status"]]
	attempts = (log.attempts or 0) + 1
	if status == "Retrying" and attempts > len(RETRY_DELAYS_IN_MINUTES):
		status = "Failed"
	log.update(
		{
			"user": device.user,
			"reference_doctype": event.reference_doctype,
			"reference_name": event.reference_name,
			"status": status,
			"attempts": attempts,
			"error": result.get("error"),
		}
	)
	# A log outlives its order.
	log.flags.ignore_links = True
	log.save(ignore_permissions=True)
	if status == "Dead":
		frappe.db.delete(DEVICE_DOCTYPE, {"name": device.name})
