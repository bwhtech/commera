import frappe
from frappe import _
from frappe.utils import cstr

from commera.plugins.hooks import get_plugin_apps


def get_plugin_fieldnames(doctype: str) -> list[str]:
	prefixes = tuple(f"{app}_" for app in get_plugin_apps())
	if not prefixes:
		return []
	return [
		fieldname
		for fieldname in frappe.get_meta(doctype).get_valid_columns()
		if fieldname.startswith(prefixes)
	]


def validate_plugin_fieldnames(doctype: str, fieldnames) -> None:
	if not_plugin_fields := {cstr(fieldname) for fieldname in fieldnames} - set(
		get_plugin_fieldnames(doctype)
	):
		frappe.throw(
			_("{0} is not a field an installed Commera plugin owns on {1}.").format(
				", ".join(sorted(not_plugin_fields)), _(doctype)
			),
			frappe.ValidationError,
		)
