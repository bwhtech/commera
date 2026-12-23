# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import re

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.model.naming import append_number_if_name_exists

from commera.plugins.places import ICONS
from commera.roles import has_app_permission

# ASCII punctuation and spaces only, so a title in another script keeps its letters.
SLUG_SEPARATORS = re.compile(r"[\s!-/:-@\[-`{-~]+")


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
		slug = SLUG_SEPARATORS.sub("-", (self.title or "").lower()).strip("-") or "plugin"
		self.name = append_number_if_name_exists(self.doctype, slug)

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
		hidden_pages = frappe.parse_json(self.hidden_pages or "[]")
		if not isinstance(hidden_pages, list) or not all(isinstance(page, str) for page in hidden_pages):
			frappe.throw(_("Hidden Pages must be a list of Studio Page names."))

	def validate_studio_app(self):
		app_title = frappe.db.get_value(
			"Studio App", {"name": self.studio_app, "is_standard": 1, "publish_as_island": 0}, "app_title"
		)
		if app_title:
			frappe.throw(
				_(
					"{0} is exported to a Frappe app, so Commera can't change it. Turn on Publish as Island where the app is developed, then link it again."
				).format(frappe.bold(app_title)),
				title=_("Exported App"),
			)

	def publish_studio_app_as_island(self):
		"""Only an app built as an island runs inside the dashboard."""
		studio_app = frappe.get_doc("Studio App", self.studio_app)
		if studio_app.publish_as_island:
			return
		studio_app.publish_as_island = 1
		studio_app.save()
		if studio_app.is_published:
			rebuild_studio_app(studio_app.name)


def rebuild_studio_app(studio_app: str):
	frappe.enqueue_doc(
		"Studio App",
		studio_app,
		"build_app_bundle",
		queue="long",
		timeout=900,
		enqueue_after_commit=True,
	)


def has_permission(doc, ptype: str, user: str) -> bool:
	"""A plugin puts its builder's code in the session of whoever opens it, so building one takes dashboard access."""
	return has_app_permission(user)
