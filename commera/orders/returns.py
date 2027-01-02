# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils import cint, cstr, flt

from commera.orders.access import is_shoppers_order, validate_document_access
from commera.orders.delivery_dates import read_delivery_dates
from commera.orders.return_window import (
	get_last_return_date,
	get_return_period,
	group_return_windows,
	is_window_open,
)
from commera.platform.compat import make_delivery_note_return
from commera.platform.db import latest_committed_reads
from commera.platform.session import system_user_session


def return_items(sales_order_id: str, items: list | str) -> dict:
	order = validate_document_access("Sales Order", sales_order_id)
	# Accounts User holds read on every Sales Order but no create on Delivery Note, which this inserts.
	if not is_shoppers_order(order):
		frappe.has_permission("Delivery Note", ptype="create", throw=True)

	from commera.platform.validation import parse_json_arg

	items = parse_json_arg(
		items,
		list,
		_("Items to return"),
		default=[],
		type_error=_("Items to return must be a list of objects."),
	)
	if not all(isinstance(item, dict) and isinstance(item.get("item_code"), str) for item in items):
		frappe.throw(_("Items to return must be a list of objects."))

	with latest_committed_reads():
		frappe.db.get_value("Sales Order", sales_order_id, "name", for_update=True)
		rows = return_rows(sales_order_id, for_update=True)
	if not any(is_window_open(row.last_return_date) for row in rows):
		frappe.throw(_("This order is not delivered yet or its return period has expired."))
	available = remaining_lines(rows)
	allocations = {}
	if not items or len({item.get("item_code") for item in items}) != len(items):
		frappe.throw(_("Select each item to return once."))

	item_titles = {row.item_code: row.item_name or row.item_code for row in order.items}
	problems: list[str] = []
	for item in items:
		code = item.get("item_code")
		label = item_titles.get(code) or code
		lines = available.get(code)
		if not lines:
			if any(row.item_code == code and row.qty < 0 for row in rows):
				problems.append(_("{0}: has already been returned or has a pending return.").format(label))
				continue
			deadlines = [
				row.last_return_date for row in rows if row.item_code == code and row.last_return_date
			]
			if deadlines and not is_window_open(max(deadlines)):
				problems.append(
					_("{0}: the return period for this item has expired (ended {1}).").format(
						label, frappe.utils.formatdate(max(deadlines))
					)
				)
				continue
			problems.append(_("{0}: cannot be returned online. Contact the store.").format(label))
			continue

		total = sum(qty for _, qty in lines)
		remaining = get_return_qty(frappe._dict(qty=total, item_code=code), item.get("qty"))
		for row, qty in lines:
			take = min(qty, remaining)
			allocations.setdefault(row.parent, {})[row.name] = {**item, "qty": take}
			remaining -= take
			if remaining <= 0:
				break
	if problems:
		frappe.throw("\n".join(problems))

	with system_user_session():
		# One by one, as Frappe 16 has no frappe.get_docs. Sorted, so two requests lock in the same order.
		originals = [frappe.get_doc("Delivery Note", name, for_update=True) for name in sorted(allocations)]
		if any(original.docstatus != 1 or original.is_return for original in originals):
			frappe.throw(_("This item cannot be returned online. Contact the store."))
		for original in originals:
			make_return_note(original, allocations[original.name], sales_order_id).insert(
				ignore_permissions=True
			)
	return {"success": True}


def return_rows(order_name, *, return_period: int | None = None, for_update=False):
	"""The order's Delivery Note lines, each delivered one with the last day it can be returned."""
	if return_period is None:
		return_period = get_return_period()
	rows = frappe.db.get_values(
		"Delivery Note Item",
		{"against_sales_order": order_name, "parenttype": "Delivery Note", "docstatus": ["<", 2]},
		["name", "parent", "docstatus", "item_code", "qty", "so_detail", "dn_detail"],
		as_dict=True,
		order_by="creation asc, idx asc, name asc",
		for_update=for_update,
	)

	outbound = {row.parent for row in rows if row.docstatus == 1 and row.qty > 0}
	if not outbound:
		return rows
	delivery_dates = read_delivery_dates(order_name, list(outbound), for_update=for_update)
	for row in rows:
		row.last_return_date = get_last_return_date(delivery_dates.get(cstr(row.parent)), return_period)
	return rows


def remaining_lines(rows, *, include_closed=False):
	"""Allocate only unambiguous SKUs. A pending request must settle before another for that SKU.
	Units whose window closes first come first, so a return leaves the shopper the later ones."""
	returned = {}
	blocked = set()
	outbound = {}
	for row in rows:
		if row.qty < 0:
			if not row.docstatus or not row.dn_detail:
				blocked.add(row.item_code)
			returned[row.dn_detail] = returned.get(row.dn_detail, 0) - row.qty
		elif row.docstatus == 1 and row.qty > 0:
			outbound.setdefault(row.item_code, []).append(row)

	available = {}
	for code, lines in outbound.items():
		if code in blocked or len({line.so_detail for line in lines}) > 1:
			continue
		for line in lines:
			if not line.last_return_date or not (include_closed or is_window_open(line.last_return_date)):
				continue
			qty = line.qty - returned.get(line.name, 0)
			if qty > 0:
				available.setdefault(code, []).append((line, qty))
	for lines in available.values():
		lines.sort(key=lambda entry: entry[0].last_return_date)
	return available


def read_return_windows(order_name, return_period: int | None = None) -> list[dict]:
	rows = return_rows(order_name, return_period=return_period)
	return group_return_windows(remaining_lines(rows, include_closed=True))


def eligible_quantities(rows):
	return {code: sum(qty for _, qty in lines) for code, lines in remaining_lines(rows).items()}


RETURN_CLEARED_FIELDS = (
	"custom_fulfilment_status",
	"custom_fulfilment_on_hold",
	"custom_hold_reason",
	"custom_hold_note",
	"custom_held_at",
	"custom_tracking_carrier",
	"custom_tracking_number",
	"custom_tracking_url",
	"custom_fulfilled_at",
	"custom_delivered_at",
	"custom_label_printed_at",
	"custom_tracking_ref",
	"custom_pickup_ref",
	"custom_label_url",
)


def make_return_note(original_dn, item_map: dict, sales_order_id):
	"""ERPNext's mapper negates the order discount; the shopper's return refunds no shipping or COD charge."""
	return_dn = make_delivery_note_return(original_dn.name)
	delivered = {row.name: row for row in original_dn.items}
	kept = []
	for item in return_dn.items:
		meta = item_map.get(item.dn_detail)
		if meta is None or str(item.against_sales_order) != str(sales_order_id):
			continue
		item.qty = -get_return_qty(delivered[item.dn_detail], meta.get("qty"))
		item.stock_qty = flt(item.qty) * (flt(item.conversion_factor) or 1)
		item.custom_reason_for_return = meta.get("reason")
		item.custom_return_remarks = meta.get("comment")
		kept.append(item)
	keep_returned_items(return_dn, kept)
	strip_cart_charges(return_dn)
	share_order_discount(return_dn, original_dn)
	for field in RETURN_CLEARED_FIELDS:
		if return_dn.meta.has_field(field):
			return_dn.set(field, None)
	return_dn.run_method("calculate_taxes_and_totals")
	return return_dn


def keep_returned_items(return_dn, kept: list):
	"""Drop unreturned lines and the bundle parts that belong to them."""
	new_idx = {item.idx: position for position, item in enumerate(kept, start=1)}
	packed = [row for row in return_dn.get("packed_items") or [] if row.parent_detail_docname in new_idx]
	for row in packed:
		row.parent_detail_docname = new_idx[row.parent_detail_docname]
	for position, item in enumerate(kept, start=1):
		item.idx = position
	return_dn.set("items", kept)
	return_dn.set("packed_items", packed)


def strip_cart_charges(return_dn):
	"""As on credit notes: fixed charges (shipping, COD, and fees) are not refunded with the goods."""
	charges = {row.idx for row in return_dn.taxes if row.charge_type == "Actual"}
	# A tax worked out on a charge row keeps that row, at zero, so its reference still holds.
	referenced = {cint(row.row_id) for row in return_dn.taxes if row.idx not in charges and row.row_id}
	taxes = []
	for row in return_dn.taxes:
		if row.idx in charges and row.idx not in referenced:
			continue
		if row.idx in charges:
			row.tax_amount = 0
			row.set_by_shipping_rule = 0
		taxes.append(row)
	positions = {row.idx: position for position, row in enumerate(taxes, start=1)}
	for row in taxes:
		row.idx = positions[row.idx]
		if row.row_id:
			row.row_id = str(positions[cint(row.row_id)])
	return_dn.set("taxes", taxes)
	return_dn.shipping_rule = None


def share_order_discount(return_dn, original_dn):
	"""ERPNext reverses the whole order discount; a partial return takes its lines' share.
	A Commera code discount is shared out on validate instead."""
	if not flt(original_dn.discount_amount) or flt(original_dn.get("custom_code_order_discount")):
		return
	return_dn.run_method("calculate_taxes_and_totals")
	share = abs(flt(return_dn.total)) / flt(original_dn.total) if flt(original_dn.total) else 0
	return_dn.additional_discount_percentage = 0
	return_dn.discount_amount = -flt(
		flt(original_dn.discount_amount) * share, return_dn.precision("discount_amount")
	)


def get_return_qty(delivered_item, requested_qty) -> float:
	if requested_qty in (None, ""):
		return flt(delivered_item.qty)
	if not 0 < flt(requested_qty) <= flt(delivered_item.qty) or not flt(requested_qty).is_integer():
		frappe.throw(
			_("Return between 1 and {0} of {1}.").format(
				f"{flt(delivered_item.qty):g}", delivered_item.item_code
			)
		)
	return flt(requested_qty)


def get_returned_items_map(sales_order_id: str) -> dict:
	return get_return_state(validate_document_access("Sales Order", sales_order_id))


def get_return_state(sales_order) -> dict:
	"""Which of the order's items are returned or being returned. The caller has checked access."""
	sales_order_id = sales_order.name
	pricing_rules = sales_order.get("pricing_rules") or []
	rule_names = list({pr.pricing_rule for pr in pricing_rules if pr.pricing_rule})
	free_by_rule = (
		dict(
			frappe.get_all(
				"Pricing Rule",
				filters={"name": ["in", rule_names]},
				fields=["name", "free_item"],
				as_list=True,
			)
		)
		if rule_names
		else {}
	)
	free_items_map = {
		pr.item_code: free_by_rule[pr.pricing_rule]
		for pr in pricing_rules
		if free_by_rule.get(pr.pricing_rule)
	}
	rows = return_rows(sales_order_id)
	ordered = {}
	for row in sales_order.items:
		ordered[row.item_code] = ordered.get(row.item_code, 0) + flt(row.qty)
	returned = {}
	pending = set()
	for row in rows:
		if row.qty >= 0:
			continue
		if row.docstatus == 0:
			pending.add(row.item_code)
		else:
			returned[row.item_code] = returned.get(row.item_code, 0) - row.qty

	returned_item_codes = [code for code, qty in ordered.items() if returned.get(code, 0) >= qty]
	is_fully_returned = bool(ordered) and len(returned_item_codes) == len(ordered)
	partially_returned = bool(returned) and not is_fully_returned

	return {
		"returned_items": returned_item_codes,
		"returned_items_in_draft": sorted(pending),
		"eligible": eligible_quantities(rows),
		"is_fully_returned": is_fully_returned,
		"free_items_map": free_items_map,
		"partially_returned": partially_returned,
	}


def can_return(order_name, return_period_days):
	"""Whether a delivered parcel of the order still has units to return in its own return window."""
	return any(window["is_open"] for window in read_return_windows(order_name, cint(return_period_days)))
