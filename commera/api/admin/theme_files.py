# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import os
import re
from pathlib import Path

import frappe
from frappe import _

from commera.api.admin.theme_layout import get_editable_theme_context
from commera.sdk.catalog import list_collections
from commera.shop_themes.chrome_preview import preview_language
from commera.shop_themes.sections import (
	SECTION_GROUPS,
	get_page_layout,
	get_pages,
	get_section_schema,
	validate_layout,
)
from commera.shop_themes.theme_css import OUTPUT_CSS
from commera.shop_themes.theme_records import CODE_PATH, get_asset_url, get_records
from commera.shop_themes.theme_resolver import find_theme_file, read_template_source
from commera.www.theme_editor_preview import find_page_template, get_sample_form, render_layout_page

JINJA_TAG = re.compile(r"\{#.*?#\}|\{\{.*?\}\}|\{%.*?%\}", re.DOTALL)
CLASS_ATTRIBUTE = re.compile(r"(?<![\w:-])class=\"([^\"]*)\"")
STATE_CLASS = re.compile(r"^(group|peer)(/|$)")
FILE_LINK = re.compile(r"/files/[^\s\"'()?#]+")
JINJA_MARK = "\0"


@frappe.whitelist()
@frappe.read_only()
def get_theme_files(theme: str):
	theme_context = get_system_theme_context(theme)
	files = {}
	for theme_name, folder in get_theme_folders(theme_context):
		for path in list_code_paths(folder):
			files.setdefault(path, theme_name)
	return [{"path": path, "theme": files[path]} for path in sorted(files)]


@frappe.whitelist()
@frappe.read_only()
def get_theme_file(theme: str, path: str):
	theme_context = get_system_theme_context(theme)
	full_path = find_theme_file(theme_context["dirs"], path) if CODE_PATH.match(path) else None
	if not full_path:
		frappe.throw(_("{0} has no file {1}").format(theme, path), frappe.DoesNotExistError)
	return {"path": path, "content": read_template_source(full_path)[0]}


@frappe.whitelist()
@frappe.read_only()
def check_theme(theme: str):
	theme_context = get_system_theme_context(theme)
	with preview_language(None):
		pages = [
			check_page(theme_context, page)
			for page in get_pages(theme_context["dirs"])
			if page not in SECTION_GROUPS
		]
	return {
		"pages": pages,
		"sections_without_schema": find_sections_without_schema(theme_context),
		"missing_collections": find_missing_collections(theme_context),
		"css_built": bool(get_asset_url(theme, OUTPUT_CSS)),
		"classes_without_css": find_classes_without_css(theme),
		"files_without_entry": find_files_without_entry(theme),
	}


def get_system_theme_context(theme):
	frappe.only_for("System Manager")
	return get_editable_theme_context(theme)


def get_theme_folders(theme_context):
	for name in theme_context["names"]:
		yield name, get_records(name)
		app_path = frappe.get_app_path(theme_context["apps"][name])
		yield name, Path(app_path, "themes", frappe.scrub(name))


def list_code_paths(folder):
	if isinstance(folder, dict):
		paths = [path for path, record in folder.items() if record.content]
	else:
		paths = [
			os.path.relpath(os.path.join(directory, file_name), folder)
			for directory, subdirectories, file_names in os.walk(folder)
			for file_name in file_names
		]
	return [path for path in paths if CODE_PATH.match(path)]


def check_page(theme_context, page):
	theme = theme_context["theme_name"]
	page_template = find_page_template(theme_context["dirs"], page)
	sample_form = get_sample_form(page) if page_template else None
	if sample_form is None:
		return {"page": page, "status": "Nothing to preview"}

	frappe.local.theme_section_failures = failures = []
	try:
		render_layout_page(page_template, sample_form, theme, layouts={})
		validate_layout(theme_context, get_page_layout(theme_context, page), page)
	except Exception as error:
		failures.append({"section": None, "error": f"{type(error).__name__}: {error}"})
	finally:
		frappe.local.theme_section_failures = None
	return {"page": page, "status": "Failed" if failures else "OK", "failures": failures}


def find_sections_without_schema(theme_context):
	theme_dirs = theme_context["dirs"]
	return sorted(
		{
			section["type"]
			for page in get_pages(theme_dirs)
			for section in get_page_layout(theme_context, page)["sections"]
			if not get_section_schema(theme_dirs, section["type"])
		}
	)


def find_missing_collections(theme_context):
	handles = {collection["handle"] for collection in list_collections(menu_only=False)}
	return sorted(
		{
			entry["settings"][setting["id"]]
			for page in get_pages(theme_context["dirs"])
			for section in get_page_layout(theme_context, page)["sections"]
			for entry, schema in get_entries_with_schema(theme_context["dirs"], section)
			for setting in schema.get("settings") or []
			if setting["type"] == "collection" and (entry.get("settings") or {}).get(setting["id"])
		}
		- handles
	)


def get_entries_with_schema(theme_dirs, section):
	schema = get_section_schema(theme_dirs, section["type"]) or {}
	yield section, schema
	for block in section.get("blocks") or []:
		yield block, (schema.get("blocks") or {}).get(block["type"]) or {}


def find_classes_without_css(theme):
	records = get_records(theme)
	css_url = get_asset_url(theme, OUTPUT_CSS)
	if not css_url:
		return []
	css = frappe.get_doc("File", {"file_url": css_url}).get_content()
	css = (css if isinstance(css, str) else css.decode()).replace("\\", "")
	class_names = {
		class_name
		for path, record in records.items()
		if path.endswith(".html") and record.content
		for classes in CLASS_ATTRIBUTE.findall(JINJA_TAG.sub(JINJA_MARK, record.content))
		for class_name in classes.split()
		if JINJA_MARK not in class_name and not STATE_CLASS.match(class_name)
	}
	return sorted(
		class_name for class_name in class_names if not re.search(rf"\.{re.escape(class_name)}(?![\w-])", css)
	)


def find_files_without_entry(theme):
	records = get_records(theme)
	own_files = {record.file for record in records.values() if record.file}
	return sorted(
		{
			file_url
			for record in records.values()
			for file_url in FILE_LINK.findall(record.content or "")
			if file_url not in own_files
		}
	)
