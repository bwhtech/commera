# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import re

import frappe
from frappe import _
from frappe.model.document import Document

from commera.shop_themes.doctype.shop_theme.shop_theme import clear_theme_cache
from commera.shop_themes.theme_css import build_theme_css
from commera.shop_themes.theme_records import CODE_PATH, clear_records_cache

ASSET_PATH = re.compile(
	r"^[\w-]+(/[\w-]+)*(\.[\w-]+)*\.(css|webp|png|jpe?g|svg|gif|avif|woff2?)$", re.IGNORECASE
)
CSS_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)
UNSAFE_CSS = re.compile(
	r"@(plugin|config)\b|@(source|import|reference|tailwind)\b[^;]*([\"'(]\s*/|\.\.[^;]*\.\.)", re.IGNORECASE
)


class ShopThemeFile(Document):
	def validate(self):
		if not frappe.db.get_value("Shop Theme", self.theme, "files_in_desk"):
			frappe.throw(_("{0} keeps its files in an app folder").format(self.theme))
		if bool(self.file) == bool(self.content):
			frappe.throw(_("Fill in Code or File, not both"))
		if not (ASSET_PATH if self.file else CODE_PATH).match(self.path):
			frappe.throw(_("{0} is not a valid theme file path").format(self.path))
		if frappe.db.exists(
			"Shop Theme File", {"theme": self.theme, "path": self.path, "name": ("!=", self.name or "")}
		):
			frappe.throw(_("{0} already has {1}").format(self.theme, self.path))
		if self.content and self.path.endswith(".json"):
			try:
				frappe.parse_json(self.content)
			except ValueError as error:
				frappe.throw(_("{0} is not valid JSON: {1}").format(self.path, str(error)))
		if (
			self.content
			and self.path.endswith(".css")
			and UNSAFE_CSS.search(CSS_COMMENT.sub("", self.content))
		):
			frappe.throw(_("Theme CSS cannot use @plugin, @config or files outside the theme"))

	def on_change(self):
		clear_files_cache()

	def on_update(self):
		clear_files_cache()
		if self.content and self.path.endswith((".html", ".css")):
			build_theme_css(self.theme)

	def on_trash(self):
		clear_files_cache()


def clear_files_cache():
	clear_records_cache()
	clear_theme_cache()
	frappe.db.after_commit.add(clear_records_cache)
	frappe.db.after_commit.add(clear_theme_cache)
