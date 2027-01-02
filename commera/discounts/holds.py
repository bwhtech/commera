"""Keeps the uses, budget, and first-order claim of a limited discount for a checkout that is at a gateway.
A hold is a row. It goes when an order uses it, or when the payment closes unpaid."""

from collections.abc import Callable
from typing import TypeVar

import frappe
from frappe.utils.data import add_to_date, now_datetime

from commera.platform.db import latest_committed_reads

T = TypeVar("T")

HOLD_DOCTYPE = "Commera Discount Hold"
# A gateway call that never answered frees its discount after this.
STARTING_MINUTES = 3
FIRST_ORDER = "First Order"


def get_holds(cart, filters: dict | None = None, *, for_update: bool = False) -> list[frappe._dict]:
	"""What other checkouts hold now. A checkout's own hold never counts against it."""
	if cart.doc.flags.commera_ignore_holds:
		return []
	hold = frappe.qb.DocType(HOLD_DOCTYPE)
	query = (
		frappe.qb.from_(hold)
		.select(
			hold.discount, hold.code, hold.quotation, hold.base_amount, hold.customer, hold.email, hold.phone
		)
		.where(hold.gateway_payment_request.isnotnull() | (hold.expires_at > now_datetime()))
	)
	for field, value in (filters or {}).items():
		query = query.where(hold[field].isin(value) if isinstance(value, list) else hold[field] == value)
	if for_update:
		query = query.for_update()
	holds = query.run(as_dict=True)
	if not holds:
		return []
	own_quotation = cart.quotation_name
	return [row for row in holds if row.quotation != own_quotation]


def is_held_by_same_shopper(cart, holds: list) -> bool:
	return any(
		value and value == row[field]
		for row in holds
		for field, value in (("customer", cart.customer), ("email", cart.email), ("phone", cart.phone))
	)


def get_first_order_discounts() -> list[str]:
	return frappe.get_all("Commera Discount", {"eligibility": FIRST_ORDER}, pluck="name")


def add_holds(quotation_name: str, cart, amounts: dict[tuple[str, str | None], float]) -> list[str]:
	return [
		frappe.get_doc(
			{
				"doctype": HOLD_DOCTYPE,
				"discount": discount,
				"code": code,
				"quotation": quotation_name,
				"base_amount": base_amount,
				"expires_at": add_to_date(now_datetime(), minutes=STARTING_MINUTES),
				"customer": cart.customer,
				"email": cart.email,
				"phone": cart.phone,
			}
		)
		.insert(ignore_permissions=True)
		.name
		for (discount, code), base_amount in amounts.items()
	]


def start_held_payment(hold_names: list[str], ttl_minutes: int, create_payment_request: Callable[[], T]) -> T:
	"""Open the payment with the holds committed, so no lock is kept during the gateway call."""
	if not hold_names:
		return create_payment_request()
	frappe.db.commit()  # nosemgrep: frappe-manual-commit
	try:
		payment_request = create_payment_request()
		link_holds(hold_names, payment_request.name, ttl_minutes)
		return payment_request
	except Exception:
		# PostgreSQL refuses every query after a failed one until the transaction is rolled back.
		frappe.db.rollback()
		release_holds({"name": ["in", hold_names]})
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		raise


@latest_committed_reads()
def link_holds(hold_names: list[str], payment_request: str, ttl_minutes: int):
	hold = frappe.qb.DocType(HOLD_DOCTYPE)
	(
		frappe.qb.update(hold)
		.set(hold.gateway_payment_request, payment_request)
		.set(hold.expires_at, add_to_date(now_datetime(), minutes=ttl_minutes))
		.where(hold.name.isin(hold_names))
	).run()


def release_holds(filters: dict):
	# Deleted by name: a delete on another index also locks the gap where other checkouts insert.
	names = frappe.get_all(HOLD_DOCTYPE, filters=filters, pluck="name")
	if names:
		with latest_committed_reads():
			frappe.db.delete(HOLD_DOCTYPE, {"name": ["in", names]})
