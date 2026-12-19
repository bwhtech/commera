# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils import flt

from commera.core import latest_committed_reads, system_user_session
from commera.order_access import is_shoppers_order
from commera.utils import can_return, validate_document_access


def return_items(sales_order_id: str, items: list | str) -> dict:
	order = validate_document_access("Sales Order", sales_order_id)
	# Accounts User holds read on every Sales Order but no create on Delivery Note, which this inserts.
	if not is_shoppers_order(order):
		frappe.has_permission("Delivery Note", ptype="create", throw=True)

	items = frappe.parse_json(items)
	if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
		frappe.throw(_("Items to return must be a list of objects."))

	return_period = frappe.get_cached_value("Commera Settings", "Commera Settings", "return_period")
	if not return_period or not can_return(sales_order_id, return_period):
		frappe.throw(_("This order is not delivered yet or its return period has expired."))

	with latest_committed_reads():
		frappe.db.get_value("Sales Order", sales_order_id, "name", for_update=True)
		already_returned = set(
			frappe.db.get_values(
				"Delivery Note Item",
				{
					"against_sales_order": sales_order_id,
					"parenttype": "Delivery Note",
					"docstatus": ["<", 2],
					"qty": ["<", 0],
				},
				"item_code",
				pluck=True,
				for_update=True,
			)
		)
	if already_returned.intersection(item.get("item_code") for item in items):
		frappe.throw(_("Some of these items have already been returned."))

	item_map = {item["item_code"]: item for item in items}
	delivered_notes = frappe.get_all(
		"Delivery Note Item",
		filters={
			"against_sales_order": sales_order_id,
			"parenttype": "Delivery Note",
			"docstatus": 1,
			"qty": [">", 0],
		},
		fields=["parent", "item_code"],
		order_by="creation asc",
	)
	if not delivered_notes:
		frappe.throw(_("No Delivery Note found for this Sales Order."))

	note_names = list(dict.fromkeys(row.parent for row in delivered_notes if row.item_code in item_map))
	if not note_names:
		frappe.throw(_("None of the items to return were found in the original Delivery Note."))

	return_notes = [build_return_note(name, item_map, sales_order_id) for name in note_names]
	with system_user_session():
		for return_note in return_notes:
			return_note.insert(ignore_permissions=True)

	return {"success": True}


def build_return_note(delivery_note_name: str, item_map: dict, sales_order_id):
	return make_return_note(frappe.get_doc("Delivery Note", delivery_note_name), item_map, sales_order_id)


def make_return_note(original_dn, item_map: dict, sales_order_id):
	return_dn = frappe.copy_doc(original_dn)
	return_dn.docstatus = 0
	return_dn.set("is_return", 1)
	return_dn.set("return_against", original_dn.name)
	return_dn.set("items", [])
	for item in original_dn.items:
		if item.item_code in item_map and str(item.against_sales_order) == str(sales_order_id):
			meta = item_map[item.item_code]
			return_dn.append(
				"items",
				{
					"item_code": item.item_code,
					"qty": -get_return_qty(item, meta.get("qty")),
					"against_sales_order": item.against_sales_order,
					"so_detail": item.so_detail,
					"dn_detail": item.name,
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
	if not 0 < flt(requested_qty) <= flt(delivered_item.qty):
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
	sales_order_items = frappe.get_all(
		"Sales Order Item", filters={"parent": sales_order_id}, fields=["item_code"]
	)
	ordered_item_codes = [item.item_code for item in sales_order_items]
	returned_items = frappe.get_all(
		"Delivery Note Item",
		filters={
			"against_sales_order": sales_order_id,
			"docstatus": 1,
			"parenttype": "Delivery Note",
			"qty": ("<", 0),
		},
		fields=["item_code"],
	)
	returned_items_in_draft = frappe.get_all(
		"Delivery Note Item",
		filters={
			"against_sales_order": sales_order_id,
			"docstatus": 0,
			"parenttype": "Delivery Note",
			"qty": ("<", 0),
		},
		fields=["item_code"],
	)

	returned_item_codes = [item.item_code for item in returned_items]
	returned_draft_item_codes = [item.item_code for item in returned_items_in_draft]

	is_fully_returned = all(item_code in returned_item_codes for item_code in ordered_item_codes)
	partially_returned = len(returned_item_codes) > 0 and not is_fully_returned

	return {
		"returned_items": returned_item_codes,
		"returned_items_in_draft": returned_draft_item_codes,
		"is_fully_returned": is_fully_returned,
		"free_items_map": free_items_map,
		"partially_returned": partially_returned,
	}
