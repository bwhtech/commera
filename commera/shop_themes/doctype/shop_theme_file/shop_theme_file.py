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
BLOCKED_AT_RULES = frozenset({"plugin", "config"})
PATH_AT_RULES = frozenset({"source", "import", "reference", "tailwind"})
HEX_DIGITS = frozenset("0123456789abcdefABCDEF")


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
		if self.content and self.path.endswith(".css") and has_unsafe_css(self.content):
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


def has_unsafe_css(content: str) -> bool:
	tokens = tokenize_css(content)
	index = 0
	total = len(tokens)
	while index < total:
		kind, value = tokens[index]
		if kind == "AT":
			name = value.lower()
			if name in BLOCKED_AT_RULES:
				return True
			if name in PATH_AT_RULES:
				prelude, index = collect_at_rule_prelude(tokens, index + 1)
				if prelude_has_unsafe_path(prelude):
					return True
				continue
		index += 1
	return False


def collect_at_rule_prelude(tokens: list[tuple[str, str]], start: int) -> tuple[list[tuple[str, str]], int]:
	prelude = []
	index = start
	while index < len(tokens):
		kind, value = tokens[index]
		if kind in ("SEMICOLON", "LBRACE"):
			return prelude, index + 1
		prelude.append((kind, value))
		index += 1
	return prelude, index


def prelude_has_unsafe_path(prelude: list[tuple[str, str]]) -> bool:
	index = 0
	while index < len(prelude):
		kind, value = prelude[index]
		if kind in ("STRING", "URL") and is_unsafe_css_path(value):
			return True
		if kind == "IDENT" and value.lower() in ("url", "source") and index + 1 < len(prelude):
			if prelude[index + 1][0] == "LPAREN":
				index += 2
				parts = []
				while index < len(prelude) and prelude[index][0] != "RPAREN":
					if prelude[index][0] == "STRING" and is_unsafe_css_path(prelude[index][1]):
						return True
					parts.append(prelude[index][1])
					index += 1
				if parts and is_unsafe_css_path("".join(parts)):
					return True
		index += 1
	return False


def is_unsafe_css_path(value: str) -> bool:
	stripped = value.strip()
	if not stripped:
		return False
	normalized = stripped.replace("\\", "/")
	if normalized.startswith("/") or normalized.lower().startswith("file:"):
		return True
	parts = [part for part in normalized.split("/") if part not in ("", ".")]
	depth = 0
	for part in parts:
		if part == "..":
			depth -= 1
			if depth < -1:
				return True
		else:
			depth += 1
	return parts.count("..") > 1


def tokenize_css(content: str) -> list[tuple[str, str]]:
	tokens: list[tuple[str, str]] = []
	index = 0
	length = len(content)
	while index < length:
		char = content[index]
		if char.isspace():
			index += 1
			continue
		if char == "/" and index + 1 < length and content[index + 1] == "*":
			end = content.find("*/", index + 2)
			index = length if end == -1 else end + 2
			continue
		if char in ('"', "'"):
			value, index = read_css_string(content, index)
			tokens.append(("STRING", value))
			continue
		if char == "@":
			name, next_index = read_css_ident(content, index + 1)
			if name:
				tokens.append(("AT", name))
				index = next_index
			else:
				tokens.append(("DELIM", "@"))
				index += 1
			continue
		if char == ";":
			tokens.append(("SEMICOLON", ";"))
			index += 1
			continue
		if char == "{":
			tokens.append(("LBRACE", "{"))
			index += 1
			continue
		if char == "}":
			tokens.append(("RBRACE", "}"))
			index += 1
			continue
		if char == "(":
			tokens.append(("LPAREN", "("))
			index += 1
			continue
		if char == ")":
			tokens.append(("RPAREN", ")"))
			index += 1
			continue
		ident, next_index = read_css_ident(content, index)
		if ident:
			if ident.lower() == "url" and next_index < length and content[next_index] == "(":
				url_value, after_url = try_read_unquoted_url(content, next_index + 1)
				if url_value is not None:
					tokens.append(("URL", url_value))
					index = after_url
					continue
			tokens.append(("IDENT", ident))
			index = next_index
			continue
		tokens.append(("DELIM", char))
		index += 1
	return tokens


def read_css_escape(content: str, index: int) -> tuple[str, int]:
	length = len(content)
	if index >= length:
		return "", index
	if content[index] in HEX_DIGITS:
		end = index
		while end < length and end - index < 6 and content[end] in HEX_DIGITS:
			end += 1
		code_point = int(content[index:end], 16)
		if end < length and content[end] == "\r" and end + 1 < length and content[end + 1] == "\n":
			end += 2
		elif end < length and content[end].isspace():
			end += 1
		decoded = chr(code_point) if 0 < code_point <= 0x10FFFF else "\ufffd"
		return decoded, end
	return content[index], index + 1


def read_css_string(content: str, start: int) -> tuple[str, int]:
	quote = content[start]
	index = start + 1
	length = len(content)
	chars = []
	while index < length:
		char = content[index]
		if char == quote:
			return "".join(chars), index + 1
		if char == "\\":
			index += 1
			if index < length and content[index] in ("\n", "\r", "\f"):
				if content[index] == "\r" and index + 1 < length and content[index + 1] == "\n":
					index += 2
				else:
					index += 1
				continue
			decoded, index = read_css_escape(content, index)
			chars.append(decoded)
			continue
		chars.append(char)
		index += 1
	return "".join(chars), length


def read_css_ident(content: str, start: int) -> tuple[str, int]:
	index = start
	length = len(content)
	chars = []
	while index < length:
		char = content[index]
		if char == "\\":
			decoded, index = read_css_escape(content, index + 1)
			chars.append(decoded)
			continue
		if char.isalnum() or char in ("-", "_"):
			chars.append(char)
			index += 1
			continue
		break
	return "".join(chars), index


def try_read_unquoted_url(content: str, start: int) -> tuple[str | None, int]:
	index = start
	length = len(content)
	while index < length and content[index].isspace():
		index += 1
	if index < length and content[index] in ('"', "'"):
		return None, start
	chars = []
	while index < length:
		char = content[index]
		if char == ")":
			return "".join(chars).strip(), index + 1
		if char == "\\":
			decoded, index = read_css_escape(content, index + 1)
			chars.append(decoded)
			continue
		chars.append(char)
		index += 1
	return "".join(chars).strip(), length
