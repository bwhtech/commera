# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import frappe
from frappe import _

from commera.plugins import custom, studio
from commera.roles import has_app_permission

DOCTYPE = "Commera Custom Plugin"


@frappe.whitelist(methods=["GET"])
def get_custom_plugins() -> dict:
	"""Every custom plugin with its settings, and the sidebar rows this user gets on the next page load."""
	check_can_build()
	readable = set(frappe.get_list(DOCTYPE, pluck="name", limit=0))
	plugins = custom.get_custom_plugins()
	return {
		"plugins": [get_settings(plugin) for plugin in plugins if plugin.name in readable],
		"sidebar": [
			entry | {"app_title": plugin.title}
			for plugin in plugins
			if plugin.is_visible_to(frappe.session.user)
			for entry in plugin.get_entries()
		],
	}


def get_settings(plugin: custom.CustomPlugin) -> dict:
	return {
		"name": plugin.name,
		"title": plugin.title,
		"icon": plugin.icon,
		"enabled": bool(plugin.enabled),
		"share_with_users": bool(plugin.share_with_users),
		"hidden_pages": plugin.hidden_pages,
		"pages": plugin.listable_pages,
		"state": plugin.state,
		"is_island": bool(plugin.is_island),
		"can_open": plugin.state == custom.PluginState.LIVE and plugin.is_visible_to(frappe.session.user),
		"studio_url": plugin.studio_url,
	}


@frappe.whitelist(methods=["GET"])
def get_linkable_apps() -> list[dict]:
	check_can_build()
	return studio.get_linkable_studio_apps()


@frappe.whitelist(methods=["POST"])
def create_custom_plugin(title: str, icon: str) -> dict:
	check_can_build()
	title = get_valid_title(title)
	return insert_plugin(studio.create_studio_app(title), title, icon)


@frappe.whitelist(methods=["POST"])
def link_studio_app(studio_app: str, title: str, icon: str) -> dict:
	check_can_build()
	return insert_plugin(studio_app, get_valid_title(title), icon)


def insert_plugin(studio_app: str, title: str, icon: str) -> dict:
	plugin = frappe.get_doc(
		{"doctype": DOCTYPE, "studio_app": studio_app, "title": title, "icon": icon}
	).insert()
	return {"name": plugin.name, "studio_url": custom.get_studio_url(studio_app)}


@frappe.whitelist(methods=["POST"])
def update_custom_plugin(
	name: str,
	title: str | None = None,
	icon: str | None = None,
	enabled: bool | None = None,
	share_with_users: bool | None = None,
	hidden_pages: list[str] | None = None,
) -> dict:
	"""Saves the fields that are sent and leaves the rest."""
	check_can_build()
	fields = {
		"title": title if title is None else get_valid_title(title),
		"icon": icon,
		"enabled": enabled,
		"share_with_users": share_with_users,
		"hidden_pages": hidden_pages,
	}
	changes = {field: value for field, value in fields.items() if value is not None}
	frappe.get_doc(DOCTYPE, name).update(changes).save()
	return changes


@frappe.whitelist(methods=["POST"])
def delete_custom_plugin(name: str) -> None:
	"""Deletes the record only. Its Studio app stays and can be linked again."""
	check_can_build()
	frappe.delete_doc(DOCTYPE, name)


def check_can_build():
	if custom.can_build_custom_plugins():
		return
	if not custom.has_studio_islands():
		message = _("Custom plugins need a newer version of Frappe.")
	elif not has_app_permission():
		message = _("You do not have access to the store dashboard.")
	else:
		message = _("You need the Studio User role to build custom plugins.")
	frappe.throw(message, frappe.PermissionError)


def get_valid_title(title: str) -> str:
	title = title.strip()
	if not any(character.isalnum() for character in title):
		frappe.throw(_("Enter a name with at least one letter or number."))
	return title
