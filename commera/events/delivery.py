"""Runs the deliveries of recorded events in order, one lane per app or channel, with retries."""

from datetime import datetime

import frappe
from frappe import _
from frappe.query_builder import DocType
from frappe.query_builder.functions import Coalesce, Max, Min
from frappe.utils import add_to_date, cint, cstr, now_datetime
from frappe.utils.background_jobs import get_job_status
from pypika.terms import Case
from rq.job import JobStatus

from commera.events.channels import OWN_LANE_HANDLERS, report_given_up
from commera.plugins.hooks import get_handler_app
from commera.sdk import as_plugin_user
from commera.sdk.events import CommeraEvent

RETRY_DELAYS_IN_MINUTES = (1, 5, 30, 120, 360)
# Well past the longest queue timeout, so only a worker that died mid-handler leaves a claim this old.
STALE_CLAIM_MINUTES = 30
LANES_PER_SWEEP = 500


def get_lane_event(reference_doctype: str, event: str) -> str | None:
	return None if reference_doctype == "Sales Order" else event


def get_lane(handler: str) -> str:
	return handler if handler in OWN_LANE_HANDLERS else get_handler_app(handler)


def get_lane_criterion(delivery, lane: str):
	if lane in OWN_LANE_HANDLERS:
		return delivery.handler == lane
	return (delivery.app == lane) & delivery.handler.notin(OWN_LANE_HANDLERS)


def enqueue_app_deliveries(
	lane: str, reference_doctype: str, reference_name: str | int, lane_event: str | None = None
):
	reference_name = cstr(reference_name)
	job_id = f"commera-plugin-events::{lane}::{reference_doctype}::{reference_name}"
	if lane_event:
		job_id = f"{job_id}::{lane_event}"
	# A started job may already be past this event's delivery, so deduplicating against it would drop it.
	lane_job_started = get_job_status(job_id) == JobStatus.STARTED
	frappe.enqueue(
		run_app_deliveries,
		lane=lane,
		reference_doctype=reference_doctype,
		reference_name=reference_name,
		lane_event=lane_event,
		job_id=None if lane_job_started else job_id,
		deduplicate=not lane_job_started,
		enqueue_after_commit=True,
	)


def run_app_deliveries(lane: str, reference_doctype: str, reference_name: str, lane_event: str | None = None):
	app = get_handler_app(lane)
	if app not in frappe.get_installed_apps():
		fail_uninstalled_app_deliveries(app)
		return

	with as_plugin_user(app):
		run_lane(lane, reference_doctype, reference_name, lane_event)


def fail_uninstalled_app_deliveries(app: str):
	delivery = DocType("Commera Event Delivery")
	(
		frappe.qb.update(delivery)
		.set(delivery.status, "Failed")
		.set(delivery.next_retry_at, None)
		.set(delivery.finished_at, now_datetime())
		.where((delivery.app == app) & (delivery.status.isin(["Queued", "Running"])))
	).run()
	# nosemgrep: frappe-manual-commit  # deliveries run in jobs and record each attempt on its own
	frappe.db.commit()


def run_lane(lane: str, reference_doctype: str, reference_name: str, lane_event: str | None = None):
	while delivery := get_next_delivery(lane, reference_doctype, reference_name, lane_event):
		if delivery.status == "Running" or (
			delivery.next_retry_at and delivery.next_retry_at > now_datetime()
		):
			return
		# Lost to another job, which now works through the rest of the lane.
		if not claim_delivery(delivery.name):
			return
		if not run_delivery(delivery):
			return


def claim_delivery(delivery_name: str) -> bool:
	"""Committed before the handler runs: a row lock would not survive the handler's own commit."""
	delivery = DocType("Commera Event Delivery")
	(
		frappe.qb.update(delivery)
		.set(delivery.status, "Running")
		.set(delivery.claimed_at, now_datetime())
		.where((delivery.name == delivery_name) & (delivery.status == "Queued"))
	).run()
	claimed = frappe.db._cursor.rowcount == 1
	# nosemgrep: frappe-manual-commit  # deliveries run in jobs and record each attempt on its own
	frappe.db.commit()
	return claimed


def get_next_delivery(lane: str, reference_doctype: str, reference_name: str, lane_event: str | None = None):
	delivery = DocType("Commera Event Delivery")
	commera_event = DocType("Commera Event")
	query = (
		frappe.qb.from_(delivery)
		.join(commera_event)
		.on(commera_event.name == delivery.parent)
		.select(
			delivery.name,
			delivery.handler,
			delivery.status,
			delivery.attempts,
			delivery.next_retry_at,
			commera_event.name.as_("event_key"),
			commera_event.event,
			commera_event.reference_doctype,
			commera_event.reference_name,
			commera_event.data,
			commera_event.redacted,
			commera_event.creation,
		)
		.where(
			get_lane_criterion(delivery, lane)
			& delivery.status.isin(("Queued", "Running"))
			& (commera_event.reference_doctype == reference_doctype)
			& (commera_event.reference_name == cstr(reference_name))
		)
		.orderby(commera_event.creation)
		.orderby(delivery.idx)
		.limit(1)
	)
	if lane_event:
		query = query.where(commera_event.event == lane_event)
	deliveries = query.run(as_dict=True)
	return deliveries[0] if deliveries else None


def run_delivery(delivery) -> bool:
	if cint(delivery.get("redacted")):
		set_delivery_state(
			delivery.name,
			"Running",
			{"status": "Failed", "finished_at": now_datetime(), "next_retry_at": None},
		)
		# nosemgrep: frappe-manual-commit  # deliveries run in jobs and record each attempt on its own
		frappe.db.commit()
		return False

	try:
		frappe.get_attr(delivery.handler)(get_commera_event(delivery))
	except Exception:
		frappe.db.rollback()
		error_log = frappe.log_error(
			title=f'commera_events["{delivery.event}"] hook failed: {delivery.handler}',
			reference_doctype=delivery.reference_doctype,
			reference_name=delivery.reference_name,
		)
		save_failed_attempt(delivery, error_log.name if error_log else None)
		# nosemgrep: frappe-manual-commit  # deliveries run in jobs and record each attempt on its own
		frappe.db.commit()
		return False

	set_delivery_state(
		delivery.name,
		"Running",
		{
			"status": "Done",
			"attempts": delivery.attempts + 1,
			"finished_at": now_datetime(),
			"next_retry_at": None,
		},
	)
	# Per handler, not a savepoint: a handler may commit on its own, which would release the savepoint.
	# nosemgrep: frappe-manual-commit  # deliveries run in jobs and record each attempt on its own
	frappe.db.commit()
	return True


def get_commera_event(delivery) -> CommeraEvent:
	return CommeraEvent(
		id=delivery.event_key,
		name=delivery.event,
		reference_doctype=delivery.reference_doctype,
		reference_name=delivery.reference_name,
		data=frappe.parse_json(delivery.data) or {},
		created_at=delivery.creation,
	)


def save_failed_attempt(delivery, error_log: str | None) -> bool:
	"""Running -> Queued for the next retry, or -> Failed once the retries run out. False when the row
	was no longer Running: another job (the stale-claim sweep, or the worker itself) already moved it."""
	attempts = delivery.attempts + 1
	values = {"attempts": attempts, "last_error": error_log}
	if next_retry_at := get_next_retry_at(attempts):
		values.update(status="Queued", next_retry_at=next_retry_at)
	else:
		values.update(status="Failed", next_retry_at=None, finished_at=now_datetime())
	moved = set_delivery_state(delivery.name, "Running", values)
	if moved and values["status"] == "Failed":
		report_given_up(delivery.handler, delivery.event_key)
	return moved


def get_next_retry_at(attempts: int) -> datetime | None:
	"""When to try again after this many failed attempts, or None once the retries run out."""
	if attempts > len(RETRY_DELAYS_IN_MINUTES):
		return None
	return add_to_date(now_datetime(), minutes=RETRY_DELAYS_IN_MINUTES[attempts - 1])


def set_delivery_state(delivery_name: str, expected_status: str | tuple, values: dict) -> bool:
	"""Write a delivery's new state only while it is still in the expected one. Each job reads a row, works,
	then writes: without the check, a write based on a stale read undoes another job's transition."""
	expected = (expected_status,) if isinstance(expected_status, str) else expected_status
	delivery = DocType("Commera Event Delivery")
	query = frappe.qb.update(delivery).where(
		(delivery.name == delivery_name) & delivery.status.isin(expected)
	)
	for field, value in values.items():
		query = query.set(delivery[field], value)
	query.run()
	return frappe.db._cursor.rowcount == 1


def run_due_deliveries():
	release_stale_claims()
	for lane in get_due_lanes():
		enqueue_app_deliveries(
			lane.lane, lane.reference_doctype, lane.reference_name, lane.lane_event or None
		)


def release_stale_claims():
	stale_deliveries = frappe.get_all(
		"Commera Event Delivery",
		filters={
			"status": "Running",
			"claimed_at": ["<", add_to_date(now_datetime(), minutes=-STALE_CLAIM_MINUTES)],
		},
		fields=["name", "attempts", "last_error", "handler", "parent as event_key"],
	)
	for stale_delivery in stale_deliveries:
		save_failed_attempt(stale_delivery, stale_delivery.last_error)


def get_due_lanes() -> list:
	"""Only a lane's head ever waits for a retry, so a lane is due once none of its rows waits."""
	delivery = DocType("Commera Event Delivery")
	commera_event = DocType("Commera Event")
	lane_event = Case().when(commera_event.reference_doctype == "Sales Order", "").else_(commera_event.event)
	lane = Case().when(delivery.handler.isin(OWN_LANE_HANDLERS), delivery.handler).else_(delivery.app)
	return (
		frappe.qb.from_(delivery)
		.join(commera_event)
		.on(commera_event.name == delivery.parent)
		.select(
			lane.as_("lane"),
			commera_event.reference_doctype,
			commera_event.reference_name,
			lane_event.as_("lane_event"),
		)
		.where(delivery.status == "Queued")
		.groupby(lane, commera_event.reference_doctype, commera_event.reference_name, lane_event)
		.having(Max(Coalesce(delivery.next_retry_at, commera_event.creation)) <= now_datetime())
		.orderby(Min(commera_event.creation))
		.limit(LANES_PER_SWEEP)
		.run(as_dict=True)
	)


@frappe.whitelist(methods=["POST"])
def retry_delivery(delivery: str):
	frappe.only_for("System Manager")
	failed_delivery = frappe.db.get_value(
		"Commera Event Delivery", delivery, ["parent", "app", "status"], as_dict=True
	)
	if not failed_delivery:
		frappe.throw(_("Delivery {0} not found").format(delivery), frappe.DoesNotExistError)
	if failed_delivery.status != "Failed" or not queue_delivery_now(delivery, from_statuses=("Failed",)):
		frappe.throw(_("Only a failed delivery can be retried."))


def queue_delivery_now(delivery: str, from_statuses: tuple = ("Queued", "Failed")) -> bool:
	"""Run a waiting or failed delivery on its lane's next job. A Running delivery is left to its job, and a
	Done one is never sent again. Returns whether the delivery was queued."""
	parent, handler = frappe.db.get_value("Commera Event Delivery", delivery, ["parent", "handler"])
	if cint(frappe.db.get_value("Commera Event", parent, "redacted")):
		return False
	if not set_delivery_state(
		delivery, from_statuses, {"status": "Queued", "next_retry_at": now_datetime(), "finished_at": None}
	):
		return False
	event, reference_doctype, reference_name = frappe.db.get_value(
		"Commera Event", parent, ["event", "reference_doctype", "reference_name"]
	)
	enqueue_app_deliveries(
		get_lane(handler), reference_doctype, reference_name, get_lane_event(reference_doctype, event)
	)
	return True
