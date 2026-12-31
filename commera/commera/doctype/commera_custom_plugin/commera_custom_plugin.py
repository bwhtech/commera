# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.model.naming import append_number_if_name_exists

from commera.platform.roles import has_app_permission
from commera.plugins.custom import check_studio_islands
from commera.plugins.places import ICONS
from commera.plugins.studio import get_slug, has_island_build, rebuild_studio_app


class CommeraCustomPlugin(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		enabled: DF.Check
		hidden_pages: DF.JSON | None
		icon: DF.Data | None
		share_with_users: DF.Check
		studio_app: DF.Link
		title: DF.Data
	# end: auto-generated types

	def autoname(self):
		self.name = append_number_if_name_exists(self.doctype, get_slug(self.title))

	def validate(self):
		self.validate_icon()
		self.validate_hidden_pages()
		if self.is_new():
			self.validate_studio_app()

	def after_insert(self):
		self.publish_studio_app_as_island()

	def validate_icon(self):
		if self.icon and self.icon not in ICONS:
			frappe.throw(_("Icon {0} isn't in Commera's icon set.").format(frappe.bold(self.icon)))

	def validate_hidden_pages(self):
		try:
			hidden_pages = frappe.parse_json(self.hidden_pages or "[]")
		except ValueError:
			hidden_pages = None
		if not isinstance(hidden_pages, list) or not all(isinstance(page, str) for page in hidden_pages):
			frappe.throw(_("Hidden Pages must be a list of Studio Page names."))
		if isinstance(self.hidden_pages, list):
			# Frappe 16 refuses to save a list in a JSON field.
			self.hidden_pages = frappe.as_json(self.hidden_pages)

	def validate_studio_app(self):
		check_studio_islands()
		studio_app = frappe.get_doc("Studio App", self.studio_app)
		if not self.flags.ignore_permissions:
			studio_app.check_permission("write")
		if studio_app.is_standard and not studio_app.publish_as_island:
			frappe.throw(
				_(
					"{0} is exported to a Frappe app, so Commera can't change it. Turn on Publish as Island where the app is developed, then link it again."
				).format(frappe.bold(studio_app.app_title)),
				title=_("Exported App"),
			)

	def publish_studio_app_as_island(self):
		"""Only an app built as an island runs inside the dashboard."""
		studio_app = frappe.get_doc("Studio App", self.studio_app)
		if not studio_app.publish_as_island:
			studio_app.publish_as_island = 1
			studio_app.save()
		if studio_app.is_published and not has_island_build(studio_app.name):
			rebuild_studio_app(studio_app.name)


def has_permission(doc, ptype: str, user: str) -> bool:
	"""A plugin puts its builder's code in the session of whoever opens it, so building one takes dashboard access."""
	return has_app_permission(user)


def get_permission_query_conditions(user: str | None = None) -> str:
	return "" if has_app_permission(user) else "1 = 0"


def has_studio_permission(doc, ptype: str, user: str) -> bool:
	"""The same rule for the parts of a linked Studio app: changing its code changes the plugin."""
	return ptype not in ("create", "write", "delete") or has_app_permission(user) or not is_plugin_code(doc)


def validate_studio_change(doc, method: str | None = None):
	"""Frappe lets a share grant what the hook above refuses, so the save checks again."""
	if doc.flags.ignore_permissions or has_app_permission() or not is_plugin_code(doc):
		return
	frappe.throw(
		_(
			"This is part of a Commera plugin, so only someone with access to the store dashboard can change it."
		),
		frappe.PermissionError,
	)


def is_plugin_code(doc) -> bool:
	if doc.doctype == "Studio App":
		return is_linked(doc.name)
	if doc.doctype == "Studio Component" and not doc.studio_app:
		# A component without an app can be on a page of any plugin.
		return bool(frappe.db.count("Commera Custom Plugin"))
	if is_linked(doc.studio_app):
		return True
	# The stored app too, so a part can't be moved out of a plugin.
	return not doc.is_new() and is_linked(doc.get_db_value("studio_app"))


def is_linked(studio_app: str | None) -> bool:
	return bool(studio_app and frappe.db.exists("Commera Custom Plugin", {"studio_app": studio_app}))
