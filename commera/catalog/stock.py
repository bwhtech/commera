"""What a shopper can buy now: warehouse stock less reservations, in sales units."""

from math import floor

import frappe
from frappe.query_builder.functions import Sum
from frappe.utils import cint, create_batch, cstr, flt

from commera.catalog.base_prices import get_sales_units
from commera.platform.store_config import IN_CLAUSE_CHUNK_SIZE
from commera.storefront.cache import bump_stock

LOW_STOCK_THRESHOLD = 5


def get_available_stock(item_code, warehouse):
	return get_available_stocks([item_code], warehouse)[cstr(item_code)]


def get_available_stocks(item_codes, warehouse):
	"""Sellable qty per item code — one joined Item+Bin query (plus POS check only when open POS invoices exist)."""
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
	sales_unit_factors = get_sales_unit_factors(item_codes)

	stock_by_item_code = {}
	for item_code in item_codes:
		row = row_by_item_code.get(item_code)
		actual_qty = (
			flt(row.actual_qty if row else 0)
			- flt(row.reserved_qty if row else 0)
			- flt(pos_reserved_by_item_code.get(item_code))
		)
		if factor := sales_unit_factors.get(item_code):
			# The cart counts sales units, so only whole ones in stock can be sold: 5 Nos make no Box of 12.
			actual_qty = floor(flt(actual_qty / factor, 6))
		unlimited = bool(
			row
			and (
				cint(row.delivered_by_supplier)
				or not cint(row.is_stock_item)
				or cint(row.commera_is_gift_card)
			)
		)
		stock_by_item_code[item_code] = {
			"stock_qty": actual_qty,
			"in_stock": int(unlimited or actual_qty > 0),
			"unlimited": int(unlimited),
		}
	return stock_by_item_code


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
