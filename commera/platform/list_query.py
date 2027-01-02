# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import operator

import frappe
from frappe import _
from frappe.query_builder.functions import Cast_
from frappe.utils.data import add_days, cstr, flt, get_timespan_date_range, getdate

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


def get_readable_criterion(doctype: str, name_term):
	"""The rows whose `name_term` is a `doctype` record the session user may read, User Permissions included."""
	return name_term.isin(frappe.qb.get_query(doctype, fields=["name"], ignore_permissions=False))


TERM_COMPARISONS = {
	"=": operator.eq,
	"!=": operator.ne,
	"<": operator.lt,
	">": operator.gt,
	"<=": operator.le,
	">=": operator.ge,
}


def get_condition_values(value) -> list:
	"""An `in` or `not in` value as a list, whether the control sent a list, JSON or commas."""
	if isinstance(value, list | tuple):
		return list(value)
	text = cstr(value).strip()
	if text.startswith("["):
		return list(frappe.parse_json(text))
	return [part.strip() for part in text.split(",") if part.strip()]


def get_condition_bounds(operator_name: str, value) -> tuple:
	"""The two ends of a `between` or `timespan` row, both inclusive."""
	if operator_name == "timespan":
		return get_timespan_date_range(cstr(value))
	bounds = get_condition_values(value)
	if len(bounds) != 2:
		frappe.throw(_("Choose where the range starts and ends."))
	return bounds[0], bounds[1]


def build_number_condition(term, operator_name: str, value):
	"""One Filter control row on a numeric column or expression, as a criterion."""
	if operator_name == "is":
		return term.isnotnull() if value == "set" else term.isnull()
	if operator_name in ("like", "not like"):
		pattern = cstr(value)
		if "%" not in pattern:
			pattern = f"%{pattern}%"
		as_text = Cast_(term, "varchar")
		return as_text.like(pattern) if operator_name == "like" else as_text.not_like(pattern)
	if operator_name in TERM_COMPARISONS:
		return TERM_COMPARISONS[operator_name](term, flt(value))
	if operator_name == "between":
		low, high = get_condition_bounds(operator_name, value)
		return (term >= flt(low)) & (term <= flt(high))
	if operator_name in ("in", "not in"):
		values = [flt(item) for item in get_condition_values(value)]
		if not values:
			frappe.throw(_("Choose at least one value."))
		return term.isin(values) if operator_name == "in" else term.notin(values)
	frappe.throw(_("Cannot filter a number with {0}.").format(operator_name))


def build_day_condition(term, operator_name: str, value):
	"""One Filter control row on a date or datetime column: a day runs from its midnight to the next."""
	if operator_name == "is":
		return term.isnotnull() if value == "set" else term.isnull()
	if operator_name in ("between", "timespan"):
		low, high = get_condition_bounds(operator_name, value)
		return (term >= getdate(low)) & (term < add_days(getdate(high), 1))
	if operator_name not in TERM_COMPARISONS:
		frappe.throw(_("Cannot filter a date with {0}.").format(operator_name))
	day, next_day = getdate(value), add_days(getdate(value), 1)
	on_the_day = (term >= day) & (term < next_day)
	return {
		"=": on_the_day,
		"!=": on_the_day.negate(),
		"<": term < day,
		">": term >= next_day,
		"<=": term < next_day,
		">=": term >= day,
	}[operator_name]


def matches_condition(actual, operator_name: str, value, cast=cstr) -> bool:
	"""One Filter control row checked in Python, for lists built after the query."""
	if operator_name == "is":
		return (actual not in (None, "")) == (value == "set")
	if actual in (None, ""):
		return operator_name in ("!=", "not in", "not like")
	if operator_name in ("like", "not like"):
		needle = cstr(value).strip("%").lower()
		found = needle in cstr(actual).lower()
		return found == (operator_name == "like")
	if operator_name in ("in", "not in"):
		found = cast(actual) in {cast(item) for item in get_condition_values(value)}
		return found == (operator_name == "in")
	if operator_name in ("between", "timespan"):
		low, high = get_condition_bounds(operator_name, value)
		cast = getdate if operator_name == "timespan" else cast
		return cast(low) <= cast(actual) <= cast(high)
	if operator_name in TERM_COMPARISONS:
		return TERM_COMPARISONS[operator_name](cast(actual), cast(value))
	frappe.throw(_("Cannot filter with {0}.").format(operator_name))
