# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

"""Opt-in hosting hooks for running Commera mounted behind a Control plane.

When no hosting app registers these hooks, every check falls back to stock Commera behavior.
"""

import frappe

from commera.roles import is_commera_admin

MOUNT_HEADERS = ("X-Commera-Mount", "X-FP-Mount")
SYSTEM_MANAGER = "System Manager"


def is_mounted() -> bool:
	"""True when the edge proxy serves this request under a Control plane mount prefix."""
	request = getattr(frappe.local, "request", None)
	if not request:
		return False
	return any(request.headers.get(header) for header in MOUNT_HEADERS)


def is_isolated() -> bool:
	"""True when this Store runs on a shared host without Desk, System Manager, or Studio plugins."""
	if is_mounted():
		return True
	return any(frappe.get_attr(method)() for method in frappe.get_hooks("commera_is_isolated"))


def get_dashboard_boot() -> dict:
	"""Host configuration merged from `commera_dashboard_boot` hooks; empty on stock sites."""
	boot: dict = {}
	for method in frappe.get_hooks("commera_dashboard_boot"):
		boot.update(frappe.get_attr(method)() or {})
	return boot


def get_mount_prefix() -> str:
	"""Normalized mount prefix such as `/s/acme`, or empty string when not mounted."""
	mount = (get_dashboard_boot().get("mount") or "").strip()
	if not mount:
		request = getattr(frappe.local, "request", None)
		if request:
			for header in MOUNT_HEADERS:
				if value := (request.headers.get(header) or "").strip():
					mount = value
					break
	return mount.rstrip("/")


def can_manage_isolated_store(user: str | None = None) -> bool:
	if not is_isolated():
		return False
	return is_commera_admin(user) or SYSTEM_MANAGER in frappe.get_roles(user)


def can_run_onboarding(user: str | None = None) -> bool:
	if SYSTEM_MANAGER in frappe.get_roles(user):
		return True
	return can_manage_isolated_store(user)


def can_publish_storefront(user: str | None = None) -> bool:
	if SYSTEM_MANAGER in frappe.get_roles(user):
		return True
	return can_manage_isolated_store(user)


def can_manage_store_owner_settings(user: str | None = None) -> bool:
	"""System Manager always; Commera Admin when running isolated without Desk or System Manager."""
	if SYSTEM_MANAGER in frappe.get_roles(user):
		return True
	return can_manage_isolated_store(user)


def require_onboarding_permission() -> None:
	if not can_run_onboarding():
		frappe.throw(frappe._("You do not have permission to complete store setup."), frappe.PermissionError)


def require_publish_permission() -> None:
	if not can_publish_storefront():
		frappe.throw(frappe._("You do not have permission to publish this storefront."), frappe.PermissionError)


def require_store_owner_permission() -> None:
	if not can_manage_store_owner_settings():
		frappe.only_for(SYSTEM_MANAGER)
