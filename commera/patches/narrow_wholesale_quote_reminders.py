import frappe
from frappe import _
from frappe.automation_engine.conditions import filter_rows
from frappe.automation_engine.queue import QUEUE, WAITING_STATES
from frappe.automation_engine.registry import clear_automation_cache
from frappe.utils import cint, now

from commera.automation.templates import QUOTE_REMINDER_FILTERS, QUOTE_REMINDER_STEP_KEY

FLOW = "Automation Flow"
STEP = "Automation Action"
RUN = "Automation Run"
OLD_ACTION = "SendStoreEmail"
OLD_ACTIONS = (OLD_ACTION, "SendStoreEmailTemplate")
OLD_BUTTON_LABEL = "Visit store"
OLD_FILTERS = {("status", "=", "Open"), ("order_type", "=", "Sales")}
PLAIN_AUDIENCES = (None, "", "Anyone")


def execute():
	"""The old follow-up emailed ordinary ERP quotations. Upgrade unedited copies, pause edited ones."""
	if not frappe.db.exists("DocType", FLOW):
		return
	names = frappe.get_all(
		STEP,
		{"parenttype": FLOW, "step_key": QUOTE_REMINDER_STEP_KEY, "action_type": ("in", OLD_ACTIONS)},
		pluck="parent",
		distinct=True,
	)
	for name in names:
		flow = frappe.get_doc(FLOW, name)
		if flow.document_type != "Quotation":
			continue
		if is_unedited(flow):
			upgrade(flow)
		else:
			pause_for_review(flow)
		frappe.clear_document_cache(FLOW, name)
	clear_automation_cache("Quotation")


def is_unedited(flow) -> bool:
	"""Whether only the wait and the wording differ from the template as it shipped."""
	filters = frappe.parse_json(flow.filters) or []
	rows = filter_rows(filters)
	if (
		flow.trigger_type != "Doc Submitted"
		or flow.condition
		or frappe.parse_json(flow.relationships)
		or "or" in filters
		or len(rows) != len(OLD_FILTERS)
		or {tuple(row[-3:]) for row in rows} != OLD_FILTERS
		or [step.step_type for step in flow.actions] != ["Wait", "Action"]
	):
		return False
	if any(is_conditional(step) for step in flow.actions):
		return False
	send = flow.actions[1]
	params = frappe.parse_json(send.params) or {}
	return (
		send.action_type == OLD_ACTION
		and params.get("button_url") == "/"
		and not params.get("recipient_email")
		and params.get("audience") in PLAIN_AUDIENCES
	)


def is_conditional(step) -> bool:
	return bool(
		step.step_condition
		or step.related_condition
		or step.output_alias
		or cint(step.parent_step)
		or (step.target or "trigger") != "trigger"
	)


def upgrade(flow):
	# Direct writes keep the author, which decides the permissions the flow runs with.
	send = flow.actions[1]
	frappe.db.set_value(
		FLOW,
		flow.name,
		{"filters": frappe.as_json(QUOTE_REMINDER_FILTERS), "revalidate_on_run": 1},
		update_modified=False,
	)
	frappe.db.set_value(STEP, send.name, get_new_step(send.params), update_modified=False)
	upgrade_waiting_runs(flow.name)


def get_new_step(old_params) -> dict:
	old = frappe.parse_json(old_params) or {}
	params = {field: old.get(field) for field in ("subject", "heading", "message") if old.get(field)}
	if old.get("button_label") not in (None, "", OLD_BUTTON_LABEL):
		params["button_label"] = old["button_label"]
	return {"action_type": "SendQuoteReminder", "params": frappe.as_json(params)}


def upgrade_waiting_runs(flow_name: str):
	"""A waiting run finishes from the steps it started with, so those need the new step too."""
	for row in get_waiting_rows(flow_name):
		if not row.resume_run:
			continue
		steps = frappe.parse_json(frappe.db.get_value(RUN, row.resume_run, "actions_snapshot")) or []
		for step in steps:
			if step.get("step_key") == QUOTE_REMINDER_STEP_KEY and step.get("action_type") == OLD_ACTION:
				step.update(get_new_step(step.get("params")))
		frappe.db.set_value(
			RUN, row.resume_run, "actions_snapshot", frappe.as_json(steps), update_modified=False
		)


def pause_for_review(flow):
	reason = _(
		"Paused for review: this quote follow-up could email buyers about ordinary, expired or ordered "
		"quotations. Create a new one from the B2B quote follow-up template and leave this copy off."
	)
	frappe.db.set_value(FLOW, flow.name, {"enabled": 0, "disabled_reason": reason}, update_modified=False)
	# The engine finishes waiting runs of a disabled flow, so stop those as well.
	for row in get_waiting_rows(flow.name):
		frappe.db.set_value(QUEUE, row.name, "status", "Skipped", update_modified=False)
		if row.resume_run:
			frappe.db.set_value(
				RUN,
				row.resume_run,
				{"status": "Skipped", "error_summary": reason, "ended_at": now()},
				update_modified=False,
			)


def get_waiting_rows(flow_name: str) -> list[dict]:
	return frappe.get_all(
		QUEUE, {"automation": flow_name, "status": ("in", WAITING_STATES)}, ["name", "resume_run"]
	)
