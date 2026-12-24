# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import frappe
from frappe.rate_limiter import rate_limit

from commera.orders.payments import (
	can_record_payment,
	payment_read_scope,
	require_payment_permission,
)
from commera.orders.refunds import (
	cancel_shopper_order,
	get_refund_status,
	make_refund_payment_entry,
	refund_order,
)
from commera.utils import validate_document_access


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=30, seconds=60 * 60, user_based=True)
def cancel_order(order_id: str):
	return cancel_shopper_order(order_id)


@frappe.whitelist(methods=["POST"])
def create_refund_payment_entry(
	order_id: str,
	amount: float | None = None,
	expected_version: str | None = None,
	gateway_amount: float | None = None,
	gift_card_allocations: list | str | None = None,
	refund_as_gift_card: int | bool = 0,
	sales_order_items: list[str] | str | None = None,
) -> str:
	"""Refund an order from the Sales Order form. Staff who may record payments only."""
	# The Desk dialog's bound is browser-side only; refund_order clamps for real.
	require_payment_permission(order_id)

	return make_refund_payment_entry(
		order_id,
		amount,
		expected_version=expected_version,
		gateway_amount=gateway_amount,
		gift_card_allocations=gift_card_allocations,
		refund_as_gift_card=refund_as_gift_card,
		sales_order_items=sales_order_items,
	)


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
	"""Execute a single-tender, split-tender, or refund-as-new-gift-card order refund."""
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
def get_sales_order_refund_status(order_id: str):
	validate_document_access("Sales Order", order_id)
	status = get_refund_status(order_id, permitted_payments=payment_read_scope())
	status["precision"] = frappe.get_precision("Sales Order", "grand_total", status["currency"])
	for key in ("fully_refunded", "remaining_captured", "receipt", "receipt_conversion", "tenders"):
		del status[key]
	return {**status, "can_record_payment": can_record_payment(order_id)}
