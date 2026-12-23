"""Frappe develop's automation helpers, which Frappe v16 lacks. Drop once v16 has them."""

import frappe
from frappe import _


def render_flow_template(template, values, rule):
	"""Render a flow's template, with only plain data unless the flow is trusted."""
	from frappe.utils.jinja import _get_jenv
	from jinja2 import TemplateError

	if is_trusted_flow(rule):
		return frappe.render_template(template, values)  # nosemgrep
	try:
		values = {"frappe": {"utils": plain_utils()}, **plain_values(values, rule)}
		return _get_jenv().overlay(loader=None).from_string(template).render(values)
	except (TemplateError, TypeError) as e:
		frappe.throw(str(e), title=_("Template Error"))


UNSAFE_PLAIN_UTILS = (
	"get_user_info_for_avatar",
	"image_to_base64",
	"pdf_to_base64",
	"get_thumbnail_base64_for_image",
	"get_image_thumbnail_uri",
	"evaluate_filters",
	"map_trackers",
	"parse_and_map_trackers_from_url",
	"add_trackers_to_url",
)


def plain_utils() -> dict:
	from frappe.utils.safe_exec import SAFE_DATA_UTILS

	return frappe._dict({k: v for k, v in SAFE_DATA_UTILS.items() if k not in UNSAFE_PLAIN_UTILS})


def is_trusted_flow(rule) -> bool:
	"""The `frappe` helpers and document methods skip permission checks, so templates and
	conditions get them only in a flow a System Manager both created and last saved."""
	return bool(rule and rule.get("owner") and rule.get("modified_by")) and (
		is_trusted_author(rule.owner) and is_trusted_author(rule.modified_by)
	)


def untrusted_author(rule) -> str:
	"""The user an untrusted flow acts as: whichever of its editors is not a System Manager."""
	for user in (rule.get("modified_by"), rule.get("owner")) if rule else ():
		if user and not is_trusted_author(user):
			return user
	return "Guest"


def is_trusted_author(user: str | None = None) -> bool:
	return "System Manager" in frappe.get_roles(user)


def has_role_permission(doctype: str, ptype: str, user: str | None = None) -> bool:
	"""Role permission only: a document shared with the user must not count for the doctype."""
	from frappe.permissions import get_role_permissions

	# as the owner, so a permission granted only "if owner" counts
	perms = get_role_permissions(frappe.get_meta(doctype), user=user, is_owner=True)
	return bool(perms.get(ptype) or perms.get("if_owner", {}).get(ptype))


def readable_permlevels(doctype: str, user: str) -> tuple[set[int], set[int]]:
	"""Permlevels `user`'s roles may read on `doctype`, and those they may see unmasked."""
	meta = frappe.get_meta(doctype)
	return set(meta.get_permlevel_access("read", user=user)), set(
		meta.get_permlevel_access("mask", user=user)
	)


def plain_values(values: dict, rule) -> dict:
	"""Documents become the fields the flow's author may read, with no methods to call."""
	author = untrusted_author(rule)
	return {
		key: _plain_context(value, author) if key == "context" else _plain_doc(value, author)
		for key, value in values.items()
	}


def _plain_context(context, author):
	keys = ("payload", "event", "steps", "records", "branches", "run")
	return frappe._dict({key: _plain_doc((context or {}).get(key), author) for key in keys})


def _plain_doc(value, author):
	from frappe.model import optional_fields
	from frappe.model.document import Document

	if not isinstance(value, Document):
		return value
	read, unmasked = readable_permlevels(value.doctype, author)
	data = value.as_dict()
	# as_dict leaves these columns out, and a flow may filter on them
	data.update({column: value.get(column) for column in optional_fields if column not in data})
	_keep_readable(data, value.meta, read, unmasked)
	for table in value.meta.get_table_fields():
		for row in data.get(table.fieldname) or []:
			_keep_readable(row, frappe.get_meta(table.options), read, unmasked)
	return PlainDoc(data)


class PlainDoc:
	"""A document's readable fields, with nothing to call but what a SafeDoc offers. Not a
	dict, so a field named like a dict method reads as the field: `doc.items` is the table."""

	def __init__(self, data: dict, parent_doc=None):
		self.parent_doc = parent_doc
		self._data = {key: self._rows(value) for key, value in data.items()}

	def _rows(self, value):
		if not isinstance(value, list):
			return value
		return [PlainDoc(row, self) if isinstance(row, dict) else row for row in value]

	def __getattr__(self, name):
		if name.startswith("_"):
			raise AttributeError(name)
		return self._data.get(name)

	def __getitem__(self, key):
		return self._data[key]

	def __contains__(self, key):
		return key in self._data

	def __iter__(self):
		return iter(self._data)

	def __repr__(self):
		return repr(self.as_dict())

	def get(self, key, default=None):
		return self._data.get(key, default)

	def as_dict(self) -> dict:
		return {
			key: [row.as_dict() if isinstance(row, PlainDoc) else row for row in value]
			if isinstance(value, list)
			else value
			for key, value in self._data.items()
		}

	__json__ = as_dict

	@property
	def meta(self):
		from frappe.utils.safe_exec import SafeDoc

		return SafeDoc.meta.fget(self)

	def get_formatted(self, fieldname, doc=None, *args, **kwargs):
		from frappe.utils.safe_exec import SafeDoc

		doc = doc or self.parent_doc
		if isinstance(doc, PlainDoc):
			doc = SafeDoc(doc.as_dict())
		# the formatter changes rows in place, which needs dicts
		return SafeDoc(self.as_dict()).get_formatted(fieldname, doc, *args, **kwargs)


def _keep_readable(data, meta, read, unmasked):
	from frappe.model.utils.mask import mask_field_value

	for df in meta.fields:
		if df.permlevel and df.permlevel not in read:
			data.pop(df.fieldname, None)
		elif df.get("mask") and df.permlevel not in unmasked:
			data[df.fieldname] = mask_field_value(df, data.get(df.fieldname))
