"""Commera's automations on Frappe 16, which lacks the author checks of Frappe 17.

Frappe 17 holds a flow to the permissions of the user who wrote it. Frappe 16 trusts every flow and
runs it as Administrator by default, so there only a System Manager may write one."""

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
	if FRAPPE_CHECKS_FLOW_AUTHORS or frappe.flags.flow_written_by_commera:
		return

	roles = frappe.get_roles()
	if COMMERA_ADMIN not in roles or "System Manager" in roles:
		return

	before = flow.get_doc_before_save()
	if before and get_flow_content(before) == get_flow_content(flow):
		return
	frappe.throw(
		_("Only a System Manager can create or change automations on this version of Frappe."),
		frappe.PermissionError,
	)


def get_flow_content(flow) -> dict:
	content = get_field_values(flow, skip=SWITCH_FIELDS)
	for table in flow.meta.get_table_fields():
		content[table.fieldname] = [get_field_values(row) for row in flow.get(table.fieldname)]
	return content


def get_field_values(doc, skip: tuple[str, ...] = ()) -> dict:
	return {
		field.fieldname: frappe.utils.cstr(doc.get(field.fieldname))
		for field in doc.meta.fields
		if field.fieldname not in skip and field.fieldtype not in frappe.model.table_fields
	}
