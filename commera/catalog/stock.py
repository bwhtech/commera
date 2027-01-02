"""What a shopper can buy now: warehouse stock less reservations, in sales units."""

from math import floor

import frappe
from frappe.query_builder.functions import Coalesce, Sum
from frappe.utils import cint, create_batch, cstr, flt

from commera.catalog.base_prices import get_sales_units
from commera.checkout.stock_holds import get_stock_hold_qtys, lock_stock_hold_qtys
from commera.platform.db import latest_committed_reads
from commera.platform.store_config import IN_CLAUSE_CHUNK_SIZE
from commera.sdk import STORE_ORDER_TYPE
from commera.storefront.cache import bump_stock

LOW_STOCK_THRESHOLD = 5


def get_available_stock(item_code, warehouse):
	return get_available_stocks([item_code], warehouse)[cstr(item_code)]


def get_available_stocks(item_codes, warehouse, *, exclude_quotation: str | None = None):
	"""Sellable qty per item code — one joined Item+Bin query (plus POS and unconfirmed order checks only when any exist)."""
	if not warehouse:
		warehouse = "website_warehouse"
	if not item_codes:
		return {}

	item_codes = list(dict.fromkeys(cstr(item_code) for item_code in item_codes))
	item_doctype = frappe.qb.DocType("Item")
	bin_doctype = frappe.qb.DocType("Bin")
	row_by_item_code = {}
	for item_code_chunk in create_batch(item_codes, IN_CLAUSE_CHUNK_SIZE):
		rows = (
			frappe.qb.from_(item_doctype)
			.left_join(bin_doctype)
			.on((bin_doctype.item_code == item_doctype.name) & (bin_doctype.warehouse == warehouse))
			.select(
				item_doctype.name.as_("item_code"),
				item_doctype.is_stock_item,
				item_doctype.delivered_by_supplier,
				item_doctype.commera_is_gift_card,
				bin_doctype.actual_qty,
				bin_doctype.reserved_qty,
			)
			.where(item_doctype.name.isin(item_code_chunk))
		).run(as_dict=True)
		row_by_item_code.update({cstr(row.item_code): row for row in rows})

	pos_reserved_by_item_code = get_pos_reserved_qtys(item_codes, warehouse)
	held_by_item_code = get_held_qtys(item_codes, warehouse)
	stock_held_by_item_code = get_stock_hold_qtys(item_codes, warehouse, exclude_quotation=exclude_quotation)
	sales_unit_factors = get_sales_unit_factors(item_codes)

	stock_by_item_code = {}
	for item_code in item_codes:
		row = row_by_item_code.get(item_code)
		actual_qty = (
			flt(row.actual_qty if row else 0)
			- flt(row.reserved_qty if row else 0)
			- flt(pos_reserved_by_item_code.get(item_code))
			- flt(held_by_item_code.get(item_code))
			- flt(stock_held_by_item_code.get(item_code))
		)
		if factor := sales_unit_factors.get(item_code):
			# The cart counts sales units, so only whole ones in stock can be sold: 5 Nos make no Box of 12.
			actual_qty = floor(flt(actual_qty / factor, 6))
		unlimited = bool(row and is_sold_without_stock(row))
		stock_by_item_code[item_code] = {
			"stock_qty": actual_qty,
			"in_stock": int(unlimited or actual_qty > 0),
			"unlimited": int(unlimited),
		}
	return stock_by_item_code


def is_sold_without_stock(item) -> bool:
	return bool(
		cint(item.delivered_by_supplier) or not cint(item.is_stock_item) or cint(item.commera_is_gift_card)
	)


def get_sales_unit_factors(item_codes: list[str]) -> dict[str, float]:
	"""Stock units in one sales unit, for each item sold in a UOM other than its stock UOM."""
	from erpnext.stock.get_item_details import get_conversion_factor

	factors = {}
	for item_code, sales_uom in get_sales_units(item_codes).items():
		factor = flt(get_conversion_factor(item_code, sales_uom).get("conversion_factor"))
		if factor > 0 and factor != 1:
			factors[item_code] = factor
	return factors


def get_quantity_available(stock_detail: dict) -> float | None:
	return None if stock_detail.get("unlimited") else flt(stock_detail.get("stock_qty"))


def has_open_pos_invoices() -> bool:
	from commera.storefront.cache import get_epoch_cached

	return bool(
		get_epoch_cached(
			"open_pos_invoices",
			(),
			("stock",),
			lambda: int(
				bool(frappe.db.exists("POS Invoice", {"status": ["in", ["Paid", "Return"]], "docstatus": 1}))
			),
			ttl=300,
		)
	)


def clear_pos_invoice_cache(*_args, **_kwargs):
	bump_stock()


def get_pos_reserved_qtys(item_codes, warehouse):
	if not item_codes or not has_open_pos_invoices():
		return {}

	p_inv = frappe.qb.DocType("POS Invoice")
	p_item = frappe.qb.DocType("POS Invoice Item")

	reserved_by_item_code = {}
	for item_code_chunk in create_batch(list(item_codes), IN_CLAUSE_CHUNK_SIZE):
		rows = (
			frappe.qb.from_(p_inv)
			.from_(p_item)
			.select(p_item.item_code, Sum(p_item.stock_qty).as_("stock_qty"))
			.where(
				(p_inv.name == p_item.parent)
				& (p_inv.status.isin(["Paid", "Return"]))
				& (p_item.docstatus == 1)
				& (p_item.item_code.isin(item_code_chunk))
				& (p_item.warehouse == warehouse)
			)
			.groupby(p_item.item_code)
		).run(as_dict=True)
		reserved_by_item_code.update({cstr(row.item_code): flt(row.stock_qty) for row in rows})

	return reserved_by_item_code


def is_unconfirmed_order(sales_order):
	return (
		(sales_order.status == "Draft")
		& (sales_order.docstatus == 0)
		& (sales_order.order_type == STORE_ORDER_TYPE)
		& (Coalesce(sales_order.custom_order_access_key, "") != "")
	)


def has_unconfirmed_orders() -> bool:
	from commera.storefront.cache import get_epoch_cached

	sales_order = frappe.qb.DocType("Sales Order")
	return bool(
		get_epoch_cached(
			"unconfirmed_orders",
			(),
			("stock",),
			lambda: len(
				frappe.qb.from_(sales_order)
				.select(sales_order.name)
				.where(is_unconfirmed_order(sales_order))
				.limit(1)
				.run()
			),
			ttl=300,
		)
	)


def get_held_lines_query():
	sales_order = frappe.qb.DocType("Sales Order")
	line = frappe.qb.DocType("Sales Order Item")
	return (
		frappe.qb.from_(line)
		.join(sales_order)
		.on(sales_order.name == line.parent)
		.where(is_unconfirmed_order(sales_order) & (Coalesce(line.delivered_by_supplier, 0) == 0))
	)


def get_held_qty_query(warehouse: str):
	line = frappe.qb.DocType("Sales Order Item")
	return (
		get_held_lines_query()
		.select(line.item_code, Sum(line.stock_qty).as_("stock_qty"))
		.where(line.warehouse == warehouse)
		.groupby(line.item_code)
	)


def get_held_qtys(item_codes, warehouse) -> dict[str, float]:
	if not item_codes or not has_unconfirmed_orders():
		return {}

	line = frappe.qb.DocType("Sales Order Item")
	held_by_item_code = {}
	for item_code_chunk in create_batch(list(item_codes), IN_CLAUSE_CHUNK_SIZE):
		rows = get_held_qty_query(warehouse).where(line.item_code.isin(item_code_chunk)).run(as_dict=True)
		held_by_item_code.update({cstr(row.item_code): flt(row.stock_qty) for row in rows})
	return held_by_item_code


def lock_order_shortfalls(sales_order) -> list[dict]:
	return get_shortfalls(
		get_stock_lines(sales_order.items), lambda keys: lock_free_qtys(sales_order.name, keys)
	)


def lock_delivery_shortfalls(delivery_note) -> list[dict]:
	from erpnext.stock.stock_ledger import is_negative_stock_allowed

	bundle_parts = [
		frappe._dict(
			item_code=part.item_code,
			item_name=part.item_name,
			warehouse=part.warehouse,
			stock_qty=part.qty,
		)
		for part in delivery_note.get("packed_items") or []
	]
	lines = [
		line
		for line in get_stock_lines([*delivery_note.items, *bundle_parts])
		if not is_negative_stock_allowed(item_code=line.item_code)
	]
	return get_shortfalls(lines, lock_on_hand_qtys)


def get_shortfalls(lines: list, lock_available_qtys) -> list[dict]:
	if not lines:
		return []

	needed = {}
	first_lines = {}
	for line in lines:
		key = (line.warehouse, cstr(line.item_code))
		needed[key] = needed.get(key, 0) + flt(line.stock_qty)
		first_lines.setdefault(key, line)

	available_qtys = lock_available_qtys(needed)
	shortfalls = []
	for key, needed_qty in needed.items():
		if flt(needed_qty - available_qtys[key], 6) <= 0:
			continue
		factor = flt(first_lines[key].conversion_factor) or 1
		available = available_qtys[key] if factor == 1 else floor(flt(available_qtys[key] / factor, 6))
		shortfalls.append(
			{
				"item_code": key[1],
				"item_name": first_lines[key].item_name or key[1],
				"needed": flt(needed_qty / factor, 6),
				"available": max(available, 0),
			}
		)
	return shortfalls


def get_stock_lines(lines: list) -> list:
	items = {
		cstr(item.name): item
		for item in frappe.get_all(
			"Item",
			filters={"name": ["in", list({line.item_code for line in lines})]},
			fields=["name", "is_stock_item", "delivered_by_supplier", "commera_is_gift_card"],
		)
	}
	return [
		line
		for line in lines
		if line.warehouse
		and not cint(line.get("delivered_by_supplier"))
		and not is_sold_without_stock(items[cstr(line.item_code)])
	]


def lock_bins(keys) -> list[dict]:
	bin_doctype = frappe.qb.DocType("Bin")
	with latest_committed_reads():
		return (
			frappe.qb.from_(bin_doctype)
			.select(
				bin_doctype.warehouse, bin_doctype.item_code, bin_doctype.actual_qty, bin_doctype.reserved_qty
			)
			.where(
				bin_doctype.item_code.isin(list({item_code for _warehouse, item_code in keys}))
				& bin_doctype.warehouse.isin(list({warehouse for warehouse, _item_code in keys}))
			)
			.orderby(bin_doctype.item_code)
			.orderby(bin_doctype.warehouse)
			.for_update()
		).run(as_dict=True)


def lock_on_hand_qtys(keys) -> dict[tuple[str, str], float]:
	on_hand = {(row.warehouse, cstr(row.item_code)): flt(row.actual_qty) for row in lock_bins(keys)}
	return {key: on_hand.get(key, 0.0) for key in keys}


def lock_free_qtys(
	sales_order: str, keys, *, exclude_quotation: str | None = None
) -> dict[tuple[str, str], float]:
	line = frappe.qb.DocType("Sales Order Item")
	warehouses = list({warehouse for warehouse, _item_code in keys})
	item_codes = list({item_code for _warehouse, item_code in keys})
	free = dict.fromkeys(keys, 0.0)

	bins = lock_bins(keys)
	with latest_committed_reads():
		held = (
			get_held_lines_query()
			.select(line.warehouse, line.item_code, line.stock_qty)
			.where(
				line.item_code.isin(item_codes)
				& line.warehouse.isin(warehouses)
				& (line.parent != sales_order)
			)
			.for_update()
		).run(as_dict=True)
		gateway_held = lock_stock_hold_qtys(item_codes, warehouses, exclude_quotation=exclude_quotation)

	for row in bins:
		if (key := (row.warehouse, cstr(row.item_code))) in free:
			free[key] += flt(row.actual_qty) - flt(row.reserved_qty)
	for row in held:
		if (key := (row.warehouse, cstr(row.item_code))) in free:
			free[key] -= flt(row.stock_qty)
	for key, quantity in gateway_held.items():
		if key in free:
			free[key] -= quantity
	for warehouse in warehouses:
		for item_code, quantity in get_pos_reserved_qtys(item_codes, warehouse).items():
			if (warehouse, item_code) in free:
				free[(warehouse, item_code)] -= quantity
	return free


def stock_receipt_payload(received_quantities, valuation_rates):
	return [
		{code: flt(value) for code, value in values.items()} if isinstance(values, dict) else values
		for values in (frappe.parse_json(received_quantities), frappe.parse_json(valuation_rates or {}))
	]


def get_low_stock_levels(item_codes) -> dict:
	"""The level each size is judged low at: Item.safety_stock where set, the store default otherwise."""
	if not item_codes:
		return {}

	levels = {}
	for item_code_chunk in create_batch(list(item_codes), IN_CLAUSE_CHUNK_SIZE):
		for row in frappe.get_all(
			"Item", filters={"name": ["in", item_code_chunk]}, fields=["name", "safety_stock"]
		):
			levels[cstr(row.name)] = cint(row.safety_stock) or LOW_STOCK_THRESHOLD
	return levels


def get_shared_level(low_stock_levels: dict) -> int | None:
	"""The level this product is called low at, or None when its sizes do not share one."""
	levels = set(low_stock_levels.values())
	return levels.pop() if len(levels) == 1 else None
