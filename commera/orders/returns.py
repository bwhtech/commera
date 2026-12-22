# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils import flt

from commera.core import latest_committed_reads, system_user_session
from commera.order_access import is_shoppers_order
from commera.orders.packages import read_package_shipments, resolve_package_status
from commera.utils import can_return, validate_document_access


def return_items(sales_order_id: str, items: list | str) -> dict:
	order = validate_document_access("Sales Order", sales_order_id)
	# Accounts User holds read on every Sales Order but no create on Delivery Note, which this inserts.
	if not is_shoppers_order(order):
		frappe.has_permission("Delivery Note", ptype="create", throw=True)

	items = frappe.parse_json(items)
	if not isinstance(items, list) or not all(
		isinstance(item, dict) and isinstance(item.get("item_code"), str) for item in items
	):
		frappe.throw(_("Items to return must be a list of objects."))

	return_period = frappe.get_cached_value("Commera Settings", "Commera Settings", "return_period")
	if not return_period or not can_return(sales_order_id, return_period):
		frappe.throw(_("This order is not delivered yet or its return period has expired."))

	with latest_committed_reads():
		frappe.db.get_value("Sales Order", sales_order_id, "name", for_update=True)
		rows = return_rows(sales_order_id, for_update=True)
	available = remaining_lines(rows)
	allocations = {}
	if not items or len({item.get("item_code") for item in items}) != len(items):
		frappe.throw(_("Select each item to return once."))
	for item in items:
		code = item.get("item_code")
		lines = available.get(code)
		if not lines:
			if any(row.item_code == code and row.qty < 0 for row in rows):
				frappe.throw(_("Some of these items have already been returned."))
			frappe.throw(_("This item cannot be returned online. Contact the store."))

		total = sum(qty for _, qty in lines)
		remaining = get_return_qty(frappe._dict(qty=total, item_code=code), item.get("qty"))
		for row, qty in lines:
			take = min(qty, remaining)
			allocations.setdefault(row.parent, {})[row.name] = {**item, "qty": take}
			remaining -= take
			if remaining <= 0:
				break

	with system_user_session():
		originals = frappe.get_docs(
			"Delivery Note",
			filters={"name": ["in", list(allocations)], "docstatus": 1, "is_return": 0},
			for_update=True,
		)
		if len(originals) != len(allocations):
			frappe.throw(_("This item cannot be returned online. Contact the store."))
		for original in originals:
			make_return_note(original, allocations[original.name], sales_order_id).insert(
				ignore_permissions=True
			)
	return {"success": True}


def return_rows(order_name, *, for_update=False):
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
	notes = frappe.db.get_values(
		"Delivery Note",
		{"name": ["in", list(outbound)], "is_return": 0},
		["name", "docstatus", "custom_fulfilment_status"],
		as_dict=True,
		for_update=for_update,
	)
	shipments = read_package_shipments(list(outbound), for_update=for_update)
	# A legacy Desk note without tracking counts as delivered, as in get_store_status.
	delivered = {
		note.name
		for note in notes
		if resolve_package_status(note, shipments.get(note.name), "Delivered") == "delivered"
	}
	for row in rows:
		row.delivered = row.parent in delivered
	return rows


def remaining_lines(rows):
	"""Allocate only unambiguous SKUs. A pending request must settle before another for that SKU."""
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
			if not line.delivered:
				continue
			qty = line.qty - returned.get(line.name, 0)
			if qty > 0:
				available.setdefault(code, []).append((line, qty))
	return available


def eligible_quantities(rows):
	return {code: sum(qty for _, qty in lines) for code, lines in remaining_lines(rows).items()}


def make_return_note(original_dn, item_map: dict, sales_order_id):
	return_dn = frappe.copy_doc(original_dn)
	return_dn.docstatus = 0
	return_dn.set("is_return", 1)
	return_dn.set("return_against", original_dn.name)
	return_dn.set("items", [])
	for item in original_dn.items:
		if item.name in item_map and str(item.against_sales_order) == str(sales_order_id):
			meta = item_map[item.name]
			return_dn.append(
				"items",
				{
					"item_code": item.item_code,
					"qty": -get_return_qty(item, meta.get("qty")),
					"against_sales_order": item.against_sales_order,
					"so_detail": item.so_detail,
					"dn_detail": item.name,
					"uom": item.uom,
					"conversion_factor": item.conversion_factor,
					"price_list_rate": item.price_list_rate,
					"rate": item.rate,
					"warehouse": item.warehouse,
					"is_free_item": item.is_free_item,
					"custom_reason_for_return": meta.get("reason"),
					"custom_return_remarks": meta.get("comment"),
				},
			)
	return return_dn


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
