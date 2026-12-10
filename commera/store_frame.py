# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

"""The storefront frame in the request language: the shop name and description, and the footer."""

import frappe
from frappe.utils import cstr
from frappe.utils.caching import request_cache

from commera.commera_ecommerce.doctype.commera_menu.commera_menu import (
	FOOTER,
	get_menu_tree,
	get_slot_menu,
	translate_menu,
)
from commera.localization import Localization, get_localization, translate

SETTINGS = "Commera Settings"
SHOP_KEYS = {"name": "store_name", "description": "default_meta_description"}
SHOP_FIELDS = list(SHOP_KEYS.values())


def get_shop_details(localization: Localization | None = None) -> frappe._dict:
	"""The store `name` and `description`, translated. Either is blank when the merchant left it blank."""
	settings = frappe.get_cached_doc(SETTINGS)
	sources = tuple(cstr(settings.get(field)) for field in SHOP_FIELDS)
	# A copy: callers such as the editor preview overwrite fields of the result.
	return frappe._dict(read_shop_details(localization or get_localization(), sources))


@request_cache
def read_shop_details(localization: Localization, sources: tuple[str, ...]) -> dict:
	"""Keyed by the source text too, so a settings change within one request is not missed."""
	# A Single's translations name the doctype itself as the record.
	record = {"name": SETTINGS, **dict(zip(SHOP_FIELDS, sources, strict=True))}
	fields = translate([record], SHOP_FIELDS, localization, doctype=SETTINGS)[0]
	return {key: fields[field].value for key, field in SHOP_KEYS.items()}


def get_preview_shop_details(preview_settings, localization: Localization) -> frappe._dict:
	"""get_shop_details() for an editor preview: a field with an unsaved edit shows the edit as typed."""
	details = get_shop_details(localization)
	saved = frappe.get_cached_doc(SETTINGS)
	for key, field in SHOP_KEYS.items():
		if cstr(preview_settings.get(field)) != cstr(saved.get(field)):
			details[key] = preview_settings.get(field)
	return details


def get_storefront_footer(localization: Localization | None = None) -> list[frappe._dict]:
	"""The footer menu the theme settings pick: its columns in order, each with its enabled links, translated."""
	menu = get_menu_tree(get_slot_menu(FOOTER), enabled_only=True)
	translate_menu(menu, localization)
	return [
		frappe._dict(
			name=column["name"],
			title=column["label"],
			enabled=1,
			links=[
				frappe._dict(name=link["name"], title=link["label"], url=link["href"])
				for link in column["children"]
			],
		)
		for column in menu
	]
