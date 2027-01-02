"""Records each commerce event with one delivery per handler, in the transaction that caused it."""

import frappe
from frappe.utils import now_datetime

from commera.automation.events import emit_commerce_event
from commera.events.channels import is_wanted
from commera.events.delivery import enqueue_app_deliveries, get_lane, get_lane_event
from commera.orders.snapshot import get_order_snapshot
from commera.plugins.hooks import get_handler_app, get_handlers


def fire_event(
	event: str,
	reference_doctype: str,
	reference_name: str | int,
	data: dict | None = None,
	key: str | None = None,
	repeatable: bool = False,
	order_snapshot: dict | None = None,
):
	handlers = get_event_handlers(event)
	if repeatable:
		key = frappe.generate_hash(length=10)
	event_key = get_event_key(event, reference_doctype, reference_name, key)
	# Checked first because a duplicate insert also msgprints a red "already exists" at whoever triggered it.
	if not repeatable and frappe.db.exists("Commera Event", event_key):
		return

	if reference_doctype == "Sales Order":
		data = {**(order_snapshot or get_order_snapshot(reference_name)), **(data or {})}

	webhook_targets = None
	if webhooks_handler_in(handlers):
		from commera.events.webhooks import HANDLER as WEBHOOK_HANDLER
		from commera.events.webhooks import get_event_targets

		targets = get_event_targets(event)
		if targets:
			webhook_targets = frappe.as_json(targets)
		else:
			handlers = [handler for handler in handlers if handler != WEBHOOK_HANDLER]

	queued_at = now_datetime()
	savepoint = "fire_commera_event"
	frappe.db.savepoint(savepoint)
	try:
		frappe.get_doc(
			{
				"doctype": "Commera Event",
				"event": event,
				"reference_doctype": reference_doctype,
				"reference_name": reference_name,
				"event_key": event_key,
				"data": frappe.as_json(data) if data else None,
				"webhook_targets": webhook_targets,
				"deliveries": [
					{"app": get_handler_app(handler), "handler": handler, "next_retry_at": queued_at}
					for handler in handlers
				],
			}
		).insert(ignore_permissions=True)
	except frappe.DuplicateEntryError:
		frappe.db.rollback(save_point=savepoint)
		frappe.db.release_savepoint(savepoint)
		return
	else:
		frappe.db.release_savepoint(savepoint)

	emit_commerce_event(event, reference_doctype, reference_name, data, event_key=event_key)

	lane_event = get_lane_event(reference_doctype, event)
	for lane in dict.fromkeys(get_lane(handler) for handler in handlers):
		enqueue_app_deliveries(lane, reference_doctype, reference_name, lane_event)


def webhooks_handler_in(handlers: list[str]) -> bool:
	from commera.events.channels import WEBHOOKS

	return WEBHOOKS.handler in handlers


def get_event_handlers(event: str) -> list[str]:
	"""Who to deliver the event to. Without any, a caller can skip the work of building it."""
	return [handler for handler in get_handlers("commera_events", event) if is_wanted(handler, event)]


def get_event_key(event: str, reference_doctype: str, reference_name: str | int, key: str | None) -> str:
	if key is None:
		return f"{reference_name}-{event}"
	if reference_doctype == "Sales Order":
		return f"{reference_name}-{event}-{key}"
	# An item code can be 140 characters on its own, the key's own limit.
	return f"{event}-{key}"


def fire_queued_event(
	event_name: str,
	reference_doctype: str,
	reference_name: str | int,
	data: dict | None = None,
	repeatable: bool = False,
):
	fire_event(event_name, reference_doctype, reference_name, data=data, repeatable=repeatable)
