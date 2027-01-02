# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils import cint, cstr

from commera.automation.compat import flow_written_by_commera
from commera.automation.reference_flows import (
	EVENT_MATCHED_CONDITION,
	find_abandoned_checkout_flow_name,
)
from commera.automation.templates import create_flow_from_template, list_automation_templates
from commera.platform.list_query import matches_condition, parse_list_conditions

FLOW_DOCTYPE = "Automation Flow"
RUN_DOCTYPE = "Automation Run"
ACTION_DOCTYPE = "Automation Action"
PAGE_LENGTH = 20
MAX_PAGE_LENGTH = 100

AUTOMATION_DOCTYPES = (
	"Commera Abandoned Checkout",
	"Sales Order",
	"Customer",
	"Product Review",
	"OOS Notify Subscription",
	"Commera Discount",
	"Commera Gift Card",
	"Commera Cart",
	"Commera Collection",
	"Style Attribute Variant",
	"Quotation",
	"Delivery Note",
	"Shipment",
	"Payment Request",
	"Sales Invoice",
	"Item",
)

FLOW_SORT_FIELDS = {
	"modified": "modified",
	"created": "creation",
	"title": "title",
}
FLOW_FILTER_FIELDS = ("document_type", "trigger_type")
FLOW_LIST_FIELDS = (
	"name",
	"title",
	"document_type",
	"trigger_type",
	"custom_event",
	"trigger_field",
	"enabled",
	"disabled_reason",
	"modified",
	"creation",
)


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_automations(
	tab: str = "all",
	search: str | None = None,
	sort_by: str = "modified",
	sort_order: str = "desc",
	conditions: list | str | None = None,
	start: int = 0,
	page_length: int = PAGE_LENGTH,
) -> dict:
	frappe.has_permission(FLOW_DOCTYPE, ptype="read", throw=True)
	if sort_by not in FLOW_SORT_FIELDS:
		frappe.throw(_("Cannot sort by {0}.").format(sort_by))

	parsed_conditions = parse_list_conditions(conditions, FLOW_FILTER_FIELDS)
	all_rows = frappe.get_list(
		FLOW_DOCTYPE,
		fields=list(FLOW_LIST_FIELDS),
		order_by="modified desc, creation desc",
		limit=0,
	)

	tab_counts = count_flow_tabs(all_rows)
	filtered = filter_flows(all_rows, tab=tab, search=search, conditions=parsed_conditions)
	sorted_rows = sort_flows(filtered, sort_by=sort_by, sort_order=sort_order)

	offset = max(cint(start), 0)
	limit = min(max(cint(page_length) or PAGE_LENGTH, 1), MAX_PAGE_LENGTH)
	page_rows = sorted_rows[offset : offset + limit]

	return {
		"automations": enrich_flow_rows(page_rows),
		"total": len(sorted_rows),
		"tab_counts": tab_counts,
	}


@frappe.whitelist(methods=["POST"])
def set_automation_enabled(name: str, enabled: bool | int) -> dict:
	flow = frappe.get_doc(FLOW_DOCTYPE, cstr(name))
	frappe.has_permission(FLOW_DOCTYPE, ptype="write", doc=flow, throw=True)

	target = 1 if cint(enabled) else 0
	flow.enabled = target
	if target:
		flow.disabled_reason = None
	with flow_written_by_commera():
		flow.save()
	return enrich_flow_rows([flow.as_dict()])[0]


@frappe.whitelist(methods=["POST"])
def delete_automation(name: str) -> dict:
	flow = frappe.get_doc(FLOW_DOCTYPE, cstr(name))
	frappe.has_permission(FLOW_DOCTYPE, ptype="delete", doc=flow, throw=True)
	try:
		frappe.delete_doc(FLOW_DOCTYPE, flow.name)
	except frappe.LinkExistsError:
		frappe.throw(
			_("This automation has run history and cannot be deleted. Disable it instead."),
			frappe.LinkExistsError,
		)
	return {"name": flow.name}


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_automation_runs(
	automation: str,
	start: int = 0,
	page_length: int = PAGE_LENGTH,
) -> dict:
	frappe.has_permission(RUN_DOCTYPE, ptype="read", throw=True)
	flow_name = cstr(automation)
	flow = frappe.get_doc(FLOW_DOCTYPE, flow_name)
	frappe.has_permission(FLOW_DOCTYPE, ptype="read", doc=flow, throw=True)

	offset = max(cint(start), 0)
	limit = min(max(cint(page_length) or PAGE_LENGTH, 1), MAX_PAGE_LENGTH)
	filters = {"automation": flow.name}
	runs = frappe.get_list(
		RUN_DOCTYPE,
		filters=filters,
		fields=[
			"name",
			"status",
			"reference_doctype",
			"reference_name",
			"started_at",
			"ended_at",
			"error_summary",
			"creation",
		],
		order_by="creation desc",
		offset=offset,
		limit=limit,
	)
	total_rows = frappe.get_list(
		RUN_DOCTYPE,
		filters=filters,
		fields=[{"COUNT": "name", "as": "total"}],
		limit=1,
	)
	return {
		"automation": flow.name,
		"runs": runs,
		"total": cint(total_rows[0].total) if total_rows else 0,
	}


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_automation_templates() -> dict:
	frappe.has_permission(FLOW_DOCTYPE, ptype="read", throw=True)
	return {"templates": list_automation_templates()}


@frappe.whitelist(methods=["POST"])
def create_automation_from_template(template_id: str) -> dict:
	frappe.has_permission(FLOW_DOCTYPE, ptype="create", throw=True)
	return create_flow_from_template(template_id)


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def search_automation_doctypes(
	doctype: str,
	txt: str,
	searchfield: str,
	start: int,
	page_len: int,
	filters: dict | str | None = None,
) -> list[list[str]]:
	frappe.has_permission(FLOW_DOCTYPE, ptype="read", throw=True)
	filter_dict = frappe.parse_json(filters) if isinstance(filters, str) else (filters or {})
	ptype = "create" if isinstance(filter_dict, dict) and filter_dict.get("ptype") == "create" else "read"
	query = cstr(txt).strip().lower()

	matches = []
	for candidate in AUTOMATION_DOCTYPES:
		if not frappe.db.exists("DocType", candidate):
			continue
		if not frappe.has_permission(candidate, ptype=ptype):
			continue
		if query and query not in candidate.lower() and query not in _(candidate).lower():
			continue
		matches.append([candidate])

	offset = max(cint(start), 0)
	limit = max(cint(page_len) or 20, 1)
	return matches[offset : offset + limit]


def count_flow_tabs(rows: list[dict]) -> dict:
	enabled = sum(1 for row in rows if cint(row.get("enabled")))
	paused = sum(1 for row in rows if not cint(row.get("enabled")) and cstr(row.get("disabled_reason")))
	disabled = sum(1 for row in rows if not cint(row.get("enabled")))
	return {"enabled": enabled, "disabled": disabled, "paused": paused}


def filter_flows(rows: list[dict], *, tab: str, search: str | None, conditions: list) -> list[dict]:
	needle = cstr(search).strip().lower()
	result = []
	for row in rows:
		if not matches_tab(row, tab):
			continue
		if needle and not matches_search(row, needle):
			continue
		if not all(matches_condition(row.get(field), op, val) for field, op, val in conditions):
			continue
		result.append(row)
	return result


def matches_tab(row: dict, tab: str) -> bool:
	enabled = bool(cint(row.get("enabled")))
	if tab == "enabled":
		return enabled
	if tab == "disabled":
		return not enabled
	if tab == "paused":
		return not enabled and bool(cstr(row.get("disabled_reason")))
	return True


def matches_search(row: dict, needle: str) -> bool:
	haystack = " ".join(
		cstr(row.get(field)) for field in ("title", "name", "document_type", "trigger_type", "custom_event")
	).lower()
	return needle in haystack


def sort_flows(rows: list[dict], *, sort_by: str, sort_order: str) -> list[dict]:
	field = FLOW_SORT_FIELDS[sort_by]
	reverse = sort_order != "asc"
	if field == "title":
		return sorted(
			rows, key=lambda row: (cstr(row.get("title")).lower(), cstr(row.get("name"))), reverse=reverse
		)
	return sorted(rows, key=lambda row: (cstr(row.get(field)), cstr(row.get("creation"))), reverse=reverse)


def enrich_flow_rows(rows: list[dict]) -> list[dict]:
	if not rows:
		return []
	names = [row["name"] for row in rows]
	step_counts = get_step_counts(names)
	run_stats = get_run_stats(names)
	default_flow = find_abandoned_checkout_flow_name()

	enriched = []
	for row in rows:
		name = row["name"]
		stats = run_stats.get(name, {})
		enriched.append(
			{
				"name": name,
				"title": row.get("title") or name,
				"document_type": row.get("document_type") or "",
				"trigger_type": row.get("trigger_type") or "",
				"custom_event": row.get("custom_event") or "",
				"trigger_field": row.get("trigger_field") or "",
				"enabled": bool(cint(row.get("enabled"))),
				"disabled_reason": row.get("disabled_reason") or None,
				"modified": row.get("modified"),
				"creation": row.get("creation"),
				"step_count": step_counts.get(name, 0),
				"run_count": stats.get("run_count", 0),
				"failed_count": stats.get("failed_count", 0),
				"last_run_at": stats.get("last_run_at"),
				"last_run_status": stats.get("last_run_status"),
				"is_abandoned_checkout_default": name == default_flow,
			}
		)
	return enriched


def get_step_counts(flow_names: list[str]) -> dict[str, int]:
	# Match AutomationBuilder's collapseOutcomeSteps: exclude only outcome If rows directly after WaitForEvent.
	rows = frappe.get_all(
		ACTION_DOCTYPE,
		filters={"parent": ["in", flow_names]},
		fields=[
			"parent",
			"idx",
			"parent_step",
			"branch",
			"step_type",
			"step_condition",
			"related_condition",
			"target",
			"output_alias",
		],
		order_by="parent asc, idx asc",
		limit=0,
	)
	counts: dict[str, int] = {}
	prev_step_type: dict[tuple[str, int, str], str] = {}
	for row in rows:
		scope = (row.parent, cint(row.parent_step), cstr(row.branch))
		is_folded_outcome = (
			prev_step_type.get(scope) == "WaitForEvent"
			and row.step_type == "If"
			and row.step_condition == EVENT_MATCHED_CONDITION
			and not row.related_condition
			and (not row.target or row.target == "trigger")
			and not row.output_alias
		)
		prev_step_type[scope] = row.step_type or ""
		if not is_folded_outcome:
			counts[row.parent] = counts.get(row.parent, 0) + 1
	return counts


def get_run_stats(flow_names: list[str]) -> dict[str, dict]:
	if not frappe.has_permission(RUN_DOCTYPE, ptype="read"):
		return {}
	# Aggregate via get_list so row-level Run permissions scope counts and latest status in SQL.
	summary_rows = frappe.get_list(
		RUN_DOCTYPE,
		filters={"automation": ["in", flow_names]},
		fields=[
			"automation",
			{"COUNT": "name", "as": "run_count"},
			{"MAX": "creation", "as": "last_run_at"},
		],
		group_by="automation",
		limit=0,
	)
	if not summary_rows:
		return {}
	failed_rows = frappe.get_list(
		RUN_DOCTYPE,
		filters={
			"automation": ["in", [row.automation for row in summary_rows]],
			"status": ["in", ["Failed", "Partially Failed"]],
		},
		fields=["automation", {"COUNT": "name", "as": "failed_count"}],
		group_by="automation",
		limit=0,
	)
	failed_by_flow = {row.automation: cint(row.failed_count) for row in failed_rows}
	stats = {
		row.automation: {
			"run_count": cint(row.run_count),
			"failed_count": failed_by_flow.get(row.automation, 0),
			"last_run_at": row.last_run_at,
			"last_run_status": None,
		}
		for row in summary_rows
	}
	latest_rows = frappe.get_list(
		RUN_DOCTYPE,
		filters={
			"automation": ["in", list(stats)],
			"creation": ["in", [entry["last_run_at"] for entry in stats.values()]],
		},
		fields=["automation", "status", "creation"],
		order_by="creation desc",
		limit=0,
	)
	for row in latest_rows:
		entry = stats.get(row.automation)
		if entry and entry["last_run_status"] is None and row.creation == entry["last_run_at"]:
			entry["last_run_status"] = row.status
	return stats
