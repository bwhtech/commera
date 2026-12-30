# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import frappe
from frappe import _
from frappe.utils.file_manager import save_file

from commera.shop_themes.doctype.shop_theme.shop_theme import get_theme_context
from commera.shop_themes.theme_records import get_records

INPUT_CSS = "tailwind.input.css"
OUTPUT_CSS = "tailwind.output.css"
TAILWIND_COMMAND = ".bin/tailwindcss"
BUILD_TIMEOUT_SEC = 60


def get_node_modules():
	return Path(frappe.get_app_path("commera")).resolve().parent / "node_modules"


def can_build_css():
	return bool(shutil.which("node")) and (get_node_modules() / TAILWIND_COMMAND).exists()


def get_default_input_css(parent_theme):
	parent = frappe.scrub(parent_theme)
	return f'@import "../{parent}/{INPUT_CSS}";\n@source "../{parent}";\n\n@theme inline {{\n}}\n'


def build_theme_css(theme_name):
	if INPUT_CSS not in get_records(theme_name):
		return
	node_modules = get_node_modules()
	if not can_build_css():
		frappe.msgprint(
			_("Saved, but new Tailwind classes have no styling yet: this server cannot build CSS."),
			alert=True,
		)
		return

	with tempfile.TemporaryDirectory() as folder:
		(Path(folder) / "node_modules").symlink_to(node_modules)
		write_theme_folders(theme_name, Path(folder))
		theme_dir = Path(folder) / frappe.scrub(theme_name)
		result = subprocess.run(
			[str(node_modules / TAILWIND_COMMAND), "-i", INPUT_CSS, "-o", OUTPUT_CSS, "--minify"],
			cwd=theme_dir,
			capture_output=True,
			text=True,
			timeout=BUILD_TIMEOUT_SEC,
		)
		if result.returncode:
			frappe.throw(_("The theme's CSS could not be built: {0}").format(result.stderr[-500:]))
		save_output(theme_name, (theme_dir / OUTPUT_CSS).read_bytes())


def write_theme_folders(theme_name, target):
	context = get_theme_context(theme_name)
	for name in context["names"]:
		slug = frappe.scrub(name)
		folder = os.path.join(frappe.get_app_path(context["apps"][name]), "themes", slug)
		if os.path.isdir(folder):
			shutil.copytree(folder, target / slug, ignore=shutil.ignore_patterns("node_modules", "*.py"))
		for path, record in get_records(name).items():
			if record.content:
				file_path = target / slug / path
				file_path.parent.mkdir(parents=True, exist_ok=True)
				file_path.write_text(record.content)


def save_output(theme_name, css):
	file_url = save_file(
		f"{frappe.scrub(theme_name)}.css", css, "Shop Theme", theme_name, is_private=0
	).file_url
	name = frappe.db.get_value("Shop Theme File", {"theme": theme_name, "path": OUTPUT_CSS})
	output = frappe.get_doc("Shop Theme File", name) if name else frappe.new_doc("Shop Theme File")
	old_url = output.file
	output.update({"theme": theme_name, "path": OUTPUT_CSS, "file": file_url, "enabled": 1})
	output.save()
	if old_url and old_url != file_url:
		for old_file in frappe.get_all("File", {"file_url": old_url}, pluck="name"):
			frappe.delete_doc("File", old_file)


def format_theme_css():
	# jinja's safe globals return documents as plain dicts, so controller methods are unreachable from templates
	return frappe.get_cached_doc("Commera Settings", "Commera Settings").generate_theme_css()
