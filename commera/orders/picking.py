# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt
"""Package picking, splitting, fixed-charge allocation, and Delivery Note validation helpers."""

import frappe
from erpnext.stock.doctype.serial_no.serial_no import get_serial_nos
from frappe import _
from frappe.utils.data import cint, cstr, flt

from commera.orders.packages import read_active_order_dn_rows, read_order_packages
from commera.orders.status import get_lines_the_store_ships
from commera.platform.compat import make_delivery_note
from commera.platform.db import latest_committed_reads
from commera.shipping.shipment import CANCELLABLE_STATUSES, lock_booking

DROP_CHILD_META_FIELDS = (
	"name",
	"parent",
	"parentfield",
	"parenttype",
	"idx",
	"creation",
	"modified",
	"owner",
	"modified_by",
	"docstatus",
)

DROP_SPLIT_ITEM_FIELDS = (
	*DROP_CHILD_META_FIELDS,
	"packed_qty",
	"returned_qty",
	"billed_amt",
	"installed_qty",
	"received_qty",
	"serial_and_batch_bundle",
	"stock_qty",
	"amount",
	"base_amount",
	"net_amount",
	"base_net_amount",
	"taxable_value",
	"distributed_discount_amount",
)

DROP_SPLIT_TAX_FIELDS = (
	*DROP_CHILD_META_FIELDS,
	"item_wise_tax_detail",
	"base_tax_amount",
	"tax_amount_after_discount_amount",
	"base_tax_amount_after_discount_amount",
	"total",
	"base_total",
	"net_amount",
	"base_net_amount",
)


def get_package_number(sales_order: str, delivery_note: str) -> int:
	"""Return 1-based package number matching creation order of active non-return Delivery Notes."""
	_, notes = read_active_order_dn_rows(sales_order, for_update=True)
	note_names = [cstr(note.name) for note in notes]
	try:
		return note_names.index(delivery_note) + 1
	except ValueError:
		return len(note_names) + 1


def parse_item_picks(items, *, allow_dn_detail: bool = False) -> list[dict] | None:
	if items is None or items == "":
		return None
	parsed = frappe.parse_json(items) if isinstance(items, str) else items
	if not parsed:
		return None
	if not isinstance(parsed, list):
		frappe.throw(_("Items must be a list of lines and quantities."))
	picks = []
	for row in parsed:
		if not isinstance(row, dict):
			frappe.throw(_("Each item selection must name an order line."))
		dn_detail = cstr(row.get("dn_detail")).strip() if allow_dn_detail else ""
		so_detail = cstr(row.get("so_detail")).strip()
		if not dn_detail and not so_detail:
			frappe.throw(_("Each item selection must name an order line."))
		qty = flt(row.get("qty"))
		if qty <= 0:
			frappe.throw(_("Selected quantity must be greater than zero."))
		pick = {"qty": qty}
		if dn_detail:
			pick["dn_detail"] = dn_detail
		if so_detail:
			pick["so_detail"] = so_detail
		picks.append(pick)
	return picks


def lock_sales_order(sales_order: str):
	frappe.has_permission("Sales Order", doc=sales_order, ptype="read", throw=True)
	with latest_committed_reads():
		return frappe.get_doc("Sales Order", sales_order, for_update=True)


def get_remaining_unfulfilled(order) -> dict[str, float]:
	"""Remaining qty per `Sales Order Item.name`, excluding Draft and Submitted non-return Delivery Notes."""
	_, unfulfilled = read_order_packages(order.name, order.items, for_update=True)
	return {row["so_detail"]: flt(row["qty"]) for row in unfulfilled}


def compute_order_pick_ratio(order, remaining: dict[str, float], selected: dict[str, float]) -> float:
	"""Share of currently unfulfilled store-shipped order value represented by `selected`."""
	rows_by_name = {cstr(row.name): row for row in order.items}
	remaining_amt = 0.0
	selected_amt = 0.0
	for detail, rem_qty in remaining.items():
		row = rows_by_name.get(detail)
		unit_amt = flt(row.amount) / flt(row.qty) if row and flt(row.qty) else flt(row.rate) if row else 0.0
		remaining_amt += unit_amt * flt(rem_qty)
		selected_amt += unit_amt * flt(selected.get(detail, 0.0))
	if remaining_amt > 0:
		return min(max(selected_amt / remaining_amt, 0.0), 1.0)
	remaining_qty = sum(flt(qty) for qty in remaining.values())
	if remaining_qty > 0:
		return min(max(sum(flt(qty) for qty in selected.values()) / remaining_qty, 0.0), 1.0)
	return 1.0


def resolve_picks_against_order(order, items) -> tuple[dict[str, float], float]:
	if order.docstatus != 1:
		frappe.throw(_("Confirm this order before packing or shipping its items."))
	if not get_lines_the_store_ships(order.items):
		frappe.throw(_("There are no store-shipped items left to ship on this order."))

	remaining = get_remaining_unfulfilled(order)
	if not remaining:
		frappe.throw(_("All items on this order are already in packages."))

	picks = parse_item_picks(items)
	if picks is None:
		return remaining, 1.0

	item_labels = {cstr(row.name): row.item_name or row.item_code for row in order.items}
	selected: dict[str, float] = {}
	problems: list[str] = []
	for pick in picks:
		detail = pick["so_detail"]
		if detail not in remaining:
			label = item_labels.get(detail) or detail
			problems.append(_("{0}: no longer available to pack.").format(label))
			continue
		selected[detail] = selected.get(detail, 0.0) + pick["qty"]
	for detail, qty in selected.items():
		if qty > remaining[detail]:
			label = item_labels.get(detail) or detail
			problems.append(
				_("{0}: requested {1}, only {2} remaining to ship.").format(label, qty, remaining[detail])
			)
	if problems:
		frappe.throw("\n".join(problems))
	return selected, compute_order_pick_ratio(order, remaining, selected)


def resolve_picks_against_package(dn, items) -> tuple[dict[str, float], bool]:
	"""Validate picks against a Draft package's Delivery Note Item rows; return `(by_dn_detail, selects_all)`."""
	picks = parse_item_picks(items, allow_dn_detail=True)
	if not picks:
		frappe.throw(_("Select at least one item."))

	rows_by_name = {cstr(row.name): row for row in dn.items}
	rows_by_so_detail: dict[str, list] = {}
	for row in dn.items:
		if row.so_detail:
			rows_by_so_detail.setdefault(cstr(row.so_detail), []).append(row)

	remaining = {cstr(row.name): flt(row.qty) for row in dn.items}
	selected: dict[str, float] = {}

	# Claim explicit Delivery Note Item IDs first so split rows sharing an order line target their exact row.
	for pick in picks:
		dn_detail = pick.get("dn_detail")
		if not dn_detail:
			continue
		row = rows_by_name.get(dn_detail)
		if not row or (pick.get("so_detail") and cstr(row.so_detail) != cstr(pick["so_detail"])):
			frappe.throw(_("Selected item is not in this package."))
		if pick["qty"] > remaining[dn_detail] + 1e-9:
			frappe.throw(_("Cannot select more units than are in this package."))
		remaining[dn_detail] = max(remaining[dn_detail] - pick["qty"], 0.0)
		selected[dn_detail] = selected.get(dn_detail, 0.0) + pick["qty"]

	for pick in picks:
		if pick.get("dn_detail"):
			continue
		matching = rows_by_so_detail.get(pick["so_detail"])
		if not matching:
			frappe.throw(_("Selected item is not in this package."))
		need = pick["qty"]
		for row in matching:
			key = cstr(row.name)
			take = min(remaining[key], need)
			if take > 0:
				remaining[key] = max(remaining[key] - take, 0.0)
				selected[key] = selected.get(key, 0.0) + take
				need -= take
			if need <= 1e-9:
				break
		if need > 1e-9:
			frappe.throw(_("Cannot select more units than are in this package."))

	return selected, all(remaining[cstr(row.name)] <= 1e-9 for row in dn.items)


def validate_packing_slip_edits(
	dn, selected_by_dn_detail: dict[str, float] | None = None, *, unpacking: bool = False
) -> None:
	"""Block edits that would drop or under-allocate rows linked to ERPNext Packing Slips."""
	slips = frappe.get_all(
		"Packing Slip",
		filters={"delivery_note": dn.name, "docstatus": ["<", 2]},
		fields=["name", "docstatus"],
	)
	if unpacking:
		submitted = sorted(cstr(s.name) for s in slips if cint(s.docstatus) == 1)
		if submitted:
			frappe.throw(
				_("Cancel Packing Slip {0} in ERPNext before unpacking this package.").format(
					", ".join(submitted)
				)
			)
		return

	selected = selected_by_dn_detail or {}
	slip_status = {cstr(s.name): cint(s.docstatus) for s in slips}
	ps_qty_by_dn: dict[str, float] = {}
	slips_by_dn: dict[str, set[str]] = {}
	bundle_slips_by_dn: dict[str, set[str]] = {}

	if slips:
		pi_to_dn = {
			cstr(pi.name): cstr(pi.parent_detail_docname)
			for pi in dn.get("packed_items") or []
			if pi.get("parent_detail_docname")
		}
		for ps_item in frappe.get_all(
			"Packing Slip Item",
			filters={"parent": ["in", list(slip_status)]},
			fields=["parent", "dn_detail", "pi_detail", "qty"],
		):
			parent = cstr(ps_item.parent)
			if ps_item.dn_detail:
				key = cstr(ps_item.dn_detail)
				ps_qty_by_dn[key] = ps_qty_by_dn.get(key, 0.0) + flt(ps_item.qty)
				slips_by_dn.setdefault(key, set()).add(parent)
			elif ps_item.pi_detail and cstr(ps_item.pi_detail) in pi_to_dn:
				key = pi_to_dn[cstr(ps_item.pi_detail)]
				bundle_slips_by_dn.setdefault(key, set()).add(parent)

	affected_submitted: set[str] = set()
	affected_draft: set[str] = set()
	for row in dn.items:
		key = cstr(row.name)
		remove_qty = flt(selected.get(key, 0.0))
		if remove_qty <= 0:
			continue
		remaining_qty = flt(row.qty) - remove_qty
		packed_qty = max(flt(row.packed_qty), flt(ps_qty_by_dn.get(key, 0.0)))
		row_slips = slips_by_dn.get(key, set()) | bundle_slips_by_dn.get(key, set())
		invalidates_bundle = bool(bundle_slips_by_dn.get(key))
		drops_packed_row = remaining_qty <= 1e-9 and (bool(row_slips) or packed_qty > 0)
		under_packed = remaining_qty < packed_qty - 1e-9
		if not (invalidates_bundle or drops_packed_row or under_packed):
			continue
		if row_slips:
			for name in row_slips:
				(affected_submitted if slip_status.get(name) == 1 else affected_draft).add(name)
		else:
			frappe.throw(
				_(
					"Cannot reduce {0} below its packed quantity of {1}. Cancel the linked Packing Slip in ERPNext first."
				).format(row.item_code, packed_qty)
			)

	if affected_submitted:
		frappe.throw(
			_("Cannot change items packed on Packing Slip {0}. Cancel it in ERPNext first.").format(
				", ".join(sorted(affected_submitted))
			)
		)
	if affected_draft:
		frappe.throw(
			_(
				"Cannot change items linked to draft Packing Slip {0}. Update or delete it in ERPNext first."
			).format(", ".join(sorted(affected_draft)))
		)


def split_serial_numbers(row, remove_qty: float, *, dropping: bool) -> str | None:
	"""Split serial numbers by stock quantity for a moved/removed slice, or refuse ambiguous partial splits."""
	if not row.get("serial_no"):
		return None
	if dropping:
		return row.serial_no
	serials = get_serial_nos(row.serial_no)
	factor = flt(row.get("conversion_factor")) or 1.0
	stock_qty = flt(flt(row.qty) * factor, row.precision("stock_qty"))
	move_stock_qty = flt(flt(remove_qty) * factor, row.precision("stock_qty"))
	if not stock_qty.is_integer() or not move_stock_qty.is_integer() or len(serials) != int(stock_qty):
		frappe.throw(
			_("Update serial numbers on {0} in ERPNext before splitting this row.").format(row.item_code)
		)
	take = int(move_stock_qty)
	row.serial_no = "\n".join(serials[:-take])
	return "\n".join(serials[-take:])


def sync_default_warehouse(dn) -> None:
	warehouses = {cstr(row.warehouse) for row in dn.items if row.get("warehouse")}
	dn.set_warehouse = next(iter(warehouses)) if len(warehouses) == 1 else None


def deduct_picks_from_dn(dn, selected: dict[str, float]) -> list[dict]:
	"""Reduce or drop selected Delivery Note Item rows and return cloned item dicts preserving row details."""
	kept = []
	moved_items = []
	for row in dn.items:
		key = cstr(row.name)
		to_remove = flt(selected.get(key, 0.0))
		if to_remove <= 0:
			kept.append(row)
			continue
		if row.get("serial_and_batch_bundle"):
			frappe.throw(
				_(
					"Remove the Serial and Batch Bundle on {0} in ERPNext before changing this package."
				).format(row.item_code)
			)
		row_qty = flt(row.qty)
		dropping = to_remove >= row_qty - 1e-9
		moved_serials = split_serial_numbers(row, to_remove, dropping=dropping)
		moved_dict = row.as_dict()
		for field in DROP_SPLIT_ITEM_FIELDS:
			moved_dict.pop(field, None)
		moved_dict["qty"] = row_qty if dropping else flt(to_remove)
		if moved_serials is not None:
			moved_dict["serial_no"] = moved_serials
		moved_items.append(moved_dict)
		if not dropping:
			row.qty = flt(row_qty - to_remove)
			kept.append(row)
	dn.items = kept
	for index, row in enumerate(dn.items, start=1):
		row.idx = index
	sync_default_warehouse(dn)
	return moved_items


def compute_dn_moved_ratio(dn, selected: dict[str, float]) -> float:
	total_amount = sum(flt(row.amount) for row in dn.items)
	if total_amount > 0:
		moved_amount = sum(
			flt(row.amount) * (flt(selected.get(cstr(row.name), 0.0)) / flt(row.qty))
			for row in dn.items
			if flt(row.qty) > 0
		)
		return min(max(moved_amount / total_amount, 0.0), 1.0)
	total_qty = sum(flt(row.qty) for row in dn.items)
	return (
		min(max(sum(flt(qty) for qty in selected.values()) / total_qty, 0.0), 1.0) if total_qty > 0 else 0.0
	)


def actual_tax_key(tax, seen: dict[tuple[str, str], int]) -> tuple[str, str, int]:
	pair = (cstr(tax.account_head), cstr(tax.description))
	count = seen.get(pair, 0)
	seen[pair] = count + 1
	return (*pair, count)


def read_allocated_order_fixed_charges(sales_order: str) -> tuple[dict[tuple[str, str, int], float], float]:
	"""Sum `Actual` tax amounts and non-code manual order discounts across active non-return Delivery Notes."""
	_, active_dns = read_active_order_dn_rows(sales_order, for_update=True)
	if not active_dns:
		return {}, 0.0
	active_names = [cstr(row.name) for row in active_dns]
	with latest_committed_reads():
		tax_rows = frappe.db.get_values(
			"Sales Taxes and Charges",
			{"parenttype": "Delivery Note", "parent": ["in", active_names], "charge_type": "Actual"},
			["parent", "account_head", "description", "tax_amount"],
			as_dict=True,
			order_by="parent asc, idx asc",
			for_update=True,
		)
	used_taxes: dict[tuple[str, str, int], float] = {}
	seen_by_parent: dict[str, dict[tuple[str, str], int]] = {}
	for tax in tax_rows:
		key = actual_tax_key(tax, seen_by_parent.setdefault(cstr(tax.parent), {}))
		used_taxes[key] = used_taxes.get(key, 0.0) + flt(tax.tax_amount)
	used_manual_discount = sum(
		flt(row.discount_amount) - flt(row.custom_code_order_discount)
		for row in active_dns
		if not flt(row.additional_discount_percentage)
	)
	return used_taxes, used_manual_discount


def remaining_signed_amount(total: float, used: float) -> float:
	if total > 0:
		return max(total - used, 0.0)
	if total < 0:
		return min(total - used, 0.0)
	return 0.0


def detach_shipping_rule_if_needed(dn) -> None:
	if dn.get("shipping_rule"):
		dn.shipping_rule = None
	for tax in dn.get("taxes") or []:
		if tax.charge_type == "Actual" and tax.get("set_by_shipping_rule"):
			tax.set_by_shipping_rule = 0


def allocate_order_fixed_charges(order, dn, ratio: float, *, adding: bool = False) -> None:
	"""Allocate remaining fixed (`Actual`) taxes and manual order discount onto a new or growing package."""
	actual_rows = [tax for tax in dn.get("taxes") or [] if tax.charge_type == "Actual"]
	order_manual_disc = (
		flt(order.discount_amount) - flt(order.get("custom_code_order_discount"))
		if not flt(order.additional_discount_percentage)
		else 0.0
	)
	if not actual_rows and not order_manual_disc:
		return

	used_taxes, used_manual_disc = read_allocated_order_fixed_charges(order.name)
	is_full = ratio >= 1.0 - 1e-9
	if not adding and is_full and not used_taxes and not used_manual_disc:
		return

	if actual_rows:
		order_seen: dict[tuple[str, str], int] = {}
		order_actual = {
			actual_tax_key(tax, order_seen): flt(tax.tax_amount)
			for tax in order.get("taxes") or []
			if tax.charge_type == "Actual"
		}
		dn_seen: dict[tuple[str, str], int] = {}
		detach_shipping_rule_if_needed(dn)
		for tax in actual_rows:
			key = actual_tax_key(tax, dn_seen)
			if key not in order_actual:
				continue
			rem = remaining_signed_amount(order_actual[key], used_taxes.get(key, 0.0))
			prec = tax.precision("tax_amount")
			share = flt(rem, prec) if is_full else flt(rem * ratio, prec)
			tax.tax_amount = flt(flt(tax.tax_amount) + share, prec) if adding else share

	if order_manual_disc and not flt(dn.additional_discount_percentage):
		rem_disc = remaining_signed_amount(order_manual_disc, used_manual_disc)
		prec = dn.precision("discount_amount")
		share = flt(rem_disc, prec) if is_full else flt(rem_disc * ratio, prec)
		if adding:
			dn.discount_amount = flt(flt(dn.discount_amount) + share, prec)
		else:
			dn.discount_amount = flt(flt(dn.get("custom_code_order_discount")) + share, prec)


def scale_dn_fixed_charges(dn, kept_ratio: float) -> None:
	"""Scale down a package's fixed (`Actual`) taxes and manual order discount when items are removed."""
	actual_rows = [tax for tax in dn.get("taxes") or [] if tax.charge_type == "Actual"]
	if actual_rows:
		detach_shipping_rule_if_needed(dn)
		for tax in actual_rows:
			tax.tax_amount = flt(flt(tax.tax_amount) * kept_ratio, tax.precision("tax_amount"))
	if not flt(dn.additional_discount_percentage):
		code_disc = flt(dn.get("custom_code_order_discount"))
		manual_disc = flt(dn.discount_amount) - code_disc
		if manual_disc:
			prec = dn.precision("discount_amount")
			dn.discount_amount = flt(code_disc + flt(manual_disc * kept_ratio, prec), prec)


def allocate_split_fixed_charges(source_dn, new_dn, moved_ratio: float) -> None:
	"""Clone source taxes onto the split Delivery Note and divide fixed charges so combined totals match."""
	cloned_taxes = []
	for tax in source_dn.get("taxes") or []:
		tax_dict = tax.as_dict()
		for field in DROP_SPLIT_TAX_FIELDS:
			tax_dict.pop(field, None)
		cloned_taxes.append(tax_dict)
	new_dn.set("taxes", cloned_taxes)

	has_actual = any(tax.charge_type == "Actual" for tax in source_dn.get("taxes") or [])
	if has_actual:
		detach_shipping_rule_if_needed(source_dn)
		detach_shipping_rule_if_needed(new_dn)
		for src_tax, new_tax in zip(source_dn.taxes, new_dn.taxes, strict=True):
			if src_tax.charge_type != "Actual":
				continue
			orig = flt(src_tax.tax_amount)
			prec = src_tax.precision("tax_amount")
			new_share = flt(orig * moved_ratio, prec)
			src_tax.tax_amount = flt(orig - new_share, prec)
			new_tax.tax_amount = new_share

	new_dn.apply_discount_on = source_dn.apply_discount_on
	for field in ("is_cash_or_non_trade_discount", "additional_discount_account"):
		if source_dn.meta.has_field(field) and new_dn.meta.has_field(field):
			new_dn.set(field, source_dn.get(field))
	if flt(source_dn.additional_discount_percentage):
		new_dn.additional_discount_percentage = flt(source_dn.additional_discount_percentage)
	else:
		src_code = flt(source_dn.get("custom_code_order_discount"))
		manual_disc = flt(source_dn.discount_amount) - src_code
		prec = source_dn.precision("discount_amount")
		new_manual = flt(manual_disc * moved_ratio, prec)
		kept_manual = flt(manual_disc - new_manual, prec)
		source_dn.discount_amount = flt(src_code + kept_manual, prec)
		new_dn.additional_discount_percentage = 0
		new_dn.discount_amount = flt(flt(new_dn.get("custom_code_order_discount")) + new_manual, prec)


def delete_draft_package_dn(dn) -> None:
	"""Delete a Draft Delivery Note and any linked draft or cancelled Packing Slips."""
	for slip_name in frappe.get_all(
		"Packing Slip", filters={"delivery_note": dn.name, "docstatus": ["in", [0, 2]]}, pluck="name"
	):
		frappe.delete_doc("Packing Slip", slip_name)
	frappe.delete_doc("Delivery Note", dn.name)


def build_delivery_note_for_picks(
	order, selected: dict[str, float], ratio: float = 1.0, *, allocate_charges: bool = True
):
	gift_card_details = {cstr(row.name) for row in order.items if cint(row.get("commera_is_gift_card"))}
	dn = make_delivery_note(order.name)
	kept = []
	for row in dn.items:
		detail = cstr(row.so_detail)
		if detail in selected and detail not in gift_card_details:
			row.qty = selected[detail]
			kept.append(row)
	if not kept:
		frappe.throw(_("None of the selected items could be added to a package."))
	dn.items = kept
	for index, row in enumerate(dn.items, start=1):
		row.idx = index
	if allocate_charges:
		allocate_order_fixed_charges(order, dn, ratio)
	dn.calculate_taxes_and_totals()
	return dn


def build_split_delivery_note(order, source_dn, moved_items: list[dict], moved_ratio: float):
	"""Build a new Draft Delivery Note carrying exact moved item rows and their share of fixed charges."""
	new_dn = make_delivery_note(order.name)
	new_dn.set("items", moved_items)
	for index, row in enumerate(new_dn.items, start=1):
		row.idx = index
	new_dn.set("packed_items", [])
	sync_default_warehouse(new_dn)
	allocate_split_fixed_charges(source_dn, new_dn, moved_ratio)
	new_dn.custom_fulfilment_status = "Processing"
	new_dn.custom_label_printed_at = None
	new_dn.custom_fulfilment_on_hold = 0
	new_dn.custom_hold_reason = None
	new_dn.custom_hold_note = None
	new_dn.custom_held_at = None
	new_dn.custom_fulfilled_at = None
	new_dn.custom_delivered_at = None
	new_dn.custom_tracking_carrier = None
	new_dn.custom_tracking_number = None
	new_dn.custom_tracking_url = None
	return new_dn


def validate_package_dn(sales_order: str, delivery_note: str):
	with latest_committed_reads():
		dn = frappe.get_doc("Delivery Note", delivery_note, for_update=True)
	if cint(dn.is_return):
		frappe.throw(_("Return notes are not packages."))
	if not dn.items or any(cstr(row.against_sales_order) != cstr(sales_order) for row in dn.items):
		frappe.throw(_("Package {0} does not belong to order {1}.").format(delivery_note, sales_order))
	get_linked_shipment_doc(dn.name)
	return dn


def get_linked_shipment_doc(delivery_note: str):
	links = frappe.get_all(
		"Shipment Delivery Note",
		filters={"delivery_note": delivery_note, "docstatus": ["<", 2]},
		pluck="parent",
	)
	if not links:
		return None
	names = frappe.get_all(
		"Shipment",
		filters={"name": ["in", links], "docstatus": ["<", 2], "custom_shipment_status": ["!=", "Cancelled"]},
		pluck="name",
		order_by="creation desc",
		limit=1,
	)
	if not names:
		return None
	shipment = frappe.get_doc("Shipment", names[0])
	lock_booking(shipment)
	if len(shipment.shipment_delivery_note) > 1:
		frappe.throw(_("This shipment contains multiple packages. Manage it from the Shipment instead."))
	return shipment


def update_package_shipment(shipment, updates: dict):
	lock_booking(shipment)
	shipment.update(updates)
	shipment.flags.ignore_mandatory = True
	shipment.save(ignore_permissions=True)


def validate_editable_packing_dn(order, delivery_note: str):
	"""Load and lock a Draft, unheld package with no booked carrier shipment before mutating its lines."""
	dn = validate_package_dn(order.name, delivery_note)
	if dn.docstatus != 0:
		frappe.throw(_("Only a package being packed can be changed."))
	if cint(dn.custom_fulfilment_on_hold):
		frappe.throw(_("Release the hold on this package before changing it."))
	shipment = get_linked_shipment_doc(dn.name)
	if shipment and shipment.custom_order_ref and shipment.custom_shipment_status in CANCELLABLE_STATUSES:
		frappe.throw(
			_("Cancel shipment {0} with the carrier before changing this package.").format(shipment.name)
		)
	return dn
