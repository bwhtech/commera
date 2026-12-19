# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils.data import cstr

FILTER_OPERATORS = (
	"=",
	"!=",
	"like",
	"not like",
	"in",
	"not in",
	"<",
	">",
	"<=",
	">=",
	"between",
	"timespan",
	"is",
)


def get_list_order_by(sort_fields: dict, sort_by: str, sort_order: str) -> str:
	"""A sortable column and direction as an order_by; `creation` breaks ties so pages never overlap."""
	if sort_by not in sort_fields:
		frappe.throw(_("Cannot sort by {0}.").format(sort_by))
	direction = "asc" if sort_order == "asc" else "desc"
	return f"{sort_fields[sort_by]} {direction}, creation {direction}"


def parse_list_conditions(conditions: list | str | None, allowed_fields: tuple) -> list:
	"""The Filter control's `[field, operator, value]` rows, limited to the fields a screen offers."""
	rows = frappe.parse_json(conditions) if isinstance(conditions, str) else conditions or []
	parsed = []
	for row in rows:
		if not isinstance(row, list | tuple) or len(row) != 3:
			frappe.throw(_("Each filter needs a field, an operator and a value."))
		fieldname, operator, value = row
		# The Filter control sends LIKE and NOT LIKE in capitals.
		operator = cstr(operator).lower()
		if fieldname not in allowed_fields or operator not in FILTER_OPERATORS:
			frappe.throw(_("Cannot filter by {0}.").format(fieldname))
		parsed.append([fieldname, operator, value])
	return parsed
