"""Frappe 17 holds a flow to its author's permissions. Frappe 16 trusts every flow and runs it as
Administrator by default, so there only a System Manager may write one."""

from collections.abc import Iterator
from contextlib import contextmanager

import frappe
from frappe import _

from commera.roles import COMMERA_ADMIN

try:
	from frappe.automation_engine.actions.base import has_role_permission, render_flow_template

	FRAPPE_CHECKS_FLOW_AUTHORS = True
except ImportError:
	FRAPPE_CHECKS_FLOW_AUTHORS = False

	def has_role_permission(doctype: str, ptype: str, user: str | None = None) -> bool:
		"""Role permission only: a document shared with the user must not count for the doctype."""
		from frappe.permissions import get_role_permissions

		permissions = get_role_permissions(frappe.get_meta(doctype), user=user, is_owner=True)
		return bool(permissions.get(ptype) or permissions.get("if_owner", {}).get(ptype))

	def render_flow_template(template: str, values: dict, rule) -> str:
		# As Frappe 16 renders its own actions. check_flow_author keeps other authors out.
		return frappe.render_template(template, values)  # nosemgrep


# Turning a flow on or off does not change what it does.
SWITCH_FIELDS = ("enabled", "disabled_reason")


@contextmanager
def flow_written_by_commera() -> Iterator[None]:
	"""Allow a Commera Admin to save a flow whose steps come from Commera's code, not from the request."""
	previous = frappe.flags.flow_written_by_commera
	frappe.flags.flow_written_by_commera = True
	try:
		yield
	finally:
		frappe.flags.flow_written_by_commera = previous


def check_flow_author(flow, method: str | None = None) -> None:
	"""Automation Flow validate hook. Commera gives Commera Admin write access to flows, so on Frappe 16
	it must stop that role from writing one that runs with more rights than the user has."""
	if frappe.flags.flow_written_by_commera or may_write_flows():
		return

	before = flow.get_doc_before_save()
	if before and is_same_flow(before, flow):
		return
	refuse_flow_change()


def check_step_author(step, method: str | None = None) -> None:
	"""Automation Action validate and on_trash hook. A flow's own save never reaches it, but the REST API
	saves a step before its flow, so check_flow_author would find nothing changed."""
	if not may_write_flows():
		refuse_flow_change()


def may_write_flows() -> bool:
	if FRAPPE_CHECKS_FLOW_AUTHORS:
		return True
	roles = frappe.get_roles()
	return COMMERA_ADMIN not in roles or "System Manager" in roles


def refuse_flow_change() -> None:
	frappe.throw(
		_("Only a System Manager can create or change automations on this version of Frappe."),
		frappe.PermissionError,
	)


def is_same_flow(before, flow) -> bool:
	# Frappe fills an empty next run on every save, also when the user only switches the flow.
	skip = SWITCH_FIELDS if before.next_run else (*SWITCH_FIELDS, "next_run")
	return get_flow_content(before, skip) == get_flow_content(flow, skip)


def get_flow_content(flow, skip: tuple[str, ...]) -> dict:
	content = get_field_values(flow, skip)
	for table in flow.meta.get_table_fields():
		content[table.fieldname] = [get_field_values(row) for row in flow.get(table.fieldname)]
	return content


def get_field_values(doc, skip: tuple[str, ...] = ()) -> dict:
	return {
		field.fieldname: frappe.utils.cstr(doc.get(field.fieldname))
		for field in doc.meta.fields
		if field.fieldname not in skip and field.fieldtype not in frappe.model.table_fields
	}
