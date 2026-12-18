"""Sandbox protection hooks active only when commera_demo_mode is enabled in site_config."""

from __future__ import annotations

import os
from urllib.parse import unquote

import frappe
from frappe import _
from frappe.utils import cint

from commera.demo import (
	DEMO_COMPANY_NAME,
	DEMO_THEME_COOKIE,
	DEMO_THEMES_META,
	PROTECTED_DEMO_USERS,
	is_demo_mode,
)

SHIPPED_DEMO_THEMES = frozenset(item["name"] for item in DEMO_THEMES_META)
DEMO_BAR_SCRIPT = "js/commera-demo-bar.js"


def get_demo_bar_version() -> int:
	path = frappe.get_app_path("commera", "public", DEMO_BAR_SCRIPT)
	return int(os.path.getmtime(path)) if os.path.isfile(path) else 1


def get_demo_storefront_head_html() -> str:
	if not is_demo_mode():
		return ""
	version = get_demo_bar_version()
	return (
		'<meta name="robots" content="noindex, nofollow">'
		f'<script defer src="/assets/commera/{DEMO_BAR_SCRIPT}?v={version}" '
		'data-commera-demo-bar="storefront"></script>'
	)


def get_requested_demo_theme() -> str | None:
	"""Read a per-visitor demo theme from query param or cookie when demo mode is enabled."""
	if not is_demo_mode():
		return None
	request = getattr(frappe.local, "request", None)
	if not request:
		return None
	candidate = unquote(request.args.get("preview_theme") or request.cookies.get(DEMO_THEME_COOKIE) or "").strip()
	if not candidate or candidate == "Shop Base Theme":
		return None
	if frappe.db.exists("Shop Theme", candidate):
		return candidate
	return None


def _is_system_bypass() -> bool:
	return bool(
		not is_demo_mode()
		or frappe.flags.in_install
		or frappe.flags.in_migrate
		or frappe.flags.in_patch
		or frappe.flags.in_test
		or frappe.flags.get("demo_seed_bypass")
		or frappe.session.user == "Administrator"
	)


def guard_protected_user(doc, method=None):
	if _is_system_bypass() or doc.name not in PROTECTED_DEMO_USERS:
		return
	if method == "on_trash":
		frappe.throw(_("Demo sandbox accounts cannot be deleted."), frappe.PermissionError)
	if doc.is_new():
		return
	if not cint(doc.enabled):
		frappe.throw(_("Demo sandbox accounts cannot be disabled."), frappe.PermissionError)
	if doc.get("new_password") or getattr(doc, "__new_password", None):
		frappe.throw(_("Demo sandbox account passwords are locked."), frappe.PermissionError)
	before = doc.get_doc_before_save()
	if before and doc.email != before.email:
		frappe.throw(_("Demo sandbox account emails cannot be changed."), frappe.PermissionError)


def guard_protected_company(doc, method=None):
	if _is_system_bypass():
		return
	if doc.name == DEMO_COMPANY_NAME:
		frappe.throw(_("The demo store company cannot be deleted."), frappe.PermissionError)


def guard_protected_theme(doc, method=None):
	if _is_system_bypass():
		return
	if doc.name in SHIPPED_DEMO_THEMES:
		frappe.throw(_("Built-in demo themes cannot be deleted."), frappe.PermissionError)


def guard_email_account(doc, method=None):
	if _is_system_bypass():
		return
	if cint(doc.enable_outgoing):
		frappe.throw(_("Outgoing email is disabled in the public demo sandbox."), frappe.PermissionError)


def guard_custom_script(doc, method=None):
	if _is_system_bypass():
		return
	frappe.throw(_("Custom server and client scripts are disabled in the public demo sandbox."), frappe.PermissionError)
