# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import re
import shutil
from pathlib import Path

import frappe
from frappe import _
from frappe.utils.file_manager import get_file_path

from commera.shop_themes.doctype.shop_theme.shop_theme import (
	get_theme_app,
	get_theme_names,
	get_theme_public_dir,
)
from commera.shop_themes.theme_records import get_records


def move_theme_to_app(theme):
	theme_dir = Path(theme.get_folder())
	public_dir = Path(get_theme_public_dir(theme.name))
	records = get_records(theme.name)
	asset_root = f"/assets/{get_theme_app(theme.name)}/themes/{frappe.scrub(theme.name)}"
	asset_urls = {record.file: f"{asset_root}/{path}" for path, record in records.items() if record.file}

	for folder in (theme_dir, public_dir):
		if folder.exists():
			frappe.throw(_("The app already has a theme folder {0}").format(folder.name))
		folder.mkdir(parents=True)
		frappe.db.after_rollback.add(lambda folder=folder: shutil.rmtree(folder, ignore_errors=True))

	for path, record in records.items():
		target = (public_dir if record.file else theme_dir) / path
		target.parent.mkdir(parents=True, exist_ok=True)
		if record.file:
			shutil.copyfile(get_file_path(record.file), target)
		elif record.content:
			target.write_text(get_app_content(theme, path, record.content, asset_urls))

	keep_uploaded_files(theme.name)
	theme.delete_desk_files()


def get_app_content(theme, path, content, asset_urls):
	for file_url, asset_url in asset_urls.items():
		content = content.replace(file_url, asset_url)
	if path.endswith(".css") and "/" not in path:
		content = point_to_parent_folders(theme, content)
	return content


def point_to_parent_folders(theme, css):
	theme_app = get_theme_app(theme.name)
	for parent in get_theme_names(theme.name)[1:]:
		parent_app = get_theme_app(parent)
		if parent_app == theme_app:
			continue
		slug = frappe.scrub(parent)
		parent_folder = f"../../../../{parent_app}/{parent_app}/themes/{slug}"
		css = re.sub(rf"\.\./{re.escape(slug)}(?=[/\"'])", parent_folder, css)
	return css


def keep_uploaded_files(theme_name):
	names = frappe.get_all("Shop Theme File", {"theme": theme_name}, pluck="name")
	frappe.db.set_value(
		"File",
		{"attached_to_doctype": "Shop Theme File", "attached_to_name": ("in", names)},
		{"attached_to_doctype": "Shop Theme", "attached_to_name": theme_name, "attached_to_field": None},
	)
