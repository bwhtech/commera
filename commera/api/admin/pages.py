# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import re

import frappe
from frappe.utils import get_url
from frappe.utils.data import cint, cstr

from commera.commera.doctype.commera_settings.editor_input import require_value
from commera.discovery import seo
from commera.platform import telemetry
from commera.platform.compat import find_name_ignoring_case
from commera.storefront.shop_pages import PAGE_DOCTYPE, get_page_url, get_page_url_prefix

INVALID_ROUTE_CHARS = re.compile(r"[\s#?\\]|[\x00-\x1f]")


class InvalidPageRouteError(frappe.ValidationError):
	pass


class DuplicatePageTitleError(frappe.ValidationError):
	pass


# The only fields the dashboard may write. Anything else in the payload is ignored, so the
# editor can never reach owner, docstatus or a field a later version of the DocType adds.
EDITABLE_FIELDS = (
	"route",
	"published",
	"content",
	"meta_title",
	"meta_description",
	"og_image",
	"noindex",
)

CHECK_FIELDS = ("published", "noindex")


def get_storefront_origin() -> str:
	return cstr(get_url()).rstrip("/")


def get_page_seo_defaults() -> dict:
	settings = seo.get_seo_settings()
	return {
		"title_suffix": f" | {seo.get_store_name()}",
		"description": seo.get_store_description() or seo.default_store_description(),
		"share_image": settings.get("default_share_image") or "",
	}


def escape_like(value: str) -> str:
	return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def normalize_route(route: str | None) -> str:
	cleaned = cstr(route).strip().strip("/")
	if cleaned and INVALID_ROUTE_CHARS.search(cleaned):
		frappe.throw(
			frappe._("Page URL cannot contain spaces, #, ?, or backslashes."),
			exc=InvalidPageRouteError,
		)
	if "/" in cleaned:
		frappe.throw(
			frappe._("Page URL must be a single path segment without slashes."),
			exc=InvalidPageRouteError,
		)
	return cleaned


@frappe.whitelist()
def get_page_defaults() -> dict:
	"""Defaults for a new info page so its URL and SEO preview match production."""
	frappe.has_permission(PAGE_DOCTYPE, ptype="read", throw=True)
	return {
		"url_prefix": get_page_url_prefix(),
		"storefront_origin": get_storefront_origin(),
		"seo_defaults": get_page_seo_defaults(),
	}


@frappe.whitelist()
@frappe.read_only()
def get_pages(search: str | None = None, tab: str = "all") -> dict:
	"""The Pages list screen in one call."""
	frappe.has_permission(PAGE_DOCTYPE, ptype="read", throw=True)

	or_filters = None
	needle = cstr(search).strip()
	if needle:
		pattern = f"%{escape_like(needle)}%"
		or_filters = [["name", "like", pattern], ["route", "like", pattern]]

	# ponytail: the whole list comes back unpaged and the dashboard pages it client-side,
	# as the mock did; add start/page_length once a store keeps more than a screenful of pages
	all_pages = frappe.get_list(
		PAGE_DOCTYPE,
		or_filters=or_filters,
		fields=["name", "route", "published", "modified"],
		order_by="modified desc",
	)

	tab_counts = {
		"all": len(all_pages),
		"published": sum(bool(cint(row.published)) for row in all_pages),
		"unpublished": sum(not cint(row.published) for row in all_pages),
	}

	if tab == "published":
		pages = [row for row in all_pages if cint(row.published)]
	elif tab == "unpublished":
		pages = [row for row in all_pages if not cint(row.published)]
	else:
		pages = all_pages

	return {
		"pages": [
			{
				"name": row.name,
				"route": row.route,
				"url": get_page_url(row.route),
				"published": cint(row.published),
				"modified": row.modified,
			}
			for row in pages
		],
		"total": len(pages),
		"tab_counts": tab_counts,
		"url_prefix": get_page_url_prefix(),
		"storefront_origin": get_storefront_origin(),
	}


@frappe.whitelist()
@frappe.read_only()
def get_page(name: str) -> dict:
	"""Every field the page editor binds to."""
	return read_page(name)


def read_page(name: str) -> dict:
	frappe.has_permission(PAGE_DOCTYPE, ptype="read", throw=True)

	page = frappe.get_doc(PAGE_DOCTYPE, name)

	return {
		"name": cstr(page.name),
		"route": page.route,
		"url": get_page_url(page.route),
		"url_prefix": get_page_url_prefix(),
		"storefront_origin": get_storefront_origin(),
		"seo_defaults": get_page_seo_defaults(),
		"published": cint(page.published),
		"content": page.content,
		"meta_title": page.meta_title,
		"meta_description": page.meta_description,
		"og_image": page.og_image,
		"noindex": cint(page.noindex),
		"modified": page.modified,
	}


def throw_duplicate_title(existing: str) -> None:
	if frappe.db.get_value(PAGE_DOCTYPE, existing, "published"):
		message = frappe._("Another info page already uses this title.")
	else:
		message = frappe._(
			'"{0}" already exists as an unpublished info page. Open it from Info pages to edit and publish it.'
		).format(existing)
	frappe.throw(message, exc=DuplicatePageTitleError)


@frappe.whitelist(methods=["POST"])
def save_page(name: str | None = None, **fields) -> dict:
	"""Create a page, or update the one called `name`. Returns it in get_page's shape."""
	frappe.has_permission(PAGE_DOCTYPE, ptype="write" if name else "create", throw=True)

	title = cstr(fields.get("title") or "").strip()

	if name:
		page = frappe.get_doc(PAGE_DOCTYPE, name)
		# The doc name IS the page title, so retitling is a rename. The route is left alone:
		# it was published under the old title and renaming must not break the live link.
		if title and title != cstr(page.name):
			# Match titles case-insensitively across MariaDB and Postgres, ignoring this page itself.
			existing = find_name_ignoring_case(PAGE_DOCTYPE, title)
			if existing and existing != page.name:
				throw_duplicate_title(existing)
			frappe.rename_doc(PAGE_DOCTYPE, page.name, title)
			page = frappe.get_doc(PAGE_DOCTYPE, title)
	else:
		page = frappe.new_doc(PAGE_DOCTYPE)
		page.name = require_value(title, frappe._("Page title is required."))
		if existing := find_name_ignoring_case(PAGE_DOCTYPE, page.name):
			throw_duplicate_title(existing)

	for fieldname in EDITABLE_FIELDS:
		if fieldname not in fields:
			continue
		value = fields[fieldname]
		if fieldname == "route":
			value = normalize_route(value)
		page.set(fieldname, cint(value) if fieldname in CHECK_FIELDS else value)

	# ShopWebPage.before_save derives any blank route and throws DuplicatePageRouteError on collision.
	page.save()
	if not name:
		telemetry.capture("page_created")

	return read_page(page.name)


@frappe.whitelist(methods=["POST"])
def delete_page(name: str) -> None:
	frappe.has_permission(PAGE_DOCTYPE, ptype="delete", throw=True)

	frappe.delete_doc(PAGE_DOCTYPE, name)
