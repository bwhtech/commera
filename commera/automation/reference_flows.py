"""Seeded Automation Flows shipped by Commera."""

import frappe
from frappe import _
from frappe.utils import cint

from commera.abandoned_checkout.recovery import (
	AUDIENCE_SUBSCRIBERS,
	VALID_AUDIENCES,
)
from commera.abandoned_checkout.tracker import ABANDONED_CHECKOUT_DOCTYPE
from commera.automation.compat import flow_written_by_commera

ABANDONED_CHECKOUT_FLOW_TITLE = "Abandoned checkout recovery"
ABANDONED_CHECKOUT_EVENT = "commera.checkout_abandoned"
ORDER_PLACED_EVENT = "commera.order_placed"
DEFAULT_DELAY_HOURS = 10
ALLOWED_DELAY_HOURS = (1, 6, 10, 24)
WAIT_STEP_KEY = "wait_for_order"
IF_STEP_KEY = "wait_for_order_outcome"
SEND_STEP_KEY = "send_recovery_email"
# Matches @framework/ui AutomationBuilder's EVENT_MATCHED so WaitForEvent collapses cleanly on the canvas.
EVENT_MATCHED_CONDITION = 'context.get("event", {}).get("outcome") == "Matched"'
LEGACY_TIMED_OUT_CONDITION = (
	'context.get("event", {}).get("outcome") == "Timed Out" and doc.status == "Abandoned"'
)


def build_abandoned_checkout_flow(
	*,
	enabled: int = 0,
	delay_hours: int = DEFAULT_DELAY_HOURS,
	audience: str = AUDIENCE_SUBSCRIBERS,
) -> dict:
	return {
		"doctype": "Automation Flow",
		"title": ABANDONED_CHECKOUT_FLOW_TITLE,
		"document_type": ABANDONED_CHECKOUT_DOCTYPE,
		"enabled": cint(enabled),
		"trigger_type": "Custom Event",
		"custom_event": ABANDONED_CHECKOUT_EVENT,
		"filters": frappe.as_json([["status", "=", "Abandoned"]]),
		"revalidate_on_run": 1,
		"run_as": "Automation User",
		"automation_user": "Administrator",
		"stop_on_error": 1,
		"actions": [
			{
				"idx": 1,
				"step_key": WAIT_STEP_KEY,
				"step_type": "WaitForEvent",
				"target": "trigger",
				"params": frappe.as_json(
					{
						"event_name": ORDER_PLACED_EVENT,
						"correlation_key": "{{ doc.name }}",
						"timeout_value": cint(delay_hours) or DEFAULT_DELAY_HOURS,
						"timeout_unit": "Hours",
					}
				),
			},
			{
				"idx": 2,
				"step_key": IF_STEP_KEY,
				"step_type": "If",
				"target": "trigger",
				"step_condition": EVENT_MATCHED_CONDITION,
			},
			{
				"idx": 3,
				"step_key": SEND_STEP_KEY,
				"step_type": "Action",
				"action_type": "SendAbandonedCheckoutEmail",
				"target": "trigger",
				"parent_step": 2,
				"branch": "Else",
				"params": frappe.as_json({"audience": audience}),
			},
		],
	}


def find_abandoned_checkout_flow_name() -> str | None:
	if not frappe.db.exists("DocType", "Automation Flow"):
		return None
	if name := frappe.db.get_value(
		"Automation Flow",
		{
			"title": ABANDONED_CHECKOUT_FLOW_TITLE,
			"document_type": ABANDONED_CHECKOUT_DOCTYPE,
		},
		"name",
	):
		return name
	return frappe.db.get_value(
		"Automation Flow",
		{
			"trigger_type": "Custom Event",
			"custom_event": ABANDONED_CHECKOUT_EVENT,
			"document_type": ABANDONED_CHECKOUT_DOCTYPE,
		},
		"name",
		order_by="creation asc",
	)


def ensure_abandoned_checkout_flow() -> str | None:
	"""Create the default disabled abandoned checkout Automation Flow once on install/migrate."""
	if not frappe.db.exists("DocType", "Automation Flow"):
		return None
	if existing := find_abandoned_checkout_flow_name():
		normalize_legacy_outcome_branch(existing)
		return existing
	# Seeded on install/migrate before any merchant user interacts with Automation Flow.
	with flow_written_by_commera():
		return frappe.get_doc(build_abandoned_checkout_flow()).insert(ignore_permissions=True).name


def normalize_legacy_outcome_branch(flow_name: str) -> None:
	"""Upgrade untouched Part A flows so WaitForEvent collapses cleanly in AutomationBuilder."""
	flow = frappe.get_doc("Automation Flow", flow_name)
	if not is_standard_recovery_flow(flow):
		return
	_, if_row, send_row = flow.actions
	if if_row.step_condition != LEGACY_TIMED_OUT_CONDITION or send_row.branch != "If":
		return
	if_row.step_condition = EVENT_MATCHED_CONDITION
	send_row.branch = "Else"
	with flow_written_by_commera():
		flow.save(ignore_permissions=True)


def get_abandoned_checkout_flow_config() -> dict:
	flow_name = find_abandoned_checkout_flow_name()
	if not flow_name:
		return {
			"flow_name": None,
			"enabled": False,
			"delay_hours": DEFAULT_DELAY_HOURS,
			"audience": AUDIENCE_SUBSCRIBERS,
			"is_customized": False,
			"disabled_reason": None,
		}
	flow = frappe.get_doc("Automation Flow", flow_name)
	is_customized = not is_standard_recovery_flow(flow)
	delay_hours, audience = extract_standard_params(flow)
	return {
		"flow_name": flow.name,
		"enabled": bool(flow.enabled),
		"delay_hours": delay_hours,
		"audience": audience,
		"is_customized": is_customized,
		"disabled_reason": flow.disabled_reason or None,
	}


def update_abandoned_checkout_flow_config(
	*,
	enabled: bool | None = None,
	delay_hours: int | None = None,
	audience: str | None = None,
) -> dict:
	flow_name = find_abandoned_checkout_flow_name() or ensure_abandoned_checkout_flow()
	flow = frappe.get_doc("Automation Flow", flow_name)
	standard = is_standard_recovery_flow(flow)

	if enabled is not None:
		flow.enabled = cint(enabled)
		if flow.enabled:
			flow.disabled_reason = None

	if delay_hours is not None:
		hours = cint(delay_hours)
		if hours not in ALLOWED_DELAY_HOURS:
			frappe.throw(_("Choose a recovery delay of 1, 6, 10, or 24 hours."))
		if not standard:
			frappe.throw(
				_("This automation flow was customized. Edit its delay directly in Automation Flow.")
			)
		wait_row = get_wait_step(flow)
		params = frappe.parse_json(wait_row.params) or {}
		params["timeout_value"] = hours
		params["timeout_unit"] = "Hours"
		wait_row.params = frappe.as_json(params)

	if audience is not None:
		if audience not in VALID_AUDIENCES:
			frappe.throw(_("Choose Email Subscribers or Anyone."))
		if not standard:
			frappe.throw(
				_("This automation flow was customized. Edit its audience directly in Automation Flow.")
			)
		send_row = get_send_step(flow)
		params = frappe.parse_json(send_row.params) or {}
		params["audience"] = audience
		send_row.params = frappe.as_json(params)

	with flow_written_by_commera():
		flow.save()
	return get_abandoned_checkout_flow_config()


def is_standard_recovery_flow(flow) -> bool:
	if (
		flow.document_type != ABANDONED_CHECKOUT_DOCTYPE
		or flow.trigger_type != "Custom Event"
		or flow.custom_event != ABANDONED_CHECKOUT_EVENT
		or len(flow.actions) != 3
	):
		return False
	wait_row, if_row, send_row = flow.actions
	wait_params = frappe.parse_json(wait_row.params) if wait_row.params else {}
	return (
		wait_row.step_type == "WaitForEvent"
		and wait_params.get("event_name") == ORDER_PLACED_EVENT
		and wait_params.get("timeout_unit") == "Hours"
		and if_row.step_type == "If"
		and send_row.step_type == "Action"
		and send_row.action_type == "SendAbandonedCheckoutEmail"
	)


def extract_standard_params(flow) -> tuple[int, str]:
	delay_hours = DEFAULT_DELAY_HOURS
	audience = AUDIENCE_SUBSCRIBERS
	if wait_row := get_wait_step(flow):
		params = frappe.parse_json(wait_row.params) if wait_row.params else {}
		if params.get("timeout_unit") == "Hours" and cint(params.get("timeout_value")) in ALLOWED_DELAY_HOURS:
			delay_hours = cint(params["timeout_value"])
	if send_row := get_send_step(flow):
		params = frappe.parse_json(send_row.params) if send_row.params else {}
		if params.get("audience") in VALID_AUDIENCES:
			audience = params["audience"]
	return delay_hours, audience


def get_wait_step(flow):
	return next((row for row in flow.actions if row.step_type == "WaitForEvent"), None)


def get_send_step(flow):
	return next(
		(
			row
			for row in flow.actions
			if row.step_type == "Action" and row.action_type == "SendAbandonedCheckoutEmail"
		),
		None,
	)


def sync_abandoned_checkout_email_on_flow_update(doc, method=None):
	"""Keep Commera Settings' abandoned_checkout email toggle aligned when the flow is edited directly."""
	if doc.document_type != ABANDONED_CHECKOUT_DOCTYPE:
		return
	if doc.name != find_abandoned_checkout_flow_name():
		return
	row = frappe.db.get_value(
		"Commera Email",
		{"parent": "Commera Settings", "parenttype": "Commera Settings", "email": "abandoned_checkout"},
		["name", "enabled"],
		as_dict=True,
	)
	if not row or cint(row.enabled) == cint(doc.enabled):
		return
	frappe.db.set_value("Commera Email", row.name, "enabled", cint(doc.enabled), update_modified=False)
	frappe.clear_document_cache("Commera Settings", "Commera Settings")
