# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

"""The Theme screen: which theme is live, and the settings that theme ships of its own."""

import frappe
from frappe.utils import get_url_to_form

from commera.api.admin.docfields import build_field_groups, get_child_tables, get_editable_docfields
from commera.api.admin.settings import coerce_field_value
from commera.builder_themes.pages import (
	HOME,
	get_editor_url,
	get_home_page_preview,
	get_theme_pages,
	is_builder_installed,
)
from commera.builder_themes.theme import create_builder_theme as create_theme_in_builder
from commera.cloud import theme_store
from commera.commera.doctype.commera_menu.commera_menu import MENU_DOCTYPE, SLOT_FIELDS, get_menus
from commera.platform import telemetry
from commera.shop_themes.doctype.shop_theme.shop_theme import (
	BASE_THEME,
	BUILDER_THEME_TYPE,
	get_shipped_preview,
	get_theme_context,
	resolve_active_theme,
)

THEME_SETTINGS_DOCTYPE = "Shop Theme Settings"
MENU_FIELDS = {fieldname: menu_type for menu_type, fieldname in SLOT_FIELDS.items()}


def get_theme_settings_doctype(theme):
	return get_theme_context(theme)["settings_doctype"]


def build_themes(active_theme):
	"""Every installed theme, live one first, with what each inherits from."""
	themes = frappe.get_all(
		"Shop Theme",
		fields=[
			"name",
			"theme_name",
			"description",
			"parent_theme",
			"is_standard",
			"marketplace_theme",
			"theme_settings",
			"theme_type",
			"thumbnail",
			"thumbnail_dark",
			"module.app_name as app",
		],
		order_by="theme_name asc",
	)

	can_delete_files = frappe.has_permission("Shop Theme File", ptype="delete")
	for theme in themes:
		theme.live = theme.name == active_theme
		theme.can_delete = (
			can_delete_files and not theme.live and theme.theme_type == "Sections" and not theme.is_standard
		)
		theme.is_base = theme.name == BASE_THEME
		theme.source = get_theme_source(theme)
		theme.description = frappe._(theme.description or "")
		if theme.theme_type == BUILDER_THEME_TYPE:
			theme.builder_editor_url = get_builder_editor_url(theme.name)
			if preview := get_home_page_preview(theme.name):
				theme.thumbnail, theme.thumbnail_dark = preview, None
		elif not theme.thumbnail and (shipped := get_shipped_preview(theme.name, theme.app)):
			theme.thumbnail = shipped.get("light")
			theme.thumbnail_dark = shipped.get("dark") or theme.thumbnail

	return sorted(themes, key=lambda theme: not theme.live)


def get_builder_editor_url(theme_name):
	home_page = get_theme_pages(theme_name).get(HOME)
	return get_editor_url(home_page) if home_page and is_builder_installed() else None


def get_theme_source(theme):
	if theme.marketplace_theme:
		return "Commera"
	if not theme.is_standard or not theme.app:
		return frappe._("Made on this site")

	return (frappe.get_hooks("app_title", app_name=theme.app) or [theme.app])[0]


def build_theme_settings(active_theme):
	"""The live theme's own settings, rendered from its docfield meta."""
	settings_doctype = get_theme_settings_doctype(active_theme)
	menu_group = build_menu_group()
	if not settings_doctype:
		return {"doctype": None, "groups": [menu_group], "child_tables": [], "desk_url": None}

	frappe.has_permission(settings_doctype, ptype="read", throw=True)

	settings = frappe.get_cached_doc(settings_doctype)
	groups = build_field_groups(settings_doctype, settings)
	for group in groups:
		for field in group["fields"]:
			# Shoppers see what a theme shows, so its files are public whatever the field says.
			field["is_public_file"] = True
	return {
		"doctype": settings_doctype,
		"groups": [menu_group, *groups],
		# Slides, banners and pinned products are rows, not fields: the screen links out to them
		# rather than pretending they are editable here.
		"child_tables": get_child_tables(settings_doctype, settings),
		"desk_url": get_url_to_form(settings_doctype, settings_doctype),
	}


def build_editor_data():
	frappe.has_permission(THEME_SETTINGS_DOCTYPE, ptype="read", throw=True)

	active_theme = resolve_active_theme()
	return {
		"active_theme": active_theme,
		"themes": build_themes(active_theme),
		"settings": build_theme_settings(active_theme),
		"builder_installed": is_builder_installed(),
	}


@frappe.whitelist()
@frappe.read_only()
def get_editor_data():
	"""Everything the Theme screen renders, in one read."""
	return build_editor_data()


@frappe.whitelist(methods=["POST"])
def activate_theme(theme: str):
	"""Make one installed theme the live storefront. Returns the refreshed screen."""
	frappe.has_permission(THEME_SETTINGS_DOCTYPE, ptype="write", throw=True)

	if not frappe.db.exists("Shop Theme", theme):
		frappe.throw(frappe._("Theme {0} is not installed on this site").format(theme))

	# Saved as a Document, never db_set: on_update is what clears the compiled routes and the
	# memoised render context, and a themed page keeps serving the old theme without it.
	previous_theme = resolve_active_theme()
	settings = frappe.get_doc(THEME_SETTINGS_DOCTYPE)
	settings.active_theme = theme
	settings.save()
	if previous_theme != theme:
		telemetry.capture(
			"theme_activated",
			{
				"theme": telemetry.get_theme(theme),
				"previous_theme": telemetry.get_theme(previous_theme) if previous_theme else None,
			},
		)

	return build_editor_data()


@frappe.whitelist(methods=["GET", "POST"])
def get_store_themes():
	if not frappe.has_permission("Shop Theme File", ptype="create"):
		return []
	return theme_store.get_store_themes()


@frappe.whitelist(methods=["POST"])
def install_store_theme(theme: str):
	frappe.has_permission("Shop Theme File", ptype="create", throw=True)
	theme_store.install_store_theme(theme)
	return build_editor_data()


@frappe.whitelist(methods=["POST"])
def delete_theme(theme: str):
	frappe.has_permission("Shop Theme File", ptype="delete", throw=True)
	doc = frappe.get_doc("Shop Theme", theme)
	if theme == resolve_active_theme():
		frappe.throw(frappe._("{0} is the live theme. Switch to another theme first.").format(theme))
	if not doc.is_in_desk():
		frappe.throw(frappe._("{0} comes with an app, so it cannot be deleted here.").format(theme))
	if child_theme := frappe.db.exists("Shop Theme", {"parent_theme": theme}):
		frappe.throw(frappe._("{0} is built on {1}. Delete {0} first.").format(child_theme, theme))

	for layout in frappe.get_all("Theme Layout", {"theme": theme}, pluck="name"):
		frappe.delete_doc("Theme Layout", layout)
	doc.delete()
	return build_editor_data()


@frappe.whitelist(methods=["POST"])
def create_builder_theme(theme_name: str):
	"""A new theme designed in Frappe Builder: three empty pages. Returns the editor URL of its home page."""
	frappe.has_permission("Shop Theme", ptype="create", throw=True)
	theme = create_theme_in_builder(theme_name.strip())
	return {"theme": theme.name, "editor_url": get_builder_editor_url(theme.name)}


@frappe.whitelist(methods=["POST"])
def save_theme_settings(theme: str, **values):
	"""Write the edited theme's own settings. Returns its refreshed settings."""
	values.pop("cmd", None)
	frappe.has_permission(THEME_SETTINGS_DOCTYPE, ptype="read", throw=True)

	if not frappe.db.exists("Shop Theme", theme):
		frappe.throw(frappe._("Theme {0} is not installed on this site").format(theme))

	menu_values = {fieldname: values.pop(fieldname) for fieldname in MENU_FIELDS if fieldname in values}
	if menu_values:
		save_menu_slots(menu_values)

	if values:
		settings_doctype = get_theme_settings_doctype(theme)
		if not settings_doctype:
			frappe.throw(frappe._("Theme {0} has no settings to save").format(theme))

		frappe.has_permission(settings_doctype, ptype="write", throw=True)
		write_docfield_values(settings_doctype, values)
	telemetry.capture("theme_edited", {"theme": telemetry.get_theme(theme)}, interval="1d")
	return build_theme_settings(theme)


def build_menu_group():
	settings = frappe.get_cached_doc(THEME_SETTINGS_DOCTYPE)
	menus = get_menus() if frappe.has_permission(MENU_DOCTYPE, "read") else []
	meta = frappe.get_meta(THEME_SETTINGS_DOCTYPE)
	fields = []
	for fieldname, menu_type in MENU_FIELDS.items():
		options = {menu["name"]: menu["title"] for menu in menus if menu["menu_type"] == menu_type}
		docfield = meta.get_field(fieldname)
		fields.append(
			{
				"fieldname": fieldname,
				"label": frappe._(docfield.label),
				"fieldtype": "Select",
				"options": "\n".join(["", *options]),
				"option_labels": options,
				"description": frappe._(docfield.description),
				"required": False,
				"value": settings.get(fieldname),
				"is_secret": False,
				"is_set": bool(settings.get(fieldname)),
			}
		)
	return {"label": frappe._("Menus"), "fields": fields}


def save_menu_slots(values):
	frappe.has_permission(THEME_SETTINGS_DOCTYPE, ptype="write", throw=True)
	settings = frappe.get_doc(THEME_SETTINGS_DOCTYPE)
	for fieldname, menu in values.items():
		settings.set(fieldname, menu or None)
	# Shop Theme Settings.validate checks each menu's type, for Desk and REST saves too.
	settings.save()


def write_docfield_values(settings_doctype, values):
	"""Save only the fields this screen actually renders, each cast by its own docfield type."""
	docfield_by_fieldname = {
		docfield.fieldname: docfield for _group_label, docfield in get_editable_docfields(settings_doctype)
	}

	unknown_fieldnames = set(values) - set(docfield_by_fieldname)
	if unknown_fieldnames:
		frappe.throw(
			frappe._("{0} has no field {1}").format(settings_doctype, ", ".join(sorted(unknown_fieldnames)))
		)

	settings = frappe.get_doc(settings_doctype)
	for fieldname, value in values.items():
		settings.set(fieldname, coerce_field_value(docfield_by_fieldname[fieldname].fieldtype, value))

	settings.save()
	return settings
