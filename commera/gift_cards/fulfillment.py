# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

"""Idempotent digital gift card issuance on paid orders."""

from __future__ import annotations

import frappe
from frappe.utils.data import add_days, cint, cstr, flt, today

from commera.emails.notifications import get_order_recipient
from commera.gift_cards import ledger
from commera.gift_cards.checkout import get_gift_card_item_codes
from commera.gift_cards.queries import GIFT_CARD_DOCTYPE
from commera.gift_cards.recipient import validate_recipient_attributes
from commera.orders.invoicing import get_order_due
from commera.orders.status import update_sales_order_ecommerce_status
from commera.platform.db import latest_committed_reads
from commera.platform.session import system_user_session


def is_order_paid_for_gift_cards(sales_order) -> bool:
	"""Paid orders have zero remaining due (covered by payments or a 100% discounted total)."""
	if cint(sales_order.docstatus) != 1:
		return False
	if flt(get_order_due(sales_order), ledger.get_currency_precision(sales_order.currency)) <= 0:
		return True
	return bool(
		frappe.db.exists(
			"Sales Invoice",
			{
				"docstatus": 1,
				"is_return": 0,
				"outstanding_amount": ("<=", 0),
				"name": (
					"in",
					frappe.get_all(
						"Sales Invoice Item",
						filters={"sales_order": sales_order.name, "docstatus": 1},
						pluck="parent",
					)
					or [""],
				),
			},
		)
	)


def fulfill_order_gift_cards(sales_order_name: str, *, require_paid: bool = True) -> list[str]:
	"""Idempotently issue one Commera Gift Card per purchased gift card unit on a paid Sales Order."""
	with latest_committed_reads():
		if not frappe.db.get_value("Sales Order", sales_order_name, "name", for_update=True):
			return []
		# Locked too: a plain read could return the order as it was before a concurrent commit.
		sales_order = frappe.get_doc("Sales Order", sales_order_name, for_update=True)
	if cint(sales_order.docstatus) != 1:
		return []
	if require_paid and not is_order_paid_for_gift_cards(sales_order):
		return []

	gift_card_codes = get_gift_card_item_codes([row.item_code for row in sales_order.items if row.item_code])
	gift_card_rows = [
		row
		for row in sales_order.items
		if cint(row.get("commera_is_gift_card")) or cstr(row.item_code) in gift_card_codes
	]
	if not gift_card_rows:
		return []

	item_meta = get_gift_card_item_metadata([row.item_code for row in gift_card_rows])
	existing_units = get_existing_order_units(sales_order.name)
	purchaser_email = get_order_recipient(sales_order)
	precision = ledger.get_currency_precision(sales_order.currency)
	created_cards: list[str] = []

	# Shopper checkout and background order confirmation run without direct Gift Card create rights.
	with system_user_session():
		for row in gift_card_rows:
			qty = cint(row.qty)
			if qty <= 0:
				continue
			meta = item_meta.get(cstr(row.item_code), frappe._dict())
			recipient = validate_recipient_attributes(
				row.get("custom_line_attributes"), require_future_window=False
			)
			face_value = get_line_face_value(row, precision)
			expires_on = get_purchased_expiry_date(recipient, cint(meta.commera_gift_card_expiry_days))
			for unit_index in range(1, qty + 1):
				if (cstr(row.name), unit_index) in existing_units:
					continue
				result = ledger.issue(
					initial_value=face_value,
					currency=sales_order.currency,
					company=sales_order.company,
					source="Purchased",
					customer=sales_order.customer,
					purchaser_email=purchaser_email,
					expires_on=expires_on,
					send_to_recipient=recipient["send_to_recipient"],
					recipient_name=recipient["recipient_name"],
					recipient_email=recipient["recipient_email"],
					recipient_message=recipient["recipient_message"],
					send_on=recipient["send_on"],
					recipient_timezone_offset=recipient["recipient_timezone_offset"],
					scheduled_send_at=recipient["scheduled_send_at"],
					template_suffix=meta.commera_gift_card_template_suffix,
					sales_order=sales_order.name,
					sales_order_item=row.name,
					item_code=row.item_code,
					unit_index=unit_index,
					post_gl=0,
					idempotency_key=f"so:{sales_order.name}:{row.name}:{unit_index}",
				)
				card_name = result["gift_card"]["name"]
				existing_units.add((cstr(row.name), unit_index))
				created_cards.append(card_name)

	update_sales_order_ecommerce_status(sales_order.name)
	if created_cards:
		frappe.enqueue(
			"commera.gift_cards.emails.send_gift_card_purchase_emails",
			gift_card_names=created_cards,
			queue="short",
			enqueue_after_commit=True,
		)
	return created_cards


def fulfill_paid_order_gift_cards(sales_order_name: str) -> list[str]:
	"""Issue now, but never undo the paid order: a failure is logged and retried in the background."""
	savepoint = f"gc_fulfill_{frappe.generate_hash(length=8)}"
	frappe.db.savepoint(savepoint)
	try:
		return fulfill_order_gift_cards(sales_order_name)
	except frappe.QueryDeadlockError:
		# The database already rolled back the whole transaction, so the caller has to start again.
		raise
	except Exception:
		frappe.db.rollback(save_point=savepoint)
		frappe.log_error(
			title="Gift card fulfillment failed",
			reference_doctype="Sales Order",
			reference_name=sales_order_name,
		)
		frappe.enqueue(
			"commera.gift_cards.fulfillment.fulfill_order_gift_cards",
			sales_order_name=sales_order_name,
			queue="short",
			job_id=f"commera-gc-fulfill-retry::{sales_order_name}",
			deduplicate=True,
			enqueue_after_commit=True,
		)
		return []


def on_order_confirmed(sales_order_name: str) -> None:
	"""`commera_order_confirmed` handler: enqueue idempotent digital fulfillment for paid gift card orders."""
	if not cint(frappe.db.get_value("Sales Order", sales_order_name, "commera_contains_gift_card")):
		return
	frappe.enqueue(
		"commera.gift_cards.fulfillment.fulfill_order_gift_cards",
		sales_order_name=sales_order_name,
		queue="short",
		job_id=f"commera-gc-fulfill::{sales_order_name}",
		deduplicate=True,
	)


def get_purchased_expiry_date(recipient: dict, expiry_days: int):
	"""A scheduled gift's validity starts on its send date, not on the day it was bought."""
	if expiry_days <= 0:
		return None
	is_scheduled = recipient["scheduled_send_at"] and recipient["send_on"]
	return add_days(recipient["send_on"] if is_scheduled else today(), expiry_days)


def get_line_face_value(row, precision: int = 2) -> float:
	"""Purchased gift cards always carry full denomination face value even when a targeted promo applied."""
	list_rate = flt(row.price_list_rate)
	return flt(list_rate if list_rate > 0 else row.rate, precision)


def get_gift_card_item_metadata(item_codes: list[str]) -> dict[str, frappe._dict]:
	unique_codes = list(dict.fromkeys(cstr(code) for code in item_codes if code))
	if not unique_codes:
		return {}
	rows = frappe.get_all(
		"Item",
		filters={"name": ("in", unique_codes)},
		fields=["name", "commera_gift_card_expiry_days", "commera_gift_card_template_suffix"],
	)
	return {cstr(row.name): row for row in rows}


def get_existing_order_units(sales_order_name: str) -> set[tuple[str, int]]:
	rows = frappe.get_all(
		GIFT_CARD_DOCTYPE,
		filters={"sales_order": sales_order_name},
		fields=["sales_order_item", "unit_index"],
	)
	return {(cstr(row.sales_order_item), cint(row.unit_index)) for row in rows}
