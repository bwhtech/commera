# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import frappe
from frappe.rate_limiter import rate_limit

from commera.core import retry_on_deadlock
from commera.orders.payments import (
	can_record_payment,
	payment_read_scope,
	require_payment_permission,
)
from commera.orders.refunds import (
	cancel_shopper_order,
	get_refund_status,
	make_refund_payment_entry,
)
from commera.utils import validate_document_access


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=30, seconds=60 * 60, user_based=True)
@retry_on_deadlock
def cancel_order(order_id: str):
	return cancel_shopper_order(order_id)


@frappe.whitelist(methods=["POST"])
@retry_on_deadlock
def create_refund_payment_entry(
	order_id: str, amount: float | None = None, expected_version: str | None = None
) -> str:
	"""Refund an order from the Sales Order form. Staff who may record payments only."""
	# The Desk dialog's bound is browser-side only; make_refund_payment_entry clamps for real.
	require_payment_permission(order_id)

	return make_refund_payment_entry(order_id, amount, expected_version=expected_version)


@frappe.whitelist(methods=["GET", "POST"])
def get_sales_order_refund_status(order_id: str):
	validate_document_access("Sales Order", order_id)
	status = get_refund_status(order_id, permitted_payments=payment_read_scope())
	status["precision"] = frappe.get_precision("Sales Order", "grand_total", status["currency"])
	for key in ("fully_refunded", "remaining_captured", "receipt", "receipt_conversion"):
		del status[key]
	return {**status, "can_record_payment": can_record_payment(order_id)}
