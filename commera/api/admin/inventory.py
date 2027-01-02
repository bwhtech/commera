# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import frappe
from erpnext.stock.utils import get_or_make_bin
from frappe import _
from frappe.query_builder import Case, Order
from frappe.query_builder.functions import Coalesce, Count, Lower, Max, NullIf, Sum
from frappe.query_builder.terms import ValueWrapper
from frappe.utils.data import cint, cstr, flt
from pypika.terms import Field

from commera.catalog.collections import build_collection_condition
from commera.catalog.images import get_first_option_photos
from commera.catalog.stock import LOW_STOCK_THRESHOLD, get_held_qty_query, stock_receipt_payload
from commera.commera.doctype.style_attribute_variant.style_attribute_variant import (
	check_stock_receipt_permission,
	ensure_stock_items,
)
from commera.platform.db import retry_on_deadlock
from commera.platform.list_query import (
	build_day_condition,
	build_number_condition,
	get_condition_values,
	get_readable_criterion,
	parse_list_conditions,
)
from commera.platform.request_keys import run_once_per_request_key
from commera.platform.store_config import get_ecommerce_warehouse

PAGE_LENGTH = 50

AVAILABILITIES = ("in_stock", "low", "out")
INVENTORY_SORTS = ("stock", "available", "committed", "product", "sku")
INVENTORY_FILTER_FIELDS = ("collection", "availability", "stock", "available")
SET_OPERATORS = ("=", "!=", "in", "not in")


@frappe.whitelist()
@frappe.read_only()
def get_inventory(
	availability: str | None = None,
	search: str | None = None,
	start: int = 0,
	page_length: int = PAGE_LENGTH,
	include_images: bool = True,
	sort: bool = True,
	sort_by: str | None = None,
	sort_order: str = "asc",
	conditions: list | str | None = None,
	collection: str | None = None,
):
	"""Every sellable size and what is left of it."""
	frappe.has_permission("Item", ptype="read", throw=True)
	if sort_by and sort_by not in INVENTORY_SORTS:
		frappe.throw(_("Cannot sort by {0}.").format(sort_by))
	conditions = parse_list_conditions(conditions, INVENTORY_FILTER_FIELDS)
	if collection:
		conditions.append(["collection", "=", collection])

	inventory = InventoryQuery(search, conditions, needs_safety_stock=sort or bool(sort_by))
	start = cint(start)
	page_length = cint(page_length) or PAGE_LENGTH
	page_query = inventory.order(inventory.select_rows(availability), sort, sort_by, sort_order)
	page_rows = page_query.limit(page_length).offset(start).run(as_dict=True)

	if start == 0 and len(page_rows) < page_length:
		total = len(page_rows)
	else:
		total = cint(inventory.base(availability).select(Count("*")).run()[0][0])
	result = {
		"total": total,
		"low_stock_threshold": LOW_STOCK_THRESHOLD,
		"tab_counts": inventory.tab_counts(),
	}

	# Only fetch first option photos for variants on this page (skipped for analytics reports).
	first_image_by_variant = (
		get_first_option_photos([row.variant for row in page_rows]) if include_images and page_rows else {}
	)
	return {"rows": [format_inventory_row(row, first_image_by_variant) for row in page_rows], **result}


class InventoryQuery:
	"""The sizes the Inventory screen's search and filters leave, and the figures it sorts on."""

	def __init__(self, search: str | None, conditions: list, needs_safety_stock: bool):
		warehouse = get_ecommerce_warehouse()
		self.csi = frappe.qb.DocType("Color Size Item")
		self.sav = frappe.qb.DocType("Style Attribute Variant")
		self.tpl = frappe.qb.DocType("Item").as_("tpl_item")
		self.var_item = frappe.qb.DocType("Item").as_("var_item")
		self.bin = frappe.qb.DocType("Bin")
		self.warehouse = warehouse
		self.needs_safety_stock = needs_safety_stock or any(row[0] == "availability" for row in conditions)

		self.product = Coalesce(NullIf(self.tpl.item_name, ""), self.sav.item_style)
		self.low_level = (
			Case()
			.when(Coalesce(self.var_item.safety_stock, 0) > 0, self.var_item.safety_stock)
			.else_(LOW_STOCK_THRESHOLD)
		)
		self.stock = Coalesce(self.bin.actual_qty, 0) if warehouse else ValueWrapper(0)
		self.held = get_held_qty_query(warehouse).as_("held")
		self.committed = (
			Coalesce(self.bin.reserved_qty, 0) + Coalesce(self.held.stock_qty, 0)
			if warehouse
			else ValueWrapper(0)
		)
		self.available = self.stock - self.committed
		self.filters = [self.build_condition(*row) for row in conditions]
		self.filters.append(get_readable_criterion("Item", self.sav.item_style))
		if search:
			needle = f"%{cstr(search).casefold()}%"
			self.filters.append(Lower(self.product).like(needle) | Lower(self.csi.item_code).like(needle))

	def joins_items(self, availability: str | None) -> bool:
		return self.needs_safety_stock or availability in ("low", "in_stock")

	def base(self, availability: str | None = None):
		query = (
			frappe.qb.from_(self.csi)
			.join(self.sav)
			.on(self.sav.name == self.csi.parent)
			.left_join(self.tpl)
			.on(self.tpl.name == self.sav.item_style)
			.left_join(self.var_item)
			.on(self.var_item.name == self.csi.item_code)
			.where(
				(self.csi.parenttype == "Style Attribute Variant")
				& (Coalesce(self.csi.item_code, "") != "")
				& (Coalesce(self.tpl.is_stock_item, 1) == 1)
				& (Coalesce(self.var_item.is_stock_item, 1) == 1)
			)
		)
		if self.warehouse:
			query = query.left_join(self.bin).on(
				(self.bin.item_code == self.csi.item_code) & (self.bin.warehouse == self.warehouse)
			)
			query = query.left_join(self.held).on(self.held.item_code == self.csi.item_code)
		for criterion in self.filters:
			query = query.where(criterion)
		if availability in AVAILABILITIES:
			query = query.where(self.availability_is(availability))
		return query

	def select_rows(self, availability: str | None):
		low_level = self.low_level if self.joins_items(availability) else ValueWrapper(LOW_STOCK_THRESHOLD)
		return self.base(availability).select(
			self.csi.item_code,
			self.product.as_("product"),
			self.sav.item_style.as_("product_name"),
			Coalesce(NullIf(self.sav.attribute_value, ""), self.sav.display_name).as_("option"),
			self.sav.name.as_("variant"),
			self.csi.size,
			self.stock.as_("stock"),
			self.committed.as_("committed"),
			self.sav.is_published,
			low_level.as_("low_stock_level"),
		)

	def order(self, query, sort: bool, sort_by: str | None, sort_order: str):
		if sort_by:
			terms = {
				"stock": self.stock,
				"available": self.available,
				"committed": self.committed,
				"product": self.product,
				"sku": self.csi.item_code,
			}
			order = Order.desc if sort_order == "desc" else Order.asc
			return query.orderby(terms[sort_by], order=order).orderby(self.csi.item_code, order=order)
		if sort:
			return query.orderby(self.stock, order=Order.asc).orderby(self.product, order=Order.asc)
		return query

	def tab_counts(self) -> dict:
		"""The Low and Out of stock tabs' sizes under the same search and filters, in one pass."""
		counts = self.base().select(
			Sum(Case().when(self.availability_is("low"), 1).else_(0)),
			Sum(Case().when(self.availability_is("out"), 1).else_(0)),
		)
		low, out = counts.run()[0]
		return {"low": cint(low), "out": cint(out)}

	def availability_is(self, availability: str):
		if availability == "out":
			return self.stock <= 0
		if availability == "low":
			return (self.stock > 0) & (self.stock <= self.low_level)
		return self.stock > self.low_level

	def build_condition(self, fieldname: str, operator_name: str, value):
		if fieldname == "collection":
			return build_collection_condition(self.sav.item_style, operator_name, value)
		if fieldname == "availability":
			return self.build_availability_condition(operator_name, value)
		term = self.stock if fieldname == "stock" else self.available
		return build_number_condition(term, operator_name, value)

	def build_availability_condition(self, operator_name: str, value):
		if operator_name not in SET_OPERATORS:
			frappe.throw(_("Cannot filter by availability with {0}.").format(operator_name))
		wanted = [value] if operator_name in ("=", "!=") else get_condition_values(value)
		if not wanted or not set(wanted) <= set(AVAILABILITIES):
			frappe.throw(_("Unknown availability {0}.").format(value))
		matches = self.availability_is(wanted[0])
		for availability in wanted[1:]:
			matches |= self.availability_is(availability)
		return matches if operator_name in ("=", "in") else matches.negate()


def format_inventory_row(row, first_image_by_variant: dict) -> dict:
	quantity = flt(row.stock)
	low_level = cint(row.low_stock_level) or LOW_STOCK_THRESHOLD
	return {
		"item_code": row.item_code,
		"product": row.product or row.product_name,
		"product_name": row.product_name,
		"option": row.option,
		"variant": row.variant,
		"size": row.size,
		"image": first_image_by_variant.get(row.variant),
		"stock": quantity,
		"committed": flt(row.committed),
		"is_published": bool(row.is_published),
		"low_stock_level": low_level,
		"availability": describe_availability(quantity, low_level),
	}


def describe_availability(quantity, low_level: int = LOW_STOCK_THRESHOLD):
	if quantity <= 0:
		return "Out of stock"
	if quantity <= low_level:
		return "Low"
	return "In stock"


@frappe.whitelist(methods=["POST"])
@retry_on_deadlock
def receive_stock(
	received_quantities: dict | str, valuation_rates: dict | str | None = None, request_key: str | None = None
):
	"""Take stock in across any mix of products in one receipt. A rate is optional per line: Style Attribute
	Variant.receive_stock() falls back to the item's own valuation where none is given."""
	# Checked before the request key is claimed, so a refused call leaves no result to replay.
	frappe.has_permission("Style Attribute Variant", ptype="write", throw=True)
	check_stock_receipt_permission()
	return run_once_per_request_key(
		"inventory.receive_stock",
		request_key,
		stock_receipt_payload(received_quantities, valuation_rates),
		lambda: book_stock_receipts(received_quantities, valuation_rates),
	)


def book_stock_receipts(received_quantities: dict | str, valuation_rates: dict | str | None) -> dict:
	received_quantities = frappe.parse_json(received_quantities)
	if not isinstance(received_quantities, dict):
		frappe.throw(_("received_quantities must map item codes to quantities"))

	valuation_rates = frappe.parse_json(valuation_rates) if valuation_rates else {}
	if not isinstance(valuation_rates, dict):
		frappe.throw(_("valuation_rates must map item codes to rates"))

	wanted = {
		cstr(code): flt(quantity) for code, quantity in received_quantities.items() if flt(quantity) > 0
	}
	if not wanted:
		frappe.throw(_("Enter a quantity for at least one item"))

	rows = frappe.get_all(
		"Color Size Item",
		filters={"item_code": ["in", list(wanted)], "parenttype": "Style Attribute Variant"},
		fields=["item_code", "parent"],
	)
	quantities_by_variant = {}
	rates_by_variant = {}
	for row in rows:
		item_code = cstr(row.item_code)
		quantities_by_variant.setdefault(row.parent, {})[item_code] = wanted[item_code]
		# A rate whose line carries no quantity is dropped along with it, so it can never
		# reach receive_stock() as a size the receipt does not hold.
		if item_code in valuation_rates:
			rates_by_variant.setdefault(row.parent, {})[item_code] = valuation_rates[item_code]

	unknown = sorted(set(wanted) - {cstr(row.item_code) for row in rows})
	if unknown:
		frappe.throw(_("Not a sellable size: {0}").format(", ".join(unknown)))
	ensure_stock_items(wanted)

	variants = []
	for variant_name, quantities in quantities_by_variant.items():
		variant = frappe.get_doc("Style Attribute Variant", variant_name)
		variant.check_permission("write")
		variants.append((variant, quantities))

	stock_entries = [
		variant.receive_stock(quantities, rates_by_variant.get(variant.name))
		for variant, quantities in variants
	]

	return {"stock_entries": stock_entries}


@frappe.whitelist(methods=["POST"])
@retry_on_deadlock
def set_stock(counts: list | str):
	frappe.has_permission("Style Attribute Variant", ptype="write", throw=True)
	check_stock_receipt_permission()
	counts = frappe.parse_json(counts)
	if not isinstance(counts, list) or not counts:
		frappe.throw(_("counts must list item_code, quantity, and expected_quantity"))

	warehouse = get_ecommerce_warehouse()
	if not warehouse:
		frappe.throw(_("Set Ecommerce Warehouse in Commera Settings before changing stock"))

	wanted = {cstr(count["item_code"]): count for count in counts}
	size_rows = frappe.get_all(
		"Color Size Item",
		filters={"item_code": ["in", list(wanted)], "parenttype": "Style Attribute Variant"},
		fields=["item_code", "size", "parent"],
	)
	sizes = {row.item_code: row.size for row in size_rows}
	unknown = sorted(set(wanted) - set(sizes))
	if unknown:
		frappe.throw(_("Not a sellable size: {0}").format(", ".join(unknown)))
	for variant_name in sorted({row.parent for row in size_rows}):
		frappe.has_permission("Style Attribute Variant", ptype="write", doc=variant_name, throw=True)
	ensure_stock_items(wanted)

	changes = {}
	for item_code in sorted(wanted):
		quantity = flt(wanted[item_code]["quantity"])
		if quantity < 0:
			frappe.throw(_("Stock cannot be negative."))
		stock_uom = frappe.get_cached_value("Item", item_code, "stock_uom")
		if quantity % 1 and frappe.get_cached_value("UOM", stock_uom, "must_be_whole_number"):
			frappe.throw(_("Enter a whole number."))

		bin_name = get_or_make_bin(item_code, warehouse)
		current_quantity = flt(frappe.db.get_value("Bin", bin_name, "actual_qty", for_update=True))
		if quantity == current_quantity:
			continue
		if flt(wanted[item_code]["expected_quantity"]) != current_quantity:
			shown = int(current_quantity) if current_quantity.is_integer() else current_quantity
			if len(wanted) > 1:
				frappe.throw(
					_(
						"Stock of {0} changed to {1} while you were editing. Check the numbers and save again."
					).format(sizes[item_code], shown)
				)
			frappe.throw(
				_("Stock changed to {0} while you were editing. Check the number and save again.").format(
					shown
				)
			)
		changes[item_code] = quantity - current_quantity

	receipts = {item_code: change for item_code, change in changes.items() if change > 0}
	if receipts:
		book_stock_receipts(receipts, None)
	for item_code, change in changes.items():
		if change < 0:
			book_stock_removal(item_code, -change, warehouse)
	return {"stock": {item_code: flt(count["quantity"]) for item_code, count in wanted.items()}}


def book_stock_removal(item_code: str, quantity: float, warehouse: str):
	stock_entry = frappe.new_doc("Stock Entry")
	stock_entry.stock_entry_type = "Material Issue"
	stock_entry.company = frappe.get_cached_value("Warehouse", warehouse, "company")
	stock_entry.append("items", {"item_code": item_code, "qty": quantity, "s_warehouse": warehouse})
	stock_entry.insert()
	stock_entry.submit()


# commera keeps no adjustment-with-reason ledger of its own, so get_stock_movements() below reads
# ERPNext's Stock Ledger Entry, scoped to the shop's own warehouse.
STOCK_ENTRY_REASON_LABELS = {
	"Material Receipt": "Received",
	"Material Issue": "Removed",
	"Material Transfer": "Transferred",
}
VOUCHER_TYPE_REASON_LABELS = {
	"Delivery Note": "Sold",
	"Sales Invoice": "Sold",
	"Stock Reconciliation": "Stock count",
	"Purchase Receipt": "Received",
}
MOVEMENT_TABS = {"received": "Received", "sold": "Sold", "removed": "Removed", "stock_count": "Stock count"}
MOVEMENT_REASONS = ("Received", "Sold", "Removed", "Transferred", "Stock count")
MOVEMENT_SORTS = ("date", "delta", "sku", "product")
MOVEMENT_FILTER_FIELDS = ("date", "delta", "reason")


@frappe.whitelist()
@frappe.read_only()
def get_stock_movements(
	start: int = 0,
	page_length: int = PAGE_LENGTH,
	tab: str = "all",
	search: str | None = None,
	sort_by: str = "date",
	sort_order: str = "desc",
	conditions: list | str | None = None,
):
	"""Every stock movement against the shop's own warehouse, newest first. Read-only."""
	# Gated the same way get_inventory() is, on Item read - Stock Ledger Entry's own permission
	# is narrower than the role the dashboard runs under actually needs for this read.
	frappe.has_permission("Item", ptype="read", throw=True)
	tab = tab or "all"
	if tab != "all" and tab not in MOVEMENT_TABS:
		frappe.throw(_("Unknown stock movements tab {0}.").format(tab))
	if sort_by not in MOVEMENT_SORTS:
		frappe.throw(_("Cannot sort by {0}.").format(sort_by))
	conditions = parse_list_conditions(conditions, MOVEMENT_FILTER_FIELDS)

	warehouse = get_ecommerce_warehouse()
	if not warehouse:
		return {"rows": [], "total": 0, "tab_counts": dict.fromkeys(MOVEMENT_TABS, 0)}

	movements = MovementQuery(warehouse, search, conditions)
	tab_counts, everything = movements.count_by_tab()
	total = everything if tab == "all" else tab_counts[tab]
	entries = (
		movements.order(movements.select_rows(tab), sort_by, sort_order)
		.limit(cint(page_length) or PAGE_LENGTH)
		.offset(cint(start))
	).run(as_dict=True)

	full_name_by_user = get_user_full_names([row.owner for row in entries])
	rows = [
		{
			"name": row.name,
			"date": row.posting_date,
			"sku": cstr(row.item_code),
			"product": row.product or cstr(row.item_code),
			"product_name": row.product_name,
			"delta": flt(row.actual_qty),
			"reason": row.reason,
			"by": full_name_by_user.get(row.owner, row.owner),
		}
		for row in entries
	]
	return {"rows": rows, "total": total, "tab_counts": tab_counts}


class MovementQuery:
	"""Stock Ledger Entries in the shop's warehouse, with each one's reason and parent product."""

	def __init__(self, warehouse: str, search: str | None, conditions: list):
		self.warehouse = warehouse
		self.sle = frappe.qb.DocType("Stock Ledger Entry")
		self.stock_entry = frappe.qb.DocType("Stock Entry")
		self.sizes = get_size_products_query().as_("sizes")
		self.reason = build_reason_term(self.sle, self.stock_entry)
		self.product = Field("product", table=self.sizes)
		self.filters = [self.build_condition(*row) for row in conditions]
		self.filters.append(get_readable_criterion("Item", self.sle.item_code))
		if search:
			needle = f"%{cstr(search).casefold()}%"
			self.filters.append(Lower(self.sle.item_code).like(needle) | Lower(self.product).like(needle))

	def base(self, tab: str = "all"):
		sle, stock_entry = self.sle, self.stock_entry
		query = (
			frappe.qb.from_(sle)
			.left_join(stock_entry)
			.on((sle.voucher_type == "Stock Entry") & (stock_entry.name == sle.voucher_no))
			.left_join(self.sizes)
			.on(Field("item_code", table=self.sizes) == sle.item_code)
			.where((sle.warehouse == self.warehouse) & (sle.is_cancelled == 0))
		)
		for criterion in self.filters:
			query = query.where(criterion)
		if tab in MOVEMENT_TABS:
			query = query.where(self.reason == MOVEMENT_TABS[tab])
		return query

	def select_rows(self, tab: str):
		sle = self.sle
		return self.base(tab).select(
			sle.name,
			sle.posting_date,
			sle.posting_time,
			sle.item_code,
			sle.actual_qty,
			sle.owner,
			self.reason.as_("reason"),
			self.product.as_("product"),
			Field("product_name", table=self.sizes).as_("product_name"),
		)

	def order(self, query, sort_by: str, sort_order: str):
		order = Order.asc if sort_order == "asc" else Order.desc
		terms = {
			"date": [self.sle.posting_date, self.sle.posting_time],
			"delta": [self.sle.actual_qty],
			"sku": [self.sle.item_code],
			"product": [self.product],
		}[sort_by]
		for term in [*terms, self.sle.creation, self.sle.name]:
			query = query.orderby(term, order=order)
		return query

	def count_by_tab(self) -> tuple[dict, int]:
		"""Each tab's size under the same search and filters, and the All tab's, in one pass."""
		sums = [Sum(Case().when(self.reason == label, 1).else_(0)) for label in MOVEMENT_TABS.values()]
		counts = self.base().select(Count("*"), *sums).run()[0]
		return dict(zip(MOVEMENT_TABS, (cint(count) for count in counts[1:]), strict=True)), cint(counts[0])

	def build_condition(self, fieldname: str, operator_name: str, value):
		if fieldname == "date":
			return build_day_condition(self.sle.posting_date, operator_name, value)
		if fieldname == "delta":
			return build_number_condition(self.sle.actual_qty, operator_name, value)
		if operator_name not in SET_OPERATORS:
			frappe.throw(_("Cannot filter by reason with {0}.").format(operator_name))
		wanted = [value] if operator_name in ("=", "!=") else get_condition_values(value)
		if not wanted or not set(wanted) <= set(MOVEMENT_REASONS):
			frappe.throw(_("Unknown reason {0}.").format(value))
		return self.reason.isin(wanted) if operator_name in ("=", "in") else self.reason.notin(wanted)


def get_size_products_query():
	"""Each size's parent product, its title and name, one row per item code."""
	csi = frappe.qb.DocType("Color Size Item")
	sav = frappe.qb.DocType("Style Attribute Variant")
	tpl = frappe.qb.DocType("Item")
	return (
		frappe.qb.from_(csi)
		.join(sav)
		.on(sav.name == csi.parent)
		.left_join(tpl)
		.on(tpl.name == sav.item_style)
		.select(
			csi.item_code,
			Max(Coalesce(NullIf(tpl.item_name, ""), sav.item_style)).as_("product"),
			Max(sav.item_style).as_("product_name"),
		)
		.where(csi.parenttype == "Style Attribute Variant")
		.groupby(csi.item_code)
	)


def build_reason_term(sle, stock_entry):
	"""A movement's human reason; a Stock Entry's type tells a receipt from an issue."""
	stock_entry_reason = Case()
	for stock_entry_type, label in STOCK_ENTRY_REASON_LABELS.items():
		stock_entry_reason = stock_entry_reason.when(stock_entry.stock_entry_type == stock_entry_type, label)
	stock_entry_reason = stock_entry_reason.else_(
		Coalesce(NullIf(stock_entry.stock_entry_type, ""), sle.voucher_type)
	)
	reason = Case().when(sle.voucher_type == "Stock Entry", stock_entry_reason)
	for voucher_type, label in VOUCHER_TYPE_REASON_LABELS.items():
		reason = reason.when(sle.voucher_type == voucher_type, label)
	return reason.else_(sle.voucher_type)


def get_user_full_names(owners):
	names = list({owner for owner in owners if owner})
	if not names:
		return {}
	return {
		row.name: row.full_name
		for row in frappe.get_all("User", filters={"name": ["in", names]}, fields=["name", "full_name"])
	}
