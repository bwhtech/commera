# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import re

import frappe

RECORD_PREFIX = "record://"
CACHE_KEY = "shop_theme_files"
CODE_PATH = re.compile(
	r"^(pages|sections|layouts|components|styles)/[\w/-]+\.(html|json|css)$|^[\w-]+(\.[\w-]+)*\.css$"
)


def get_record_dir(theme_name):
	return f"{RECORD_PREFIX}{theme_name}"


def is_record_path(path):
	return path.startswith(RECORD_PREFIX)


def get_records(theme_name):
	return frappe.cache.hget(CACHE_KEY, theme_name, generator=lambda: load_records(theme_name))


def load_records(theme_name):
	if not frappe.db.table_exists("Shop Theme File"):
		return {}
	rows = frappe.get_all(
		"Shop Theme File",
		filters={"theme": theme_name, "enabled": 1, "is_group": 0},
		fields=["name", "path", "content", "file"],
	)
	return {row.path: row for row in rows}


def has_records(theme_name):
	return bool(get_records(theme_name))


def find_record(record_dir, relative_path):
	record = get_records(record_dir.removeprefix(RECORD_PREFIX)).get(relative_path)
	return f"{record_dir}/{relative_path}" if record and record.content else None


def get_themes_with_record(theme_dirs, relative_path):
	return [
		theme_dir.removeprefix(RECORD_PREFIX)
		for theme_dir in theme_dirs
		if is_record_path(theme_dir) and find_record(theme_dir, relative_path)
	]


def get_record(record_path):
	theme_name, _, relative_path = record_path.removeprefix(RECORD_PREFIX).partition("/")
	return get_records(theme_name)[relative_path]


def list_records(record_dir, folder, suffix):
	prefix = f"{folder}/"
	return [
		path.removeprefix(prefix).removesuffix(suffix)
		for path, record in get_records(record_dir.removeprefix(RECORD_PREFIX)).items()
		if path.startswith(prefix) and path.endswith(suffix) and record.content
	]


def get_asset_url(theme_name, relative_path):
	record = get_records(theme_name).get(relative_path)
	return record.file if record else None


def clear_records_cache():
	frappe.cache.delete_value(CACHE_KEY)
