# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt
"""Whitelisted admin endpoints for order fulfilment, package lifecycle, and manual payments."""

import frappe
from frappe.rate_limiter import rate_limit
from frappe.utils.data import cstr, flt

from commera.orders.fulfilment_actions import (
	add_items_to_package,
	cancel_shipped_package,
	deliver_package,
	fail_package_delivery,
	fulfil_draft_package,
	fulfil_order_items,
	put_package_on_hold,
	record_package_label_printed,
	release_held_package,
	remove_items_from_package,
	split_order_package,
	start_packing_package,
	unpack_draft_package,
	update_package_tracking,
)
from commera.orders.invoicing import book_order_payment
from commera.orders.payments import require_payment_permission
from commera.platform import telemetry
from commera.platform.db import retry_on_deadlock
from commera.platform.request_keys import run_once_per_request_key


@frappe.whitelist(methods=["POST"])
@retry_on_deadlock
def mark_processing(sales_order: str, items: str | list | None = None):
	"""Move selected (or all) unshipped items into a new Packing package (Draft Delivery Note)."""
	frappe.has_permission("Sales Order", doc=sales_order, ptype="read", throw=True)
	frappe.has_permission("Delivery Note", ptype="create", throw=True)
	return start_packing_package(sales_order, items)


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=120, seconds=60, user_based=True)
@retry_on_deadlock
def fulfil_items(sales_order: str, items: str | list | None = None, request_key: str | None = None):
	"""Ship selected (or all) unshipped items straight away into a new Shipped package."""
	frappe.has_permission("Sales Order", doc=sales_order, ptype="submit", throw=True)
	frappe.has_permission("Delivery Note", ptype="create", throw=True)
	frappe.has_permission("Delivery Note", ptype="submit", throw=True)

	def ship():
		result = fulfil_order_items(sales_order, items)
		telemetry.capture("order_fulfilled")
		return result

	return run_once_per_request_key(
		"fulfil_items", request_key, [sales_order, frappe.parse_json(items)], ship
	)


@frappe.whitelist(methods=["POST"])
@retry_on_deadlock
def add_to_package(sales_order: str, delivery_note: str, items: str | list | None = None):
	"""Add selected (or all) unshipped items to an existing Packing package."""
	frappe.has_permission("Sales Order", doc=sales_order, ptype="read", throw=True)
	frappe.has_permission("Delivery Note", doc=delivery_note, ptype="write", throw=True)
	return add_items_to_package(sales_order, delivery_note, items)


@frappe.whitelist(methods=["POST"])
@retry_on_deadlock
def split_package(sales_order: str, delivery_note: str, items: str | list):
	"""Move selected items from a Packing package into a new Packing package."""
	frappe.has_permission("Sales Order", doc=sales_order, ptype="read", throw=True)
	frappe.has_permission("Delivery Note", doc=delivery_note, ptype="write", throw=True)
	frappe.has_permission("Delivery Note", ptype="create", throw=True)
	return split_order_package(sales_order, delivery_note, items)


@frappe.whitelist(methods=["POST"])
@retry_on_deadlock
def remove_from_package(sales_order: str, delivery_note: str, items: str | list):
	"""Remove selected items from a Packing package back to To ship (unpacking if all removed)."""
	frappe.has_permission("Sales Order", doc=sales_order, ptype="read", throw=True)
	frappe.has_permission("Delivery Note", doc=delivery_note, ptype="write", throw=True)
	return remove_items_from_package(sales_order, delivery_note, items)


@frappe.whitelist(methods=["POST"])
@retry_on_deadlock
def mark_package_fulfilled(sales_order: str, delivery_note: str):
	"""Submit a Packing package's Draft Delivery Note to mark it Shipped."""
	frappe.has_permission("Delivery Note", doc=delivery_note, ptype="submit", throw=True)
	result = fulfil_draft_package(sales_order, delivery_note)
	telemetry.capture("order_fulfilled")
	return result


@frappe.whitelist(methods=["POST"])
@retry_on_deadlock
def unpack_package(sales_order: str, delivery_note: str):
	"""Delete a Packing package (Draft Delivery Note) so its items return to To ship."""
	frappe.has_permission("Delivery Note", doc=delivery_note, ptype="delete", throw=True)
	return unpack_draft_package(sales_order, delivery_note)


@frappe.whitelist(methods=["POST"])
@retry_on_deadlock
def cancel_package_fulfilment(sales_order: str, delivery_note: str):
	"""Cancel a Shipped package's Delivery Note so its items return to To ship."""
	frappe.has_permission("Delivery Note", doc=delivery_note, ptype="cancel", throw=True)
	return cancel_shipped_package(sales_order, delivery_note)


@frappe.whitelist(methods=["POST"])
@retry_on_deadlock
def hold_package(sales_order: str, delivery_note: str, reason: str, note: str | None = None):
	"""Put a Processing or Fulfilled package on hold without blocking the Sales Order."""
	frappe.has_permission("Delivery Note", doc=delivery_note, ptype="write", throw=True)
	return put_package_on_hold(sales_order, delivery_note, reason, note)


@frappe.whitelist(methods=["POST"])
@retry_on_deadlock
def release_package_hold(sales_order: str, delivery_note: str):
	"""Release a package's hold and restore it to Processing or Fulfilled."""
	frappe.has_permission("Delivery Note", doc=delivery_note, ptype="write", throw=True)
	return release_held_package(sales_order, delivery_note)


@frappe.whitelist(methods=["POST"])
@retry_on_deadlock
def set_package_tracking(
	sales_order: str,
	delivery_note: str,
	courier: str,
	number: str,
	url: str | None = None,
	notify: int | bool = False,
):
	"""Add or edit courier tracking details on a fulfilled or delivered package."""
	frappe.has_permission("Delivery Note", doc=delivery_note, ptype="write", throw=True)
	return update_package_tracking(sales_order, delivery_note, courier, number, url, notify)


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=120, seconds=60, user_based=True)
@retry_on_deadlock
def mark_package_delivered(
	sales_order: str,
	delivery_note: str,
	collected: str | None = None,
	amount: float | None = None,
	request_key: str | None = None,
):
	"""Mark a fulfilled package delivered, optionally recording COD collection."""
	if collected in ("cash", "upi"):
		require_payment_permission(sales_order)
	frappe.has_permission("Delivery Note", doc=delivery_note, ptype="write", throw=True)
	return run_once_per_request_key(
		"mark_package_delivered",
		request_key,
		[sales_order, delivery_note, collected or "no", None if amount is None else flt(amount)],
		lambda: deliver_package(sales_order, delivery_note, collected, amount),
	)


@frappe.whitelist(methods=["POST"])
@retry_on_deadlock
def mark_package_not_delivered(sales_order: str, delivery_note: str):
	"""Move a delivered package back to Fulfilled."""
	frappe.has_permission("Delivery Note", doc=delivery_note, ptype="write", throw=True)
	return fail_package_delivery(sales_order, delivery_note)


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=120, seconds=60, user_based=True)
@retry_on_deadlock
def record_payment(
	sales_order: str,
	amount: float,
	method: str = "Cash",
	request_key: str | None = None,
	expected_due: float | None = None,
):
	"""Record money received outside checkout (COD, UPI, bank transfer, courier remittance)."""
	require_payment_permission(sales_order)
	return run_once_per_request_key(
		"record_payment",
		request_key,
		[sales_order, flt(amount), cstr(method).strip() or "Cash"],
		lambda: book_order_payment(sales_order, amount, method, expected_due),
	)


@frappe.whitelist(methods=["POST"])
@retry_on_deadlock
def record_label_printed(
	sales_order: str,
	delivery_note: str,
	paper_size: str | None = None,
	revision: str | None = None,
):
	"""Record that a shipping label was printed for a package."""
	frappe.has_permission("Delivery Note", doc=delivery_note, ptype="write", throw=True)
	return record_package_label_printed(sales_order, delivery_note, paper_size, revision)
