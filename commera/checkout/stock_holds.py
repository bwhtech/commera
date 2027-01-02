"""Holds finite stock for a checkout while its gateway payment is open.
A hold is consumed when the Sales Order submits, or released when the payment closes unpaid."""

from collections.abc import Callable
from typing import TypeVar

import frappe
from frappe.query_builder.functions import Sum
from frappe.utils import create_batch
from frappe.utils.data import add_to_date, cint, cstr, flt, now_datetime

from commera.platform.db import latest_committed_reads
from commera.platform.store_config import IN_CLAUSE_CHUNK_SIZE
from commera.storefront.cache import bump_stock, get_epoch_cached

T = TypeVar("T")

STOCK_HOLD_DOCTYPE = "Commera Stock Hold"
# A gateway call that never answered frees its stock after this.
STARTING_MINUTES = 3


def has_active_stock_holds() -> bool:
	hold = frappe.qb.DocType(STOCK_HOLD_DOCTYPE)
	return bool(
		get_epoch_cached(
			"active_stock_holds",
			(),
			("stock",),
			lambda: len(
				frappe.qb.from_(hold)
				.select(hold.name)
				.where(hold.gateway_payment_request.isnotnull() | (hold.expires_at > now_datetime()))
				.limit(1)
				.run()
			),
			ttl=300,
		)
	)


def get_stock_hold_qtys(
	item_codes: list[str], warehouse: str, *, exclude_quotation: str | None = None
) -> dict[str, float]:
	if not item_codes or not has_active_stock_holds():
		return {}

	hold = frappe.qb.DocType(STOCK_HOLD_DOCTYPE)
	held_by_item_code = {}
	now = now_datetime()
	for chunk in create_batch(list(item_codes), IN_CLAUSE_CHUNK_SIZE):
		query = (
			frappe.qb.from_(hold)
			.select(hold.item_code, Sum(hold.stock_qty).as_("stock_qty"))
			.where(
				(hold.warehouse == warehouse)
				& hold.item_code.isin(chunk)
				& (hold.gateway_payment_request.isnotnull() | (hold.expires_at > now))
			)
			.groupby(hold.item_code)
		)
		if exclude_quotation:
			query = query.where(hold.quotation != exclude_quotation)
		for row in query.run(as_dict=True):
			held_by_item_code[cstr(row.item_code)] = flt(row.stock_qty)
	return held_by_item_code


def lock_stock_hold_qtys(
	item_codes: list[str], warehouses: list[str], *, exclude_quotation: str | None = None
) -> dict[tuple[str, str], float]:
	hold = frappe.qb.DocType(STOCK_HOLD_DOCTYPE)
	query = (
		frappe.qb.from_(hold)
		.select(hold.warehouse, hold.item_code, hold.stock_qty)
		.where(
			hold.item_code.isin(item_codes)
			& hold.warehouse.isin(warehouses)
			& (hold.gateway_payment_request.isnotnull() | (hold.expires_at > now_datetime()))
		)
		.orderby(hold.item_code)
		.orderby(hold.warehouse)
		.for_update()
	)
	if exclude_quotation:
		query = query.where(hold.quotation != exclude_quotation)
	held = {}
	for row in query.run(as_dict=True):
		key = (row.warehouse, cstr(row.item_code))
		held[key] = held.get(key, 0.0) + flt(row.stock_qty)
	return held


def hold_quotation_stock(quotation) -> list[str]:
	"""Lock stock for this checkout and create holds before calling a gateway."""
	from commera.catalog.stock import get_shortfalls, get_stock_lines, lock_free_qtys
	from commera.checkout.stock import describe_shortfalls, refuse_shortfalls

	lines = get_quotation_stock_lines(quotation, get_stock_lines)
	if not lines:
		return []

	shortfalls = get_shortfalls(
		lines, lambda keys: lock_free_qtys("", keys, exclude_quotation=quotation.name)
	)
	refuse_shortfalls(describe_shortfalls(shortfalls))

	totals = {}
	for line in lines:
		key = (line.warehouse, cstr(line.item_code))
		totals[key] = totals.get(key, 0.0) + flt(line.stock_qty)

	expires_at = add_to_date(now_datetime(), minutes=STARTING_MINUTES)
	hold_names = [
		frappe.get_doc(
			{
				"doctype": STOCK_HOLD_DOCTYPE,
				"item_code": item_code,
				"warehouse": warehouse,
				"stock_qty": stock_qty,
				"quotation": quotation.name,
				"expires_at": expires_at,
			}
		)
		.insert(ignore_permissions=True)
		.name
		for (warehouse, item_code), stock_qty in sorted(totals.items())
		if flt(stock_qty) > 0
	]
	if hold_names:
		bump_stock()
		frappe.db.after_commit.add(bump_stock)
	return hold_names


def get_quotation_stock_lines(quotation, get_stock_lines) -> list:
	default_warehouse = frappe.get_cached_value("Commera Settings", "Commera Settings", "ecommerce_warehouse")
	lines = []
	for row in quotation.items:
		factor = flt(row.get("conversion_factor")) or 1
		stock_qty = flt(row.get("stock_qty")) or flt(row.qty) * factor
		lines.append(
			frappe._dict(
				item_code=row.item_code,
				item_name=row.get("item_name") or row.item_code,
				warehouse=row.get("warehouse") or default_warehouse,
				stock_qty=stock_qty,
				conversion_factor=factor,
				delivered_by_supplier=cint(row.get("delivered_by_supplier")),
			)
		)
	return get_stock_lines(lines)


def start_stock_held_payment(
	hold_names: list[str], ttl_minutes: int, create_payment_request: Callable[[], T]
) -> T:
	"""Open the payment with stock holds committed, so no bin lock is kept during the gateway call."""
	if not hold_names:
		return create_payment_request()
	frappe.db.commit()  # nosemgrep: frappe-manual-commit
	try:
		payment_request = create_payment_request()
		link_stock_holds(hold_names, payment_request.name, ttl_minutes)
		return payment_request
	except Exception:
		frappe.db.rollback()
		release_stock_holds({"name": ["in", hold_names]})
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		raise


@latest_committed_reads()
def link_stock_holds(hold_names: list[str], payment_request: str, ttl_minutes: int):
	hold = frappe.qb.DocType(STOCK_HOLD_DOCTYPE)
	(
		frappe.qb.update(hold)
		.set(hold.gateway_payment_request, payment_request)
		.set(hold.expires_at, add_to_date(now_datetime(), minutes=ttl_minutes))
		.where(hold.name.isin(hold_names))
	).run()


def release_stock_holds(filters: dict):
	# Deleted by name: a delete on another index also locks the gap where other checkouts insert.
	names = frappe.get_all(STOCK_HOLD_DOCTYPE, filters=filters, pluck="name")
	if names:
		with latest_committed_reads():
			frappe.db.delete(STOCK_HOLD_DOCTYPE, {"name": ["in", names]})
		bump_stock()
		frappe.db.after_commit.add(bump_stock)
