"""Shared Shop Web Page constants and canonical URL helpers."""

from __future__ import annotations

from frappe.utils.data import cstr

PAGE_DOCTYPE = "Shop Web Page"


def get_page_url_prefix() -> str:
	# Canonical storefront URL: the default storefront language sits at the root with no prefix.
	return "/page/"


def get_page_url(route: str | None) -> str | None:
	return f"{get_page_url_prefix()}{cstr(route)}" if route else None
