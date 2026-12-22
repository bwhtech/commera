# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import re

import frappe
from frappe import _
from frappe.utils.nestedset import NestedSet, get_descendants_of

from commera.shop_themes.doctype.shop_theme.shop_theme import clear_theme_cache
from commera.shop_themes.theme_css import build_theme_css
from commera.shop_themes.theme_records import CODE_PATH, clear_records_cache

FOLDER_PATH = re.compile(r"^[\w-]+(/[\w-]+)*$")
ASSET_PATH = re.compile(
	r"^[\w-]+(/[\w-]+)*(\.[\w-]+)*\.(css|webp|png|jpe?g|svg|gif|avif|woff2?)$", re.IGNORECASE
)
CSS_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)
UNSAFE_CSS = re.compile(
	r"@(plugin|config)\b|@(source|import|reference|tailwind)\b[^;]*([\"'(]\s*/|\.\.[^;]*\.\.)", re.IGNORECASE
)


class ShopThemeFile(NestedSet):
	def validate(self):
		if not frappe.get_doc("Shop Theme", self.theme).is_in_desk():
			frappe.throw(_("{0} keeps its files in an app folder").format(self.theme))
		self.set_path()
		validate_path(self)
		self.validate_unique_path()
		self.validate_content()

	def set_path(self):
		if not self.path or not self.has_value_changed("path"):
			folder = frappe.db.get_value("Shop Theme File", self.parent_shop_theme_file, "path")
			self.path = f"{folder}/{self.file_name}" if folder else self.file_name
		folder, _separator, self.file_name = (self.path or "").rpartition("/")
		self.parent_shop_theme_file = get_or_add_folder(self.theme, folder) if folder else None

	def validate_unique_path(self):
		if frappe.db.exists(
			"Shop Theme File", {"theme": self.theme, "path": self.path, "name": ("!=", self.name or "")}
		):
			frappe.throw(_("{0} already has {1}").format(self.theme, self.path))

	def validate_content(self):
		if self.is_group and (self.file or self.content):
			frappe.throw(_("A folder cannot have Code or a File"))
		if self.file and self.content:
			frappe.throw(_("Fill in Code or File, not both"))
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
		super().on_update()
		folder_moved = self.is_group and not self.is_new_file() and self.has_value_changed("path")
		if folder_moved:
			self.move_files_inside()
		clear_files_cache()
		if folder_moved or (self.content and self.path.endswith((".html", ".css"))):
			build_theme_css(self.theme)

	def is_new_file(self):
		return not self.get_doc_before_save()

	def move_files_inside(self):
		old_path = self.get_doc_before_save().path
		files = frappe.get_all(
			"Shop Theme File",
			filters={"name": ("in", get_descendants_of("Shop Theme File", self.name))},
			fields=["name", "path", "is_group", "file", "content"],
		)
		for file in files:
			file.path = self.path + file.path.removeprefix(old_path)
			validate_path(file)
		frappe.db.bulk_update("Shop Theme File", {file.name: {"path": file.path} for file in files})

	def on_trash(self):
		super().on_trash(allow_root_deletion=True)
		clear_files_cache()


def validate_path(file):
	if file.is_group:
		patterns = [FOLDER_PATH]
	elif file.file:
		patterns = [ASSET_PATH]
	elif file.content:
		patterns = [CODE_PATH]
	else:
		patterns = [CODE_PATH, ASSET_PATH]
	if not any(pattern.match(file.path) for pattern in patterns):
		frappe.throw(_("{0} is not a valid theme file path").format(file.path))


def get_or_add_folder(theme, path):
	folder = frappe.db.get_value("Shop Theme File", {"theme": theme, "path": path, "is_group": 1})
	return (
		folder or frappe.get_doc(doctype="Shop Theme File", theme=theme, path=path, is_group=1).insert().name
	)


@frappe.whitelist()
def get_children(doctype: str, parent: str = "", theme: str | None = None, is_root: bool | str = False):
	return frappe.get_list(
		"Shop Theme File",
		filters={
			"theme": theme or "",
			"parent_shop_theme_file": ("is", "not set") if parent in ("", theme) else parent,
		},
		fields=["name as value", "file_name as title", "is_group as expandable", "enabled"],
		order_by="is_group desc, file_name asc",
		limit=0,
	)


def clear_files_cache():
	clear_records_cache()
	clear_theme_cache()
	frappe.db.after_commit.add(clear_records_cache)
	frappe.db.after_commit.add(clear_theme_cache)
