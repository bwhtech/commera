# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import frappe
from frappe.rate_limiter import rate_limit

from commera.orders.access import validate_document_access
from commera.orders.payments import can_record_payment, payment_read_scope, require_payment_permission
from commera.orders.refunds import (
	get_refund_precision,
	get_refund_status,
	get_staff_cancellation,
	refund_order,
)
from commera.orders.returns import return_items as execute_return_items
from commera.platform.db import retry_on_deadlock


# No @retry_on_deadlock: the gateway payout commits partway, so a second run could pay the shopper twice.
@frappe.whitelist(methods=["POST"])
def create_order_refund(
	order_id: str,
	amount: float | None = None,
	expected_version: str | None = None,
	gateway_amount: float | None = None,
	gift_card_allocations: list | str | None = None,
	refund_as_gift_card: int | bool = 0,
	sales_order_items: list[str] | str | None = None,
) -> dict:
	# Browser bounds are advisory only; refund_order clamps and locks for real.
	require_payment_permission(order_id)
	return refund_order(
		order_id,
		amount,
		expected_version=expected_version,
		gateway_amount=gateway_amount,
		gift_card_allocations=gift_card_allocations,
		refund_as_gift_card=refund_as_gift_card,
		sales_order_items=sales_order_items,
	)


@frappe.whitelist(methods=["GET", "POST"])
@frappe.read_only()
def get_sales_order_refund_status(order_id: str):
	validate_document_access("Sales Order", order_id)
	status = get_refund_status(order_id, permitted_payments=payment_read_scope())
	status["precision"] = get_refund_precision(status["currency"])
	status["cancellation"] = get_staff_cancellation(order_id, status)
	for key in (
		"fully_refunded",
		"remaining_captured",
		"receipt",
		"receipt_conversion",
		"tenders",
		"reissue_tenders",
	):
		del status[key]
	return {**status, "can_record_payment": can_record_payment(order_id)}


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=60, seconds=60 * 60, user_based=True)
@retry_on_deadlock
def return_items(sales_order_id: str, items: list | str):
	return execute_return_items(sales_order_id, items)
