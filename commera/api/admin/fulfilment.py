# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import frappe
from erpnext.accounts.doctype.journal_entry.journal_entry import get_default_bank_cash_account
from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry
from erpnext.stock.doctype.serial_no.serial_no import get_serial_nos
from frappe import _
from frappe.email.doctype.email_account.email_account import EmailAccount
from frappe.utils import validate_url
from frappe.utils.data import cint, cstr, flt, getdate, now_datetime

from commera import telemetry
from commera.api.payments import (
	convert_invoice_amount,
	keep_accepted_addresses,
)
from commera.compat import make_delivery_note, make_sales_invoice
from commera.core import (
	COD_PAYMENT_MODE,
	latest_committed_reads,
	run_once_per_request_key,
	system_user_session,
)
from commera.notifications import get_order_recipient, send_order_email
from commera.orders.packages import (
	FULFILMENT_LOG_SUBJECT,
	attach_package_label_revisions,
	build_label_order_context,
	build_package_revision,
	build_unfulfilled_lines,
	compute_package_cod_amount,
	format_amount,
	get_company_ship_from_address,
	get_order_phone,
	get_shipping_address,
	locking_reads,
	log_fulfilment_event,
	next_package_number,
	payable_total,
	read_active_order_dn_rows,
	read_fulfilment_events,
	read_order_packages,
	read_package_shipments,
	resolve_package_hold,
	resolve_package_status,
	resolve_package_tracking,
	submit_fulfilled_delivery_note,
	units_text,
)
from commera.orders.payments import (
	PAYMENT_REMARK_PREFIX,
	can_record_payment,
	extract_payment_method,
	format_order_payments_detail,
	read_order_payments_detail,
	read_orders_payments_batch,
	require_payment_permission,
)
from commera.plugin_events import fire_event
from commera.shipping.shipment import CANCELLABLE_STATUSES, lock_booking
from commera.utils import get_lines_the_store_ships, update_sales_order_ecommerce_status

PAYMENT_MODE_FALLBACKS = {
	"Cash": ("Cash", COD_PAYMENT_MODE),
	"Cash on delivery": (COD_PAYMENT_MODE, "Cash"),
	"UPI": ("UPI", "Bank Transfer", "Cash", COD_PAYMENT_MODE),
	"UPI on delivery": ("UPI", COD_PAYMENT_MODE, "Cash"),
	"Bank transfer": ("Bank Transfer", "Wire Transfer", "Bank Draft", "Cash"),
	"Courier remittance": ("Bank Transfer", "Wire Transfer", COD_PAYMENT_MODE, "Cash"),
}

HOLD_REASONS = (
	"Waiting for stock",
	"Address needs checking",
	"Customer asked to wait",
	"Courier pickup delayed",
	"Other",
)


def get_package_number(sales_order: str, delivery_note: str) -> int:
	"""Return 1-based package number matching creation order of active non-return Delivery Notes."""
	_, notes = read_active_order_dn_rows(sales_order, for_update=True)
	note_names = [cstr(note.name) for note in notes]
	try:
		return note_names.index(delivery_note) + 1
	except ValueError:
		return len(note_names) + 1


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

	selected: dict[str, float] = {}
	for pick in picks:
		detail = pick["so_detail"]
		if detail not in remaining:
			frappe.throw(_("Selected item is no longer available to pack."))
		selected[detail] = selected.get(detail, 0.0) + pick["qty"]
	for detail, qty in selected.items():
		if qty > remaining[detail]:
			frappe.throw(_("Cannot select more units than remain to ship."))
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
	dn = make_delivery_note(order.name)
	kept = []
	for row in dn.items:
		detail = cstr(row.so_detail)
		if detail in selected:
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


@frappe.whitelist(methods=["POST"])
def mark_processing(sales_order: str, items: str | list | None = None):
	"""Move selected (or all) unshipped items into a new Packing package (Draft Delivery Note)."""
	frappe.has_permission("Sales Order", doc=sales_order, ptype="read", throw=True)
	frappe.has_permission("Delivery Note", ptype="create", throw=True)

	order = lock_sales_order(sales_order)
	selected, ratio = resolve_picks_against_order(order, items)
	pkg_no = next_package_number(order.name)

	dn = build_delivery_note_for_picks(order, selected, ratio)
	dn.custom_fulfilment_status = "Processing"
	dn.insert()

	total_units = sum(selected.values())
	log_fulfilment_event(
		order.name,
		_("Started packing Package {0} · {1}").format(pkg_no, units_text(total_units)),
		"lucide-package-open",
	)
	update_sales_order_ecommerce_status(order.name)
	return {"delivery_note": dn.name, "package_no": pkg_no}


@frappe.whitelist(methods=["POST"])
def fulfil_items(sales_order: str, items: str | list | None = None):
	"""Ship selected (or all) unshipped items straight away into a new Shipped package."""
	frappe.has_permission("Sales Order", doc=sales_order, ptype="submit", throw=True)
	frappe.has_permission("Delivery Note", ptype="create", throw=True)
	frappe.has_permission("Delivery Note", ptype="submit", throw=True)

	order = lock_sales_order(sales_order)
	selected, ratio = resolve_picks_against_order(order, items)
	pkg_no = next_package_number(order.name)

	dn = build_delivery_note_for_picks(order, selected, ratio)
	submit_fulfilled_delivery_note(order, dn, pkg_no=pkg_no)
	telemetry.capture("order_fulfilled")
	return {"delivery_note": dn.name, "package_no": pkg_no}


@frappe.whitelist(methods=["POST"])
def add_to_package(sales_order: str, delivery_note: str, items: str | list | None = None):
	"""Add selected (or all) unshipped items to an existing Packing package."""
	frappe.has_permission("Sales Order", doc=sales_order, ptype="read", throw=True)
	frappe.has_permission("Delivery Note", doc=delivery_note, ptype="write", throw=True)

	order = lock_sales_order(sales_order)
	dn = validate_package_dn(order.name, delivery_note)
	if dn.docstatus != 0:
		frappe.throw(_("Items can only be added to a package that is still being packed."))
	if cint(dn.custom_fulfilment_on_hold):
		frappe.throw(_("Release the hold on this package before adding items."))

	selected, ratio = resolve_picks_against_order(order, items)
	rows_by_detail: dict[str, list] = {}
	for row in dn.items:
		if row.so_detail:
			rows_by_detail.setdefault(cstr(row.so_detail), []).append(row)

	mergeable = {
		detail: rows[0]
		for detail, rows in rows_by_detail.items()
		if len(rows) == 1
		and not (
			rows[0].get("batch_no") or rows[0].get("serial_no") or rows[0].get("serial_and_batch_bundle")
		)
	}
	new_details = {detail: qty for detail, qty in selected.items() if detail not in mergeable}

	for detail, qty in selected.items():
		if detail in mergeable:
			mergeable[detail].qty = flt(mergeable[detail].qty) + qty

	if new_details:
		template_dn = build_delivery_note_for_picks(order, new_details, allocate_charges=False)
		for row in template_dn.items:
			row_dict = row.as_dict()
			for meta_key in ("name", "parent", "parentfield", "parenttype", "idx"):
				row_dict.pop(meta_key, None)
			dn.append("items", row_dict)

	sync_default_warehouse(dn)
	allocate_order_fixed_charges(order, dn, ratio, adding=True)
	label_invalidated = bool(dn.custom_label_printed_at)
	if label_invalidated:
		dn.custom_label_printed_at = None

	dn.calculate_taxes_and_totals()
	dn.save()

	pkg_no = get_package_number(order.name, dn.name)
	total_units = sum(selected.values())
	log_fulfilment_event(
		order.name,
		_("Added {0} to Package {1}").format(units_text(total_units), pkg_no),
		"lucide-package-plus",
	)
	return {"delivery_note": dn.name, "package_no": pkg_no, "label_invalidated": label_invalidated}


@frappe.whitelist(methods=["POST"])
def split_package(sales_order: str, delivery_note: str, items: str | list):
	"""Move selected items from a Packing package into a new Packing package."""
	frappe.has_permission("Sales Order", doc=sales_order, ptype="read", throw=True)
	frappe.has_permission("Delivery Note", doc=delivery_note, ptype="write", throw=True)
	frappe.has_permission("Delivery Note", ptype="create", throw=True)

	order = lock_sales_order(sales_order)
	dn = validate_editable_packing_dn(order, delivery_note)

	selected, selects_all = resolve_picks_against_package(dn, items)
	if selects_all:
		frappe.throw(_("Leave at least one unit in this package when splitting."))
	validate_packing_slip_edits(dn, selected)

	source_no = get_package_number(order.name, dn.name)
	label_invalidated = bool(dn.custom_label_printed_at)
	moved_ratio = compute_dn_moved_ratio(dn, selected)
	moved_items = deduct_picks_from_dn(dn, selected)
	new_dn = build_split_delivery_note(order, dn, moved_items, moved_ratio)
	if label_invalidated:
		dn.custom_label_printed_at = None
	dn.calculate_taxes_and_totals()
	dn.save()

	new_no = next_package_number(order.name)
	new_dn.calculate_taxes_and_totals()
	new_dn.insert()

	total_units = sum(selected.values())
	log_fulfilment_event(
		order.name,
		_("Moved {0} from Package {1} to Package {2}").format(units_text(total_units), source_no, new_no),
		"lucide-split",
	)
	update_sales_order_ecommerce_status(order.name)
	return {
		"delivery_note": new_dn.name,
		"package_no": new_no,
		"source_package_no": source_no,
		"label_invalidated": label_invalidated,
	}


@frappe.whitelist(methods=["POST"])
def remove_from_package(sales_order: str, delivery_note: str, items: str | list):
	"""Remove selected items from a Packing package back to To ship (unpacking if all removed)."""
	frappe.has_permission("Sales Order", doc=sales_order, ptype="read", throw=True)
	frappe.has_permission("Delivery Note", doc=delivery_note, ptype="write", throw=True)

	order = lock_sales_order(sales_order)
	dn = validate_editable_packing_dn(order, delivery_note)

	selected, selects_all = resolve_picks_against_package(dn, items)
	validate_packing_slip_edits(dn, selected, unpacking=selects_all)
	pkg_no = get_package_number(order.name, dn.name)
	label_invalidated = bool(dn.custom_label_printed_at)

	if selects_all:
		frappe.has_permission("Delivery Note", doc=delivery_note, ptype="delete", throw=True)
		delete_draft_package_dn(dn)
		log_fulfilment_event(
			order.name,
			_("Package {0} unpacked · items back in To ship").format(pkg_no),
			"lucide-undo-2",
		)
		update_sales_order_ecommerce_status(order.name)
		return {"unpacked": True, "package_no": pkg_no, "label_invalidated": label_invalidated}

	kept_ratio = 1.0 - compute_dn_moved_ratio(dn, selected)
	deduct_picks_from_dn(dn, selected)
	scale_dn_fixed_charges(dn, kept_ratio)
	if label_invalidated:
		dn.custom_label_printed_at = None
	dn.calculate_taxes_and_totals()
	dn.save()

	total_units = sum(selected.values())
	log_fulfilment_event(
		order.name,
		_("Removed {0} from Package {1} · back in To ship").format(units_text(total_units), pkg_no),
		"lucide-package-minus",
	)
	update_sales_order_ecommerce_status(order.name)
	return {
		"unpacked": False,
		"delivery_note": dn.name,
		"package_no": pkg_no,
		"label_invalidated": label_invalidated,
	}


@frappe.whitelist(methods=["POST"])
def mark_package_fulfilled(sales_order: str, delivery_note: str):
	"""Submit a Packing package's Draft Delivery Note to mark it Shipped."""
	frappe.has_permission("Delivery Note", doc=delivery_note, ptype="submit", throw=True)

	order = lock_sales_order(sales_order)
	dn = validate_package_dn(order.name, delivery_note)
	if dn.docstatus != 0:
		frappe.throw(_("This package has already been shipped."))
	if cint(dn.custom_fulfilment_on_hold):
		frappe.throw(_("Release the hold before marking this package as shipped."))

	pkg_no = get_package_number(order.name, dn.name)
	dn.custom_fulfilment_status = "Fulfilled"
	dn.custom_fulfilled_at = now_datetime()
	dn.save()
	dn.submit()

	total_units = sum(flt(row.qty) for row in dn.items)
	log_fulfilment_event(
		order.name,
		_("Package {0} marked as shipped · {1}").format(pkg_no, units_text(total_units)),
		"lucide-truck",
	)
	update_sales_order_ecommerce_status(order.name)
	telemetry.capture("order_fulfilled")
	return {"delivery_note": dn.name}


@frappe.whitelist(methods=["POST"])
def unpack_package(sales_order: str, delivery_note: str):
	"""Delete a Packing package (Draft Delivery Note) so its items return to To ship."""
	frappe.has_permission("Delivery Note", doc=delivery_note, ptype="delete", throw=True)

	order = lock_sales_order(sales_order)
	dn = validate_package_dn(order.name, delivery_note)
	if dn.docstatus != 0:
		frappe.throw(_("Only a package being packed can be unpacked."))
	if cint(dn.custom_fulfilment_on_hold):
		frappe.throw(_("Release the hold before unpacking this package."))
	validate_packing_slip_edits(dn, unpacking=True)

	pkg_no = get_package_number(order.name, dn.name)
	delete_draft_package_dn(dn)

	log_fulfilment_event(
		order.name,
		_("Package {0} unpacked · items back in To ship").format(pkg_no),
		"lucide-undo-2",
	)
	update_sales_order_ecommerce_status(order.name)
	return {"unpacked": True}


@frappe.whitelist(methods=["POST"])
def cancel_package_fulfilment(sales_order: str, delivery_note: str):
	"""Cancel a Shipped package's Delivery Note so its items return to To ship."""
	frappe.has_permission("Delivery Note", doc=delivery_note, ptype="cancel", throw=True)

	order = lock_sales_order(sales_order)
	dn = validate_package_dn(order.name, delivery_note)
	if dn.docstatus != 1:
		frappe.throw(_("Only a shipped package can have its shipment cancelled."))
	if cint(dn.custom_fulfilment_on_hold):
		frappe.throw(_("Release the hold before cancelling this package's shipment."))
	if cstr(dn.custom_fulfilment_status) == "Delivered":
		frappe.throw(_("Mark the package as not delivered before cancelling its shipment."))

	shipment = get_linked_shipment_doc(dn.name)
	if shipment:
		if shipment.custom_order_ref and shipment.custom_shipment_status in CANCELLABLE_STATUSES:
			frappe.throw(
				_("Cancel shipment {0} with the carrier before cancelling this package.").format(
					shipment.name
				)
			)
		if shipment.docstatus == 0:
			frappe.delete_doc("Shipment", shipment.name)
		elif shipment.docstatus == 1:
			shipment.cancel()

	pkg_no = get_package_number(order.name, dn.name)
	dn.cancel()

	log_fulfilment_event(
		order.name,
		_("Shipment of Package {0} cancelled · items back in To ship").format(pkg_no),
		"lucide-ban",
	)
	update_sales_order_ecommerce_status(order.name)
	return {"cancelled": True}


@frappe.whitelist(methods=["POST"])
def hold_package(sales_order: str, delivery_note: str, reason: str, note: str | None = None):
	"""Put a Processing or Fulfilled package on hold without blocking the Sales Order."""
	frappe.has_permission("Delivery Note", doc=delivery_note, ptype="write", throw=True)

	order = lock_sales_order(sales_order)
	dn = validate_package_dn(order.name, delivery_note)
	if dn.docstatus == 2:
		frappe.throw(_("Cannot put a cancelled package on hold."))
	if cstr(dn.custom_fulfilment_status) == "Delivered":
		frappe.throw(_("Cannot put a delivered package on hold."))

	clean_reason = cstr(reason).strip() or _("Other")
	clean_note = cstr(note or "").strip()
	held_at = now_datetime()
	dn.db_set(
		{
			"custom_fulfilment_on_hold": 1,
			"custom_hold_reason": clean_reason,
			"custom_hold_note": clean_note,
			"custom_held_at": held_at,
		}
	)

	shipment = get_linked_shipment_doc(dn.name)
	if shipment and cstr(shipment.custom_shipment_status) not in ("Delivered", "Cancelled", "RTO", "Lost"):
		update_package_shipment(
			shipment,
			{
				"custom_status_before_hold": shipment.custom_status_before_hold
				or shipment.custom_shipment_status,
				"custom_shipment_status": "On Hold",
			},
		)

	pkg_no = get_package_number(order.name, dn.name)
	suffix = f". {clean_note}" if clean_note else ""
	log_fulfilment_event(
		order.name,
		_("Package {0} put on hold · {1}{2}").format(pkg_no, clean_reason, suffix),
		"lucide-circle-pause",
	)
	return {"held": True}


@frappe.whitelist(methods=["POST"])
def release_package_hold(sales_order: str, delivery_note: str):
	"""Release a package's hold and restore it to Processing or Fulfilled."""
	frappe.has_permission("Delivery Note", doc=delivery_note, ptype="write", throw=True)

	order = lock_sales_order(sales_order)
	dn = validate_package_dn(order.name, delivery_note)
	dn.db_set(
		{
			"custom_fulfilment_on_hold": 0,
			"custom_hold_reason": None,
			"custom_hold_note": None,
			"custom_held_at": None,
		}
	)

	shipment = get_linked_shipment_doc(dn.name)
	if shipment and cstr(shipment.custom_shipment_status) == "On Hold":
		restored = shipment.custom_status_before_hold or "Ready To Ship"
		update_package_shipment(
			shipment, {"custom_shipment_status": restored, "custom_status_before_hold": None}
		)

	pkg_no = get_package_number(order.name, dn.name)
	log_fulfilment_event(
		order.name,
		_("Hold released on Package {0}").format(pkg_no),
		"lucide-circle-play",
	)
	return {"released": True}


@frappe.whitelist(methods=["POST"])
def set_package_tracking(
	sales_order: str,
	delivery_note: str,
	courier: str,
	number: str,
	url: str | None = None,
	notify: int | bool = False,
):
	"""Add or edit courier tracking details on a fulfilled or delivered package."""
	frappe.has_permission("Delivery Note", doc=delivery_note, ptype="write", throw=True)

	order = lock_sales_order(sales_order)
	dn = validate_package_dn(order.name, delivery_note)
	if dn.docstatus != 1:
		frappe.throw(_("Mark the package as shipped before adding tracking."))

	clean_courier = cstr(courier).strip() or _("Courier")
	clean_number = cstr(number).strip()
	if not clean_number:
		frappe.throw(_("Enter a tracking ID."))
	clean_url = cstr(url or "").strip()
	if clean_url:
		validate_url(clean_url, throw=True, valid_schemes=("http", "https"))

	shipment = get_linked_shipment_doc(dn.name)
	is_edit = bool(dn.custom_tracking_number or (shipment and shipment.awb_number))
	dn.db_set(
		{
			"custom_tracking_carrier": clean_courier,
			"custom_tracking_number": clean_number,
			"custom_tracking_url": clean_url,
		}
	)

	if shipment:
		updates = {"carrier": clean_courier, "awb_number": clean_number, "tracking_url": clean_url}
		if cstr(shipment.custom_shipment_status) in ("Draft", "Ready To Ship"):
			updates["custom_shipment_status"] = "In Transit"
		update_package_shipment(shipment, updates)

	pkg_no = get_package_number(order.name, dn.name)
	action_word = _("changed") if is_edit else _("added")
	log_fulfilment_event(
		order.name,
		_("Package {0} tracking {1}").format(pkg_no, action_word),
		"lucide-map-pin",
		detail=f"{clean_courier} {clean_number}",
	)

	notified = False
	if cint(notify):
		notified = send_tracking_email(order, dn, clean_courier, clean_number, clean_url)
	return {
		"tracking": {"courier": clean_courier, "number": clean_number, "url": clean_url},
		"notified": notified,
	}


def send_tracking_email(order, dn, courier: str, number: str, url: str) -> bool:
	recipient = get_order_recipient(order)
	if not recipient:
		return False
	if not frappe.flags.mute_emails and not EmailAccount.find_outgoing():
		return False
	line_items = [
		{"item_code": row.item_code, "item_name": row.item_name, "qty": flt(row.qty)} for row in dn.items
	]
	send_order_email(
		"order_shipment_dispatched",
		order,
		[recipient],
		{
			"carrier": courier,
			"awb": number,
			"tracking_url": url,
			"line_items": line_items,
		},
	)
	first_name = (order.customer_name or order.customer or "").split(" ")[0]
	log_fulfilment_event(
		order.name,
		_("Emailed {0} the tracking link").format(first_name or _("customer")),
		"lucide-mail",
	)
	return True


@frappe.whitelist(methods=["POST"])
def mark_package_delivered(
	sales_order: str,
	delivery_note: str,
	collected: str | None = None,
	amount: float | None = None,
	request_key: str | None = None,
):
	"""Mark a fulfilled package delivered, optionally recording COD collection."""
	return run_once_per_request_key(
		"mark_package_delivered",
		request_key,
		[sales_order, delivery_note, collected or "no", None if amount is None else flt(amount)],
		lambda: deliver_package(sales_order, delivery_note, collected, amount),
	)


def deliver_package(sales_order: str, delivery_note: str, collected: str | None, amount: float | None):
	if collected not in (None, "", "cash", "upi", "no"):
		frappe.throw(_("Choose cash, UPI, or not collected."))
	collected = collected or "no"
	if collected in ("cash", "upi"):
		require_payment_permission(sales_order)
	frappe.has_permission("Delivery Note", doc=delivery_note, ptype="write", throw=True)

	order = lock_sales_order(sales_order)
	dn = validate_package_dn(order.name, delivery_note)
	if cstr(dn.custom_fulfilment_status) == "Delivered":
		frappe.throw(_("Already delivered. Refresh this order before recording a payment."))
	if dn.docstatus != 1:
		frappe.throw(_("Only a shipped package can be marked as delivered."))
	if cint(dn.custom_fulfilment_on_hold):
		frappe.throw(_("Release the hold before marking this package as delivered."))

	due = get_order_due(order)
	collection_amount = due if amount is None else flt(amount)
	if collected in ("cash", "upi") and (collection_amount <= 0 or collection_amount > due):
		frappe.throw(_("Collection amount must be positive and cannot exceed the order balance."))
	# Ensure a Sales Invoice exists for COD orders so `invoice_cod_order` does not auto-book uncollected cash.
	is_cod = order.custom_ecommerce_payment_mode == COD_PAYMENT_MODE
	if is_cod and collected in ("cash", "upi", "no"):
		due = get_order_due(order)
		if due > 0:
			invoice = ensure_sales_invoice(order, collection_amount if collected != "no" else 0)
			if collected in ("cash", "upi"):
				display_method = _("UPI on delivery") if collected == "upi" else _("Cash on delivery")
				submit_order_payment_entry(order, invoice, collection_amount, display_method)
				how = _("by UPI") if collected == "upi" else _("in cash")
				log_fulfilment_event(
					order.name,
					_("{0} collected {1} on delivery").format(
						format_amount(collection_amount, order.currency), how
					),
					"lucide-banknote",
					tone="green",
				)
				if get_order_due(order) <= 0:
					fire_event("order_paid", "Sales Order", order.name)

	delivered_at = now_datetime()
	dn.db_set({"custom_fulfilment_status": "Delivered", "custom_delivered_at": delivered_at})

	shipment = get_linked_shipment_doc(dn.name)
	if shipment and cstr(shipment.custom_shipment_status) != "Delivered":
		update_package_shipment(shipment, {"custom_shipment_status": "Delivered"})

	pkg_no = get_package_number(order.name, dn.name)
	log_fulfilment_event(
		order.name,
		_("Package {0} marked as delivered").format(pkg_no),
		"lucide-circle-check",
	)

	update_sales_order_ecommerce_status(order.name)
	return {"delivered": True}


@frappe.whitelist(methods=["POST"])
def mark_package_not_delivered(sales_order: str, delivery_note: str):
	"""Move a delivered package back to Fulfilled."""
	frappe.has_permission("Delivery Note", doc=delivery_note, ptype="write", throw=True)

	order = lock_sales_order(sales_order)
	dn = validate_package_dn(order.name, delivery_note)
	if dn.docstatus != 1:
		frappe.throw(_("Only a delivered package can be marked as not delivered."))

	dn.db_set({"custom_fulfilment_status": "Fulfilled", "custom_delivered_at": None})

	shipment = get_linked_shipment_doc(dn.name)
	if shipment and cstr(shipment.custom_shipment_status) == "Delivered":
		restored = "In Transit" if shipment.awb_number else "Ready To Ship"
		update_package_shipment(shipment, {"custom_shipment_status": restored})

	pkg_no = get_package_number(order.name, dn.name)
	log_fulfilment_event(
		order.name,
		_("Package {0} marked as not delivered").format(pkg_no),
		"lucide-circle-dashed",
	)
	update_sales_order_ecommerce_status(order.name)
	return {"delivered": False}


@frappe.whitelist(methods=["POST"])
def record_payment(
	sales_order: str,
	amount: float,
	method: str = "Cash",
	request_key: str | None = None,
	expected_due: float | None = None,
):
	"""Record money received outside checkout (COD, UPI, bank transfer, courier remittance)."""
	return run_once_per_request_key(
		"record_payment",
		request_key,
		[sales_order, flt(amount), cstr(method).strip() or "Cash"],
		lambda: book_order_payment(sales_order, amount, method, expected_due),
	)


def book_order_payment(
	sales_order: str, amount: float, method: str, expected_due: float | None = None
) -> dict:
	require_payment_permission(sales_order)

	order = lock_sales_order(sales_order)
	if order.docstatus == 2:
		frappe.throw(_("Cannot record a payment on a cancelled order."))

	precision = frappe.get_precision("Sales Order", "grand_total", order.currency)
	paid_amount = flt(amount, precision)
	if paid_amount <= 0:
		frappe.throw(_("Payment amount must be greater than zero."))

	due = flt(get_order_due(order), precision)
	if expected_due is not None and flt(expected_due, precision) != due:
		frappe.throw(_("The balance changed. Refresh the order and check its payments."))
	if due <= 0:
		frappe.throw(_("This order is already paid in full."))
	if paid_amount > due:
		frappe.throw(_("Payment amount cannot exceed the due balance of {0}.").format(due))

	display_method = cstr(method).strip() or _("Cash")
	invoice = ensure_sales_invoice(order, paid_amount)
	pe = submit_order_payment_entry(order, invoice, paid_amount, display_method)

	log_fulfilment_event(
		order.name,
		_("{0} received · {1}").format(format_amount(paid_amount, order.currency), display_method),
		"lucide-banknote",
		tone="green",
	)
	if get_order_due(order) <= 0:
		fire_event("order_paid", "Sales Order", order.name)
	return {"payment_entry": pe.name}


@frappe.whitelist(methods=["POST"])
def record_label_printed(
	sales_order: str,
	delivery_note: str,
	paper_size: str | None = None,
	revision: str | None = None,
):
	"""Record that a shipping label was printed for a package."""
	frappe.has_permission("Delivery Note", doc=delivery_note, ptype="write", throw=True)

	order = lock_sales_order(sales_order)
	dn = validate_package_dn(order.name, delivery_note)
	if dn.docstatus == 2:
		frappe.throw(_("Cannot print a label for a cancelled package."))

	packages, unfulfilled_lines = read_order_packages(order.name, order.items, for_update=True)
	pkg = next((entry for entry in packages if entry["id"] == dn.name), None)
	pkg_no = pkg["no"] if pkg else get_package_number(order.name, dn.name)

	payments = read_order_payments_detail(order.name, for_update=True)
	paid_amount = sum(flt(row["amount"]) for row in payments)
	company_name = frappe.db.get_single_value("Commera Settings", "store_name") or order.company
	label_ctx = build_label_order_context(
		order,
		packages,
		unfulfilled_lines,
		paid_amount,
		company_name=company_name,
		company_address=get_company_ship_from_address(order),
		shipping_address=get_shipping_address(order),
		phone=get_order_phone(order),
	)
	attach_package_label_revisions(packages, label_ctx)
	if revision is not None and (not pkg or cstr(revision) != pkg["revision"]):
		frappe.throw(
			_("This package changed since the label was opened. Reload and print the updated label.")
		)
	if pkg and pkg.get("carrier_label_mismatch"):
		mismatch = pkg["carrier_label_mismatch"]
		booked_str = format_amount(mismatch["booked_cod"], order.currency)
		expected_str = format_amount(mismatch["expected_cod"], order.currency)
		shipment_name = pkg.get("shipment") or dn.name
		if mismatch["expected_cod"] <= 0:
			frappe.throw(
				_(
					"This carrier label was booked to collect {0} COD, but no cash is due now. Cancel and rebook shipment {1} before printing its label."
				).format(booked_str, shipment_name)
			)
		if mismatch["booked_cod"] <= 0:
			frappe.throw(
				_(
					"This carrier label was booked as prepaid, but {0} is due on delivery. Cancel and rebook shipment {1} before printing its label."
				).format(expected_str, shipment_name)
			)
		frappe.throw(
			_(
				"This carrier label was booked to collect {0} COD, but {1} is now due. Cancel and rebook shipment {2} before printing its label."
			).format(booked_str, expected_str, shipment_name)
		)

	printed_at = now_datetime()
	dn.db_set("custom_label_printed_at", printed_at)

	size_suffix = f" · {cstr(paper_size).strip()}" if paper_size else ""
	log_fulfilment_event(
		order.name,
		_("Shipping label printed for Package {0}{1}").format(pkg_no, size_suffix),
		"lucide-printer",
	)
	return {"printed_at": cstr(printed_at)}


def get_order_due(order) -> float:
	"""The balance under the order lock: payments read as committed, summed at currency precision."""
	payments = read_order_payments_detail(order.name, for_update=True)
	precision = frappe.get_precision("Sales Order", "grand_total", order.currency)
	paid = flt(sum(flt(row["amount"]) for row in payments), precision)
	total = flt(payable_total(order), precision)
	return max(flt(total - paid, precision), 0.0)


def order_outstanding_invoices(order):
	"""Read under the order lock as committed, so a payment booked while this request waited counts."""
	with latest_committed_reads():
		names = frappe.db.get_values(
			"Sales Invoice Item",
			{"sales_order": order.name, "docstatus": 1},
			"parent",
			pluck=True,
			for_update=True,
		)
		if not names:
			return []
		invoice_names = frappe.db.get_values(
			"Sales Invoice",
			{"name": ["in", names], "docstatus": 1, "is_return": 0, "outstanding_amount": [">", 0]},
			"name",
			pluck=True,
			order_by="posting_date asc, creation asc",
			for_update=True,
		)
		return [frappe.get_doc("Sales Invoice", name, for_update=True) for name in invoice_names]


def invoice_order_amount(invoice, amount):
	return (
		flt(amount)
		if invoice.party_account_currency == invoice.currency
		else flt(amount) / flt(invoice.conversion_rate or 1)
	)


def ensure_sales_invoice(order, paid_amount=0):
	invoices = order_outstanding_invoices(order)
	if paid_amount > 0 and any(
		row.sales_order and row.sales_order != order.name for invoice in invoices for row in invoice.items
	):
		frappe.throw(_("This order shares an invoice with another order. Record its payment in ERPNext."))
	available = sum(invoice_order_amount(invoice, invoice.outstanding_amount) for invoice in invoices)
	if not invoices or (available < paid_amount and flt(order.per_billed) < 100):
		with system_user_session():
			if order.docstatus == 0:
				order.flags.ignore_permissions = True
				order.submit()
			invoice = make_sales_invoice(order.name, ignore_permissions=True)
			keep_accepted_addresses(invoice, order)
			invoice.flags.ignore_permissions = True
			invoice.insert()
			invoice.submit()
			invoices.append(invoice)
	return invoices


def resolve_mode_of_payment(display_method: str, company: str) -> tuple[str | None, str | None, str | None]:
	"""Find the best matching Mode of Payment with a configured account for the company."""
	candidates = list(
		dict.fromkeys(
			[display_method, *PAYMENT_MODE_FALLBACKS.get(display_method, ()), "Cash", COD_PAYMENT_MODE]
		)
	)
	for candidate in candidates:
		if not candidate or not frappe.db.exists("Mode of Payment", candidate):
			continue
		if not frappe.db.get_value(
			"Mode of Payment Account", {"parent": candidate, "company": company}, "default_account"
		):
			continue
		bank = get_default_bank_cash_account(company, "Cash", mode_of_payment=candidate, fetch_balance=False)
		if bank and bank.get("account"):
			return candidate, bank.get("account"), bank.get("account_currency")

	bank = get_default_bank_cash_account(company, "Cash", fetch_balance=False)
	return None, bank.get("account") if bank else None, bank.get("account_currency") if bank else None


def submit_order_payment_entry(order, invoices, paid_amount: float, display_method: str):
	"""Allocate the receipt across outstanding invoices without creating an advance."""
	with system_user_session():
		remaining = paid_amount
		payment_entry = None
		for invoice in invoices:
			share = min(remaining, invoice_order_amount(invoice, invoice.outstanding_amount))
			if share <= 0:
				continue
			mode, account, account_currency = resolve_mode_of_payment(display_method, invoice.company)
			part = get_payment_entry(
				"Sales Invoice",
				invoice.name,
				party_amount=convert_invoice_amount(invoice, share, invoice.party_account_currency),
				bank_account=account,
				bank_amount=convert_invoice_amount(invoice, share, account_currency),
			)
			if payment_entry is None:
				payment_entry = part
			else:
				payment_entry.paid_amount += part.paid_amount
				payment_entry.received_amount += part.received_amount
				for reference in part.references:
					payment_entry.append("references", reference.as_dict())
			remaining = flt(remaining - share, 6)
		if remaining > 0.000001 or payment_entry is None:
			frappe.throw(_("Outstanding invoices cannot cover this payment."))
		payment_entry.mode_of_payment = mode
		payment_entry.reference_no = order.name
		payment_entry.reference_date = getdate()
		payment_entry.custom_remarks = 1
		payment_entry.remarks = f"{PAYMENT_REMARK_PREFIX}{display_method}"
		payment_entry.flags.ignore_permissions = True
		payment_entry.insert()
		payment_entry.submit()
		return payment_entry
