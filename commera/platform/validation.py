"""Shared input-parsing helpers that turn malformed API arguments into ValidationError instead of HTTP 500."""

import frappe
from frappe import _

_TYPE_LABELS = {
	dict: "an object",
	list: "a list",
}


def parse_json_arg(
	value,
	expected_type: type | tuple[type, ...],
	field_label: str,
	*,
	default=None,
	type_error: str | None = None,
):
	"""Parse `value` when passed as a JSON string and verify its shape before business logic runs."""
	if value is None or value == "":
		return (
			default if default is not None else (expected_type() if isinstance(expected_type, type) else None)
		)
	if isinstance(value, str):
		try:
			value = frappe.parse_json(value)
		except (ValueError, TypeError):
			frappe.throw(
				_("{0} must be valid JSON.").format(field_label),
				frappe.ValidationError,
			)
	if not isinstance(value, expected_type):
		if type_error:
			frappe.throw(type_error, frappe.ValidationError)
		expected = _TYPE_LABELS.get(expected_type, "valid JSON")
		frappe.throw(
			_("{0} must be {1}.").format(field_label, _(expected)),
			frappe.ValidationError,
		)
	return value
