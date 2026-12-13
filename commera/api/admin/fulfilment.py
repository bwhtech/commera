# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import hashlib
import json

import frappe
from erpnext.accounts.doctype.journal_entry.journal_entry import get_default_bank_cash_account
from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry
from erpnext.stock.doctype.serial_no.serial_no import get_serial_nos
from frappe import _
from frappe.email.doctype.email_account.email_account import EmailAccount
from frappe.query_builder import Order
from frappe.utils import validate_url
from frappe.utils.data import cint, cstr, flt, getdate, now_datetime

from commera import telemetry
from commera.api.payments import (
	convert_invoice_amount,
	keep_accepted_addresses,
)
from commera.compat import make_delivery_note, make_sales_invoice
from commera.core import COD_PAYMENT_MODE, latest_committed_reads, system_user_session
from commera.localization.formatter import Formatter
from commera.notifications import get_order_recipient, send_order_email
from commera.plugin_events import fire_event
from commera.roles import is_commera_admin
from commera.shipping.shipment import CANCELLABLE_STATUSES, lock_booking
from commera.utils import get_lines_the_store_ships, update_sales_order_ecommerce_status

FULFILMENT_LOG_SUBJECT = "commera_fulfilment"
PAYMENT_REMARK_PREFIX = "Commera payment · "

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


def units_text(qty: float) -> str:
	n = int(qty) if flt(qty) == int(qty) else flt(qty)
	return _("1 unit") if n == 1 else _("{0} units").format(n)


def format_amount(amount: float, currency: str | None) -> str:
	return Formatter.current().money_text(amount, currency, precision=0 if flt(amount).is_integer() else 2)


def log_fulfilment_event(
	sales_order: str,
	text: str,
	icon: str = "lucide-circle-dot",
	*,
	detail: str | None = None,
	tone: str | None = None,
	at=None,
):
	"""Persist one merchant-facing timeline entry on the Sales Order."""
	payload = {"text": text, "icon": icon}
	if detail:
		payload["detail"] = detail
	if tone:
		payload["tone"] = tone
	comment = frappe.get_doc(
		{
			"doctype": "Comment",
			"comment_type": "Info",
			"reference_doctype": "Sales Order",
			"reference_name": sales_order,
			"subject": FULFILMENT_LOG_SUBJECT,
			"content": json.dumps(payload),
		}
	)
	comment.flags.ignore_permissions = True
	comment.insert()
	if at:
		comment.db_set("creation", at, update_modified=False)
	return comment.name


def read_active_order_dn_rows(sales_order: str, *, for_update: bool = False) -> tuple[list, list]:
	"""Read active non-return Delivery Notes and their items; use `for_update=True` under an order lock."""
	if for_update:
		with latest_committed_reads():
			dni = frappe.qb.DocType("Delivery Note Item")
			dn_tbl = frappe.qb.DocType("Delivery Note")
			dn_items = (
				frappe.qb.from_(dni)
				.select(
					dni.name,
					dni.parent,
					dni.idx,
					dni.so_detail,
					dni.item_code,
					dni.qty,
					dni.rate,
					dni.amount,
				)
				.where(dni.against_sales_order == sales_order)
				.where(dni.docstatus < 2)
				.orderby(dni.idx)
				.for_update()
				.run(as_dict=True)
			)
			dn_names = list(dict.fromkeys(cstr(row.parent) for row in dn_items))
			if not dn_names:
				return [], []
			notes = (
				frappe.qb.from_(dn_tbl)
				.select(
					dn_tbl.name,
					dn_tbl.docstatus,
					dn_tbl.is_return,
					dn_tbl.creation,
					dn_tbl.posting_date,
					dn_tbl.posting_time,
					dn_tbl.discount_amount,
					dn_tbl.additional_discount_percentage,
					dn_tbl.custom_code_order_discount,
					dn_tbl.custom_fulfilment_status,
					dn_tbl.custom_fulfilment_on_hold,
					dn_tbl.custom_hold_reason,
					dn_tbl.custom_hold_note,
					dn_tbl.custom_held_at,
					dn_tbl.custom_fulfilled_at,
					dn_tbl.custom_delivered_at,
					dn_tbl.custom_label_printed_at,
					dn_tbl.custom_tracking_carrier,
					dn_tbl.custom_tracking_number,
					dn_tbl.custom_tracking_url,
				)
				.where(dn_tbl.name.isin(dn_names))
				.where(dn_tbl.docstatus < 2)
				.where(dn_tbl.is_return == 0)
				.orderby(dn_tbl.creation)
				.orderby(dn_tbl.name)
				.for_update()
				.run(as_dict=True)
			)
			return dn_items, notes

	dn_items = frappe.get_all(
		"Delivery Note Item",
		filters={"against_sales_order": sales_order, "docstatus": ["<", 2]},
		fields=["name", "parent", "idx", "so_detail", "item_code", "qty", "rate", "amount"],
		order_by="idx asc",
	)
	dn_names = list(dict.fromkeys(cstr(row.parent) for row in dn_items))
	if not dn_names:
		return [], []

	dn_fields = [
		"name",
		"docstatus",
		"is_return",
		"creation",
		"posting_date",
		"posting_time",
		"discount_amount",
		"additional_discount_percentage",
		"custom_code_order_discount",
		"custom_fulfilment_status",
		"custom_fulfilment_on_hold",
		"custom_hold_reason",
		"custom_hold_note",
		"custom_held_at",
		"custom_fulfilled_at",
		"custom_delivered_at",
		"custom_label_printed_at",
		"custom_tracking_carrier",
		"custom_tracking_number",
		"custom_tracking_url",
	]
	notes = frappe.get_all(
		"Delivery Note",
		filters={"name": ["in", dn_names], "docstatus": ["<", 2], "is_return": 0},
		fields=dn_fields,
		order_by="creation asc, name asc",
	)
	return dn_items, notes


def read_order_packages(
	sales_order: str, order_lines: list, *, for_update: bool = False
) -> tuple[list[dict], list[dict]]:
	"""Return `(packages, unfulfilled_lines)` from non-cancelled, non-return Delivery Notes."""
	dn_items, notes = read_active_order_dn_rows(sales_order, for_update=for_update)
	if not notes:
		return [], build_unfulfilled_lines(order_lines, {})

	note_names = [cstr(note.name) for note in notes]
	shipments_by_dn = read_package_shipments(note_names, for_update=for_update)

	items_by_dn: dict[str, list] = {}
	allocated_by_detail: dict[str, float] = {}
	note_name_set = set(note_names)
	for row in dn_items:
		parent = cstr(row.parent)
		if parent not in note_name_set:
			continue
		items_by_dn.setdefault(parent, []).append(
			{
				"dn_detail": cstr(row.name),
				"so_detail": row.so_detail,
				"item_code": row.item_code,
				"qty": flt(row.qty),
				"rate": flt(row.rate),
				"amount": flt(row.amount),
			}
		)
		if row.so_detail:
			allocated_by_detail[cstr(row.so_detail)] = allocated_by_detail.get(
				cstr(row.so_detail), 0.0
			) + flt(row.qty)

	if for_update:
		with latest_committed_reads():
			order_status = frappe.db.get_value(
				"Sales Order", sales_order, "custom_ecommerce_status", for_update=True
			)
	else:
		order_status = frappe.db.get_value("Sales Order", sales_order, "custom_ecommerce_status")
	packages = []
	for index, note in enumerate(notes, start=1):
		dn_name = cstr(note.name)
		shipment = shipments_by_dn.get(dn_name)
		status = resolve_package_status(note, shipment, order_status)
		held = resolve_package_hold(note, shipment)
		tracking = resolve_package_tracking(note, shipment)
		lines = items_by_dn.get(dn_name, [])
		label_url = shipment.custom_label_url if shipment else None
		booked_cod_amount = (
			(flt(shipment.custom_cod_amount, 2) if cint(shipment.custom_cod) else 0.0)
			if shipment and label_url
			else None
		)
		posted_at = f"{note.posting_date} {note.posting_time or '00:00:00'}"
		fulfilled_at = note.custom_fulfilled_at or (posted_at if cint(note.docstatus) == 1 else None)
		delivered_at = note.custom_delivered_at or (
			shipment.modified if shipment and cstr(shipment.custom_shipment_status) == "Delivered" else None
		)
		if status == "delivered" and not delivered_at:
			delivered_at = posted_at
		packages.append(
			{
				"id": dn_name,
				"no": index,
				"status": status,
				"held": held,
				"lines": lines,
				"created_at": cstr(note.creation),
				"fulfilled_at": cstr(fulfilled_at) if fulfilled_at else None,
				"delivered_at": cstr(delivered_at) if delivered_at else None,
				"label_printed_at": cstr(note.custom_label_printed_at)
				if note.custom_label_printed_at
				else None,
				"tracking": tracking,
				"shipment": cstr(shipment.name) if shipment else None,
				"label_url": label_url,
				"booked_cod_amount": booked_cod_amount,
				"carrier_label_mismatch": None,
				"revision": build_package_revision(
					index, status, held, tracking, label_url, lines, booked_cod_amount=booked_cod_amount
				),
			}
		)

	return packages, build_unfulfilled_lines(order_lines, allocated_by_detail)


def build_label_order_context(
	order,
	packages: list[dict],
	unfulfilled_lines: list[dict],
	paid_amount: float,
	*,
	company_name: str | None,
	company_address: str | None,
	shipping_address: str | None,
	phone: str | None,
) -> dict:
	"""Order-level fields rendered on or driving COD collection for every shipping label."""
	return {
		"company_name": cstr(company_name or ""),
		"company_address": cstr(company_address or ""),
		"customer": cstr(order.customer_name or order.customer or ""),
		"shipping_address": cstr(shipping_address or ""),
		"phone": cstr(phone or ""),
		"currency": cstr(order.currency or ""),
		"is_cod": bool(order.custom_ecommerce_payment_mode == COD_PAYMENT_MODE),
		"grand_total": flt(order.grand_total),
		"total": flt(order.total),
		"paid_amount": flt(paid_amount),
		"pending_packages": sum(1 for pkg in packages if pkg["status"] != "delivered"),
		"unfulfilled_units": sum(flt(line["qty"]) for line in unfulfilled_lines),
	}


def compute_package_cod_amount(order_ctx: dict, pkg: dict) -> float:
	"""Expected cash to collect on delivery for this package, matching dashboard `packageCodAmount`."""
	if not order_ctx.get("is_cod") or pkg.get("status") == "delivered":
		return 0.0
	due = max(flt(order_ctx.get("grand_total")) - flt(order_ctx.get("paid_amount")), 0.0)
	if due <= 0:
		return 0.0
	if cint(order_ctx.get("pending_packages")) <= 1 and flt(order_ctx.get("unfulfilled_units")) <= 0:
		return flt(due, 2)
	item_total = sum(flt(line.get("amount")) for line in pkg.get("lines") or [])
	order_items = flt(order_ctx.get("total")) or flt(order_ctx.get("grand_total")) or 1.0
	share = item_total / order_items
	return min(flt(due, 2), flt(share * flt(order_ctx.get("grand_total")), 2))


def attach_package_label_revisions(packages: list[dict], order_ctx: dict) -> None:
	"""Stamp each package with a revision and flag any booked carrier label whose COD amount is stale."""
	for pkg in packages:
		booked_cod = pkg.get("booked_cod_amount")
		if pkg.get("label_url") and booked_cod is not None:
			expected_cod = compute_package_cod_amount(order_ctx, pkg)
			booked_val = flt(booked_cod, 2)
			pkg["carrier_label_mismatch"] = (
				{"booked_cod": booked_val, "expected_cod": expected_cod}
				if abs(booked_val - expected_cod) > 0.01
				else None
			)
		else:
			pkg["carrier_label_mismatch"] = None
		pkg["revision"] = build_package_revision(
			pkg["no"],
			pkg["status"],
			pkg["held"],
			pkg["tracking"],
			pkg["label_url"],
			pkg["lines"],
			booked_cod_amount=booked_cod,
			order_ctx=order_ctx,
		)


def build_package_revision(
	no: int,
	status: str,
	held: dict | None,
	tracking: dict | None,
	label_url: str | None,
	lines: list[dict],
	*,
	booked_cod_amount: float | None = None,
	order_ctx: dict | None = None,
) -> str:
	"""Digest of everything rendered on a package's shipping label to reject stale print requests."""
	payload = {
		"no": cint(no),
		"status": cstr(status),
		"held": bool(held),
		"tracking": tracking,
		"label_url": cstr(label_url) if label_url else None,
		"booked_cod_amount": flt(booked_cod_amount, 2) if booked_cod_amount is not None else None,
		"lines": [
			[
				cstr(line.get("dn_detail")),
				cstr(line.get("so_detail")),
				cstr(line.get("item_code")),
				flt(line.get("qty")),
				flt(line.get("amount")),
			]
			for line in lines
		],
	}
	if order_ctx is not None:
		payload["order"] = order_ctx
	encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
	return hashlib.sha256(encoded).hexdigest()[:16]


def build_unfulfilled_lines(order_lines: list, allocated_by_detail: dict[str, float]) -> list[dict]:
	unfulfilled = []
	for row in order_lines:
		if cint(row.delivered_by_supplier):
			continue
		allocated = allocated_by_detail.get(cstr(row.name), 0.0)
		remaining = flt(row.qty) - allocated
		if remaining > 0:
			unfulfilled.append(
				{
					"so_detail": cstr(row.name),
					"item_code": row.item_code,
					"qty": remaining,
				}
			)
	return unfulfilled


def read_package_shipments(dn_names: list[str], *, for_update: bool = False) -> dict[str, frappe._dict]:
	if not dn_names:
		return {}
	if for_update:
		with latest_committed_reads():
			sdn = frappe.qb.DocType("Shipment Delivery Note")
			links = (
				frappe.qb.from_(sdn)
				.select(sdn.parent, sdn.delivery_note)
				.where(sdn.delivery_note.isin(dn_names))
				.where(sdn.docstatus < 2)
				.for_update()
				.run(as_dict=True)
			)
			if not links:
				return {}
			shipment_names = list({cstr(row.parent) for row in links})
			sh = frappe.qb.DocType("Shipment")
			shipment_rows = (
				frappe.qb.from_(sh)
				.select(
					sh.name,
					sh.docstatus,
					sh.carrier,
					sh.custom_shipping_provider,
					sh.awb_number,
					sh.tracking_url,
					sh.custom_shipment_status,
					sh.custom_label_url,
					sh.custom_cod,
					sh.custom_cod_amount,
					sh.custom_order_ref,
					sh.creation,
					sh.modified,
				)
				.where(sh.name.isin(shipment_names))
				.where(sh.docstatus < 2)
				.orderby(sh.creation, order=Order.desc)
				.for_update()
				.run(as_dict=True)
			)
	else:
		links = frappe.get_all(
			"Shipment Delivery Note",
			filters={"delivery_note": ["in", dn_names], "docstatus": ["<", 2]},
			fields=["parent", "delivery_note"],
		)
		if not links:
			return {}
		shipment_names = list({cstr(row.parent) for row in links})
		shipment_rows = frappe.get_all(
			"Shipment",
			filters={"name": ["in", shipment_names], "docstatus": ["<", 2]},
			fields=[
				"name",
				"docstatus",
				"carrier",
				"custom_shipping_provider",
				"awb_number",
				"tracking_url",
				"custom_shipment_status",
				"custom_label_url",
				"custom_cod",
				"custom_cod_amount",
				"custom_order_ref",
				"creation",
				"modified",
			],
			order_by="creation desc",
		)
	shipments = {cstr(row.name): row for row in shipment_rows}
	by_dn: dict[str, frappe._dict] = {}
	for link in links:
		shipment = shipments.get(cstr(link.parent))
		if not shipment or cstr(shipment.custom_shipment_status) == "Cancelled":
			continue
		dn = cstr(link.delivery_note)
		if dn not in by_dn or shipment.creation > by_dn[dn].creation:
			by_dn[dn] = shipment
	return by_dn


def resolve_package_status(note, shipment, order_status=None) -> str:
	if cint(note.docstatus) == 0:
		return "in_progress"
	if shipment and cstr(shipment.custom_shipment_status) == "Delivered":
		return "delivered"
	if cstr(note.custom_fulfilment_status) == "Delivered":
		return "delivered"
	if not note.custom_fulfilment_status and not shipment and order_status == "Delivered":
		return "delivered"
	return "fulfilled"


def resolve_package_hold(note, shipment) -> dict | None:
	if cint(note.custom_fulfilment_on_hold):
		return {
			"reason": note.custom_hold_reason or _("On hold"),
			"note": note.custom_hold_note or "",
			"at": cstr(note.custom_held_at or note.modified),
		}
	if shipment and cstr(shipment.custom_shipment_status) == "On Hold":
		return {
			"reason": _("On hold"),
			"note": "",
			"at": cstr(shipment.modified),
		}
	return None


def resolve_package_tracking(note, shipment) -> dict | None:
	number = (shipment.awb_number if shipment else None) or note.custom_tracking_number
	if not number:
		return None
	courier = (
		(shipment.carrier or shipment.custom_shipping_provider if shipment else None)
		or note.custom_tracking_carrier
		or _("Courier")
	)
	url = (shipment.tracking_url if shipment else None) or note.custom_tracking_url or ""
	return {"courier": courier, "number": number, "url": url}


def read_orders_payments_batch(
	order_names: list[str], orders: dict | list | None = None, *, for_update: bool = False
) -> dict[str, frappe._dict]:
	"""Batch allocated receipts attributable to each order in a constant number of queries."""
	names = [cstr(name) for name in order_names if name]
	if not names:
		return {}

	orders_by_name = {}
	if orders:
		rows = orders.values() if isinstance(orders, dict) else orders
		candidate = {cstr(row.name): row for row in rows if row.get("name")}
		if all(
			name in candidate
			and candidate[name].get("currency") is not None
			and candidate[name].get("conversion_rate") is not None
			for name in names
		):
			orders_by_name = {name: candidate[name] for name in names}
	if not orders_by_name:
		if for_update:
			with latest_committed_reads():
				so = frappe.qb.DocType("Sales Order")
				orders_by_name = {
					cstr(row.name): row
					for row in (
						frappe.qb.from_(so)
						.select(so.name, so.currency, so.conversion_rate)
						.where(so.name.isin(names))
						.for_update()
						.run(as_dict=True)
					)
				}
		else:
			orders_by_name = {
				cstr(row.name): row
				for row in frappe.get_all(
					"Sales Order",
					filters={"name": ["in", names]},
					fields=["name", "currency", "conversion_rate"],
				)
			}
	if not orders_by_name:
		return {}

	found_names = list(orders_by_name)
	sii_match = frappe.qb.DocType("Sales Invoice Item").as_("sii_match")
	si_match = frappe.qb.DocType("Sales Invoice").as_("si_match")
	matching_invoices = (
		frappe.qb.from_(sii_match)
		.join(si_match)
		.on(si_match.name == sii_match.parent)
		.select(si_match.name)
		.where(sii_match.sales_order.isin(found_names))
		.where(si_match.docstatus == 1)
		.where(si_match.is_return == 0)
	)
	sii = frappe.qb.DocType("Sales Invoice Item")
	si = frappe.qb.DocType("Sales Invoice")
	if for_update:
		with latest_committed_reads():
			matched_names = list(dict.fromkeys(matching_invoices.for_update().run(pluck=True)))
			inv_item_rows = (
				(
					frappe.qb.from_(sii)
					.join(si)
					.on(si.name == sii.parent)
					.select(
						si.name,
						si.currency,
						si.party_account_currency,
						si.conversion_rate,
						sii.sales_order,
						sii.base_net_amount,
					)
					.where(sii.parent.isin(matched_names))
					.for_update()
					.run(as_dict=True)
				)
				if matched_names
				else []
			)
	else:
		inv_item_rows = (
			frappe.qb.from_(sii)
			.join(si)
			.on(si.name == sii.parent)
			.select(
				si.name,
				si.currency,
				si.party_account_currency,
				si.conversion_rate,
				sii.sales_order,
				sii.base_net_amount,
			)
			.where(sii.parent.isin(matching_invoices))
		).run(as_dict=True)

	invoices = {}
	invoice_totals: dict[str, float] = {}
	invoice_order_shares: dict[str, dict[str, float]] = {}
	for item in inv_item_rows:
		inv_name = cstr(item.name)
		invoices.setdefault(inv_name, item)
		net = abs(flt(item.base_net_amount))
		invoice_totals[inv_name] = invoice_totals.get(inv_name, 0.0) + net
		if item.sales_order:
			so_name = cstr(item.sales_order)
			shares = invoice_order_shares.setdefault(inv_name, {})
			shares[so_name] = shares.get(so_name, 0.0) + net

	per = frappe.qb.DocType("Payment Entry Reference")
	pe = frappe.qb.DocType("Payment Entry")
	so_match = (per.reference_doctype == "Sales Order") & per.reference_name.isin(found_names)
	ref_cond = (
		so_match | ((per.reference_doctype == "Sales Invoice") & per.reference_name.isin(list(invoices)))
		if invoices
		else so_match
	)
	refs_query = (
		frappe.qb.from_(per)
		.join(pe)
		.on(pe.name == per.parent)
		.select(
			pe.name.as_("entry_name"),
			pe.paid_from_account_currency,
			pe.source_exchange_rate,
			pe.mode_of_payment,
			pe.reference_no,
			pe.party_type,
			pe.party,
			pe.company,
			pe.posting_date,
			pe.creation,
			pe.remarks,
			per.reference_doctype,
			per.reference_name,
			per.allocated_amount,
		)
		.where(pe.docstatus == 1)
		.where(pe.payment_type == "Receive")
		.where(ref_cond)
	)
	if for_update:
		with latest_committed_reads():
			refs = refs_query.for_update().run(as_dict=True)
	else:
		refs = refs_query.run(as_dict=True)

	entries_meta: dict[str, frappe._dict] = {}
	per_order_entries: dict[str, dict[str, list[float]]] = {}
	for ref in refs:
		entry_name = cstr(ref.entry_name)
		entries_meta.setdefault(entry_name, ref)
		allocated = flt(ref.allocated_amount)
		if ref.reference_doctype == "Sales Invoice":
			inv_name = cstr(ref.reference_name)
			invoice = invoices.get(inv_name)
			total = invoice_totals.get(inv_name, 0.0)
			if not invoice or not total:
				continue
			base_allocated = allocated * (
				flt(invoice.conversion_rate or 1)
				if invoice.party_account_currency == invoice.currency
				else 1.0
			)
			for so_name, share in invoice_order_shares.get(inv_name, {}).items():
				order_row = orders_by_name.get(so_name)
				if not order_row:
					continue
				ratio = share / total
				base_amt = base_allocated * ratio
				order_amt = (
					allocated * ratio
					if invoice.party_account_currency == order_row.currency
					else base_amt / flt(order_row.conversion_rate or 1)
				)
				bucket = per_order_entries.setdefault(so_name, {}).setdefault(entry_name, [0.0, 0.0])
				bucket[0] += order_amt
				bucket[1] += base_amt
		else:
			so_name = cstr(ref.reference_name)
			order_row = orders_by_name.get(so_name)
			if not order_row:
				continue
			base_amt = allocated * flt(ref.source_exchange_rate or 1)
			order_amt = (
				allocated
				if ref.paid_from_account_currency == order_row.currency
				else base_amt / flt(order_row.conversion_rate or 1)
			)
			bucket = per_order_entries.setdefault(so_name, {}).setdefault(entry_name, [0.0, 0.0])
			bucket[0] += order_amt
			bucket[1] += base_amt

	result: dict[str, frappe._dict] = {}
	for so_name, entry_map in per_order_entries.items():
		order_row = orders_by_name[so_name]
		precision = frappe.get_precision("Sales Order", "grand_total", order_row.currency)
		payments = []
		received = 0.0
		base_received = 0.0
		for entry_name, (order_amt, base_amt) in entry_map.items():
			meta = entries_meta[entry_name]
			rounded_amt = flt(order_amt, precision)
			received += rounded_amt
			base_received += base_amt
			payments.append(
				{
					"id": entry_name,
					"entry": meta,
					"amount": rounded_amt,
					"at": cstr(meta.creation or meta.posting_date),
					"reference": meta.reference_no
					if meta.reference_no and meta.reference_no != so_name
					else "",
				}
			)
		payments.sort(key=lambda row: row["at"])
		result[so_name] = frappe._dict(
			received=flt(received, precision),
			base_received=flt(base_received),
			payments=payments,
		)
	return result


def read_order_payments_detail(
	sales_order: str, fallback_method: str | None = None, *, for_update: bool = False
) -> list[dict]:
	"""Read only allocated receipts attributable to this order, in its currency."""
	batch = read_orders_payments_batch([sales_order], for_update=for_update).get(cstr(sales_order))
	if not batch:
		return []
	return [
		{
			"id": row["id"],
			"method": extract_payment_method(row["entry"], fallback_method),
			"amount": row["amount"],
			"at": row["at"],
			"reference": row["reference"],
		}
		for row in batch.payments
	]


def extract_payment_method(entry, fallback_method: str | None = None) -> str:
	remarks = cstr(entry.remarks or "").strip()
	if remarks.startswith(PAYMENT_REMARK_PREFIX):
		return remarks[len(PAYMENT_REMARK_PREFIX) :].splitlines()[0].strip()
	mode = cstr(entry.mode_of_payment or "")
	if mode == COD_PAYMENT_MODE:
		return _("Cash on delivery")
	return mode or fallback_method or _("Payment")


def read_fulfilment_events(sales_order: str, order, payments: list[dict], packages: list[dict]) -> list[dict]:
	"""Build order timeline milestones: persisted fulfilment logs, payments, refunds, and order placement."""
	events = []
	logged_rows = frappe.get_all(
		"Comment",
		filters={
			"reference_doctype": "Sales Order",
			"reference_name": sales_order,
			"comment_type": "Info",
			"subject": FULFILMENT_LOG_SUBJECT,
		},
		fields=["name", "content", "creation"],
		order_by="creation desc",
	)
	has_package_logs = False
	has_payment_logs = set()
	for row in logged_rows:
		try:
			data = json.loads(row.content or "{}")
		except (TypeError, ValueError):
			continue
		if not data.get("text"):
			continue
		if data.get("tone") == "green":
			has_payment_logs.add(cstr(row.creation)[:16])
		if "Package " in data["text"] or "Fulfillment of Package" in data["text"]:
			has_package_logs = True
		events.append(
			{
				"id": f"log:{row.name}",
				"at": cstr(row.creation),
				"text": data["text"],
				"detail": data.get("detail") or None,
				"icon": data.get("icon") or "lucide-circle-dot",
				"tone": data.get("tone") or None,
			}
		)

	# Derive package events for orders shipped before structured logs existed.
	if packages and not has_package_logs:
		for pkg in packages:
			pkg_units = sum(flt(line["qty"]) for line in pkg["lines"])
			if pkg["status"] == "in_progress":
				events.append(
					{
						"id": f"pkg-proc:{pkg['id']}",
						"at": pkg["created_at"],
						"text": _("Started packing Package {0} · {1}").format(
							pkg["no"], units_text(pkg_units)
						),
						"icon": "lucide-package-open",
					}
				)
			if pkg["fulfilled_at"]:
				events.append(
					{
						"id": f"pkg-fulf:{pkg['id']}",
						"at": pkg["fulfilled_at"],
						"text": _("Package {0} marked as shipped · {1}").format(
							pkg["no"], units_text(pkg_units)
						),
						"icon": "lucide-truck",
					}
				)
			if pkg["tracking"]:
				events.append(
					{
						"id": f"pkg-trk:{pkg['id']}",
						"at": pkg["fulfilled_at"] or pkg["created_at"],
						"text": _("Package {0} tracking added").format(pkg["no"]),
						"detail": f"{pkg['tracking']['courier']} {pkg['tracking']['number']}",
						"icon": "lucide-map-pin",
					}
				)
			if pkg["delivered_at"]:
				events.append(
					{
						"id": f"pkg-deliv:{pkg['id']}",
						"at": pkg["delivered_at"],
						"text": _("Package {0} marked as delivered").format(pkg["no"]),
						"icon": "lucide-circle-check",
					}
				)

	for payment in payments:
		if cstr(payment["at"])[:16] in has_payment_logs:
			continue
		is_online = order.custom_ecommerce_payment_mode != COD_PAYMENT_MODE
		label = (
			_("{0} paid online · {1}").format(
				format_amount(payment["amount"], order.currency), payment["method"]
			)
			if is_online
			else _("{0} received · {1}").format(
				format_amount(payment["amount"], order.currency), payment["method"]
			)
		)
		events.append(
			{
				"id": f"pay:{payment['id']}",
				"at": payment["at"],
				"text": label,
				"icon": "lucide-banknote",
				"tone": "green",
			}
		)

	is_cod = order.custom_ecommerce_payment_mode == COD_PAYMENT_MODE
	placed_text = _("{0} · {1}").format(_("Order placed"), format_amount(order.grand_total, order.currency))
	if is_cod:
		placed_text = f"{placed_text} · {_('Cash on delivery')}"
	events.append(
		{
			"id": f"placed:{order.name}",
			"at": cstr(order.creation or order.transaction_date),
			"text": placed_text,
			"icon": "lucide-shopping-bag",
		}
	)
	return events


def get_package_number(sales_order: str, delivery_note: str, *, for_update: bool = True) -> int:
	"""Return 1-based package number matching creation order of active non-return Delivery Notes."""
	_, notes = read_active_order_dn_rows(sales_order, for_update=for_update)
	note_names = [cstr(note.name) for note in notes]
	try:
		return note_names.index(delivery_note) + 1
	except ValueError:
		return len(note_names) + 1


def next_package_number(sales_order: str, *, for_update: bool = True) -> int:
	_, notes = read_active_order_dn_rows(sales_order, for_update=for_update)
	return len(notes) + 1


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


def get_remaining_unfulfilled(order, *, for_update: bool = True) -> dict[str, float]:
	"""Remaining qty per `Sales Order Item.name`, excluding Draft and Submitted non-return Delivery Notes."""
	_, unfulfilled = read_order_packages(order.name, order.items, for_update=for_update)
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


class PackingSlipDeliveryNoteLockMixin:
	def check_if_latest(self):
		# Acquire Sales Order -> Delivery Note before Frappe locks Packing Slip to prevent AB-BA deadlocks.
		lock_packing_slip_delivery_notes(self)
		with latest_committed_reads():
			super().check_if_latest()


def lock_packing_slip_delivery_notes(doc) -> None:
	"""Lock linked Sales Order(s) and Delivery Note(s) before locking or deleting a Packing Slip."""
	dn_names: set[str] = set()
	if doc.get("delivery_note"):
		dn_names.add(cstr(doc.delivery_note))
	if not doc.is_new() and doc.get("name"):
		stored_dn = frappe.db.get_value("Packing Slip", doc.name, "delivery_note")
		if stored_dn:
			dn_names.add(cstr(stored_dn))
	if not dn_names:
		return
	sorted_dns = sorted(dn_names)
	so_names = sorted(
		{
			cstr(name)
			for name in frappe.get_all(
				"Delivery Note Item",
				filters={"parent": ["in", sorted_dns], "against_sales_order": ["is", "set"]},
				pluck="against_sales_order",
			)
			if name
		}
	)
	with latest_committed_reads():
		if so_names:
			so_tbl = frappe.qb.DocType("Sales Order")
			(
				frappe.qb.from_(so_tbl)
				.select(so_tbl.name)
				.where(so_tbl.name.isin(so_names))
				.orderby(so_tbl.name)
				.for_update()
				.run(pluck=True)
			)
		dn_tbl = frappe.qb.DocType("Delivery Note")
		locked_dns = (
			frappe.qb.from_(dn_tbl)
			.select(dn_tbl.name)
			.where(dn_tbl.name.isin(sorted_dns))
			.orderby(dn_tbl.name)
			.for_update()
			.run(pluck=True)
		)
		if locked_dns:
			dni_tbl = frappe.qb.DocType("Delivery Note Item")
			(
				frappe.qb.from_(dni_tbl)
				.select(dni_tbl.name)
				.where(dni_tbl.parent.isin(locked_dns))
				.orderby(dni_tbl.parent)
				.orderby(dni_tbl.idx)
				.for_update()
				.run(pluck=True)
			)
			pi_tbl = frappe.qb.DocType("Packed Item")
			(
				frappe.qb.from_(pi_tbl)
				.select(pi_tbl.name)
				.where(pi_tbl.parent.isin(locked_dns))
				.orderby(pi_tbl.parent)
				.orderby(pi_tbl.idx)
				.for_update()
				.run(pluck=True)
			)


def lock_packing_slip_on_trash(doc, method=None) -> None:
	lock_packing_slip_delivery_notes(doc)


def lock_packing_slip_delivery_note(doc, method=None) -> None:
	"""Serialize ERPNext Packing Slip saves with package edits on the same Delivery Note."""
	if not doc.get("delivery_note"):
		return
	lock_packing_slip_delivery_notes(doc)
	with latest_committed_reads():
		exists = frappe.db.get_value("Delivery Note", doc.delivery_note, "name", for_update=True)
		if not exists:
			frappe.throw(_("Delivery Note {0} no longer exists.").format(doc.delivery_note))
		dn = frappe.get_doc("Delivery Note", doc.delivery_note, for_update=True)
	if cint(dn.docstatus) != 0:
		frappe.throw(_("A Packing Slip can only be created for a Draft Delivery Note."))

	dn_rows = {cstr(row.name): row for row in dn.items}
	pi_rows = {cstr(row.name): row for row in dn.get("packed_items") or []}
	qty_by_ref: dict[tuple[str, str], float] = {}
	for item in doc.get("items") or []:
		if item.get("dn_detail"):
			ref_key = ("dn", cstr(item.dn_detail))
			ref = dn_rows.get(cstr(item.dn_detail))
		elif item.get("pi_detail"):
			ref_key = ("pi", cstr(item.pi_detail))
			ref = pi_rows.get(cstr(item.pi_detail))
		else:
			continue
		if not ref or cstr(ref.item_code) != cstr(item.item_code):
			frappe.throw(
				_("Row {0}: Please provide a valid Delivery Note Item or Packed Item reference.").format(
					item.idx
				)
			)
		qty_by_ref[ref_key] = qty_by_ref.get(ref_key, 0.0) + flt(item.qty)
		remaining_qty = flt(ref.qty) - flt(ref.packed_qty)
		if qty_by_ref[ref_key] > remaining_qty + 1e-9:
			frappe.throw(
				_("Row {0}: Total packed qty cannot be greater than {1} for the Item {2}.").format(
					item.idx, frappe.bold(remaining_qty), frappe.bold(item.item_code)
				)
			)


def validate_packing_slip_edits(
	dn, selected_by_dn_detail: dict[str, float] | None = None, *, unpacking: bool = False
) -> None:
	"""Block edits that would drop or under-allocate rows linked to ERPNext Packing Slips."""
	with latest_committed_reads():
		ps_tbl = frappe.qb.DocType("Packing Slip")
		slips = (
			frappe.qb.from_(ps_tbl)
			.select(ps_tbl.name, ps_tbl.docstatus)
			.where(ps_tbl.delivery_note == dn.name)
			.where(ps_tbl.docstatus < 2)
			.for_update()
			.run(as_dict=True)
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
		with latest_committed_reads():
			psi_tbl = frappe.qb.DocType("Packing Slip Item")
			ps_items = (
				frappe.qb.from_(psi_tbl)
				.select(psi_tbl.parent, psi_tbl.dn_detail, psi_tbl.pi_detail, psi_tbl.qty)
				.where(psi_tbl.parent.isin(list(slip_status)))
				.for_update()
				.run(as_dict=True)
			)
		for ps_item in ps_items:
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


def sync_pick_list_reference(dn) -> None:
	if not dn.meta.has_field("pick_list"):
		return
	pick_lists = {cstr(row.against_pick_list) for row in dn.items if row.get("against_pick_list")}
	dn.pick_list = next(iter(pick_lists)) if len(pick_lists) == 1 else None


def validate_bundle_row_for_edit(order, dn, row, *, dropping: bool, moving: bool) -> None:
	"""Refuse splitting/editing a Product Bundle row whose draft components carry custom stock assignments."""
	packed_rows = [
		pi for pi in dn.get("packed_items") or [] if cstr(pi.parent_detail_docname) == cstr(row.name)
	]
	if not packed_rows:
		return
	if any(pi.get("serial_and_batch_bundle") for pi in packed_rows):
		frappe.throw(
			_("Remove the Serial and Batch Bundle on {0} in ERPNext before changing this package.").format(
				row.item_code
			)
		)
	if not moving:
		if not dropping and any(pi.get("serial_no") for pi in packed_rows):
			frappe.throw(
				_("Update serial numbers on {0} in ERPNext before splitting this row.").format(row.item_code)
			)
		return

	so_packed_by_item: dict[str, list] = {}
	for pi in order.get("packed_items") or []:
		if cstr(pi.parent_detail_docname) == cstr(row.so_detail):
			so_packed_by_item.setdefault(cstr(pi.item_code), []).append(pi)

	dn_packed_by_item: dict[str, list] = {}
	for pi in packed_rows:
		if (
			pi.get("batch_no")
			or pi.get("serial_no")
			or pi.get("pick_list_item")
			or pi.get("against_pick_list")
		):
			frappe.throw(
				_(
					"Product bundle {0} has component stock assignments. Split this package in ERPNext instead."
				).format(row.item_code)
			)
		dn_packed_by_item.setdefault(cstr(pi.item_code), []).append(pi)

	if set(dn_packed_by_item) != set(so_packed_by_item):
		frappe.throw(
			_(
				"Product bundle {0} has component stock assignments. Split this package in ERPNext instead."
			).format(row.item_code)
		)
	for item_code, dn_components in dn_packed_by_item.items():
		so_components = so_packed_by_item.get(item_code, [])
		if len(dn_components) != len(so_components):
			frappe.throw(
				_(
					"Product bundle {0} has component stock assignments. Split this package in ERPNext instead."
				).format(row.item_code)
			)
		for dn_pi, so_pi in zip(dn_components, so_components, strict=True):
			expected_wh = cstr(so_pi.get("warehouse") or row.get("warehouse"))
			expected_target_wh = cstr(so_pi.get("target_warehouse") or row.get("target_warehouse"))
			if (
				cstr(dn_pi.get("warehouse")) != expected_wh
				or cstr(dn_pi.get("target_warehouse")) != expected_target_wh
				or flt(dn_pi.get("rate")) != flt(so_pi.get("rate"))
			):
				frappe.throw(
					_(
						"Product bundle {0} has component stock assignments. Split this package in ERPNext instead."
					).format(row.item_code)
				)


def deduct_picks_from_dn(order, dn, selected: dict[str, float], *, moving: bool = False) -> list[dict]:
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
		validate_bundle_row_for_edit(order, dn, row, dropping=dropping, moving=moving)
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
	sync_pick_list_reference(dn)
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


def read_allocated_order_fixed_charges(
	sales_order: str, *, for_update: bool = True
) -> tuple[dict[tuple[str, str, int], float], float]:
	"""Sum `Actual` tax amounts and non-code manual order discounts across active non-return Delivery Notes."""
	_, active_dns = read_active_order_dn_rows(sales_order, for_update=for_update)
	if not active_dns:
		return {}, 0.0
	active_names = [cstr(row.name) for row in active_dns]
	if for_update:
		with latest_committed_reads():
			stc = frappe.qb.DocType("Sales Taxes and Charges")
			tax_rows = (
				frappe.qb.from_(stc)
				.select(stc.parent, stc.account_head, stc.description, stc.tax_amount)
				.where(stc.parenttype == "Delivery Note")
				.where(stc.parent.isin(active_names))
				.where(stc.charge_type == "Actual")
				.orderby(stc.parent)
				.orderby(stc.idx)
				.for_update()
				.run(as_dict=True)
			)
	else:
		tax_rows = frappe.get_all(
			"Sales Taxes and Charges",
			filters={"parenttype": "Delivery Note", "parent": ["in", active_names], "charge_type": "Actual"},
			fields=["parent", "account_head", "description", "tax_amount"],
			order_by="parent asc, idx asc",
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
	with latest_committed_reads():
		ps_tbl = frappe.qb.DocType("Packing Slip")
		removable_slips = (
			frappe.qb.from_(ps_tbl)
			.select(ps_tbl.name, ps_tbl.modified)
			.where(ps_tbl.delivery_note == dn.name)
			.where(ps_tbl.docstatus.isin([0, 2]))
			.for_update()
			.run(as_dict=True)
		)
		for slip in removable_slips:
			# Touch the locked row so delete_doc's plain SELECT sees its latest committed docstatus.
			stamp = now_datetime()
			if cstr(stamp) == cstr(slip.modified):
				stamp = stamp.replace(microsecond=(stamp.microsecond + 1) % 1000000)
			frappe.db.set_value("Packing Slip", slip.name, "modified", stamp, update_modified=False)
			frappe.delete_doc("Packing Slip", slip.name)
		dn_stamp = now_datetime()
		if cstr(dn_stamp) == cstr(dn.modified):
			dn_stamp = dn_stamp.replace(microsecond=(dn_stamp.microsecond + 1) % 1000000)
		frappe.db.set_value("Delivery Note", dn.name, "modified", dn_stamp, update_modified=False)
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
	sync_pick_list_reference(new_dn)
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


def can_record_payment(sales_order: str) -> bool:
	return bool(
		frappe.has_permission("Sales Order", doc=sales_order, ptype="write")
		and (frappe.has_permission("Payment Entry", ptype="create") or is_commera_admin())
	)


def require_payment_permission(sales_order: str):
	if not can_record_payment(sales_order):
		frappe.throw(
			_("You do not have permission to record payments for this order."), frappe.PermissionError
		)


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
	update_sales_order_ecommerce_status(order.name, current_reads=True)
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
	dn.custom_fulfilment_status = "Fulfilled"
	dn.custom_fulfilled_at = now_datetime()
	dn.insert()
	dn.submit()

	total_units = sum(selected.values())
	log_fulfilment_event(
		order.name,
		_("Package {0} marked as shipped · {1}").format(pkg_no, units_text(total_units)),
		"lucide-truck",
	)
	update_sales_order_ecommerce_status(order.name, current_reads=True)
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
	moved_items = deduct_picks_from_dn(order, dn, selected, moving=True)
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
	update_sales_order_ecommerce_status(order.name, current_reads=True)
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
		update_sales_order_ecommerce_status(order.name, current_reads=True)
		return {"unpacked": True, "package_no": pkg_no, "label_invalidated": label_invalidated}

	kept_ratio = 1.0 - compute_dn_moved_ratio(dn, selected)
	deduct_picks_from_dn(order, dn, selected, moving=False)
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
	update_sales_order_ecommerce_status(order.name, current_reads=True)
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
	update_sales_order_ecommerce_status(order.name, current_reads=True)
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
	update_sales_order_ecommerce_status(order.name, current_reads=True)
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
	update_sales_order_ecommerce_status(order.name, current_reads=True)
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
	sales_order: str, delivery_note: str, collected: str | None = None, amount: float | None = None
):
	"""Mark a fulfilled package delivered, optionally recording COD collection."""
	if collected not in (None, "", "cash", "upi", "no"):
		frappe.throw(_("Choose cash, UPI, or not collected."))
	collected = collected or "no"
	if collected in ("cash", "upi"):
		require_payment_permission(sales_order)
	frappe.has_permission("Delivery Note", doc=delivery_note, ptype="write", throw=True)

	order = lock_sales_order(sales_order)
	dn = validate_package_dn(order.name, delivery_note)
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

	update_sales_order_ecommerce_status(order.name, current_reads=True)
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
	update_sales_order_ecommerce_status(order.name, current_reads=True)
	return {"delivered": False}


@frappe.whitelist(methods=["POST"])
def record_payment(sales_order: str, amount: float, method: str = "Cash"):
	"""Record money received outside checkout (COD, UPI, bank transfer, courier remittance)."""
	require_payment_permission(sales_order)

	order = lock_sales_order(sales_order)
	if order.docstatus == 2:
		frappe.throw(_("Cannot record a payment on a cancelled order."))

	precision = frappe.get_precision("Payment Entry", "paid_amount")
	paid_amount = flt(amount, precision)
	if paid_amount <= 0:
		frappe.throw(_("Payment amount must be greater than zero."))

	due = flt(get_order_due(order), precision)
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
	pkg_no = pkg["no"] if pkg else get_package_number(order.name, dn.name, for_update=True)
	from commera.api.admin.orders import (
		get_company_ship_from_address,
		get_order_phone,
		get_shipping_address,
	)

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
	payments = read_order_payments_detail(order.name, for_update=True)
	paid = sum(flt(row["amount"]) for row in payments)
	total = flt(order.rounded_total or order.grand_total)
	return max(flt(total - paid), 0.0)


def order_outstanding_invoices(order):
	names = frappe.get_all(
		"Sales Invoice Item", filters={"sales_order": order.name, "docstatus": 1}, pluck="parent"
	)
	if not names:
		return []
	return [
		frappe.get_doc("Sales Invoice", row.name)
		for row in frappe.get_all(
			"Sales Invoice",
			filters={"name": ["in", names], "docstatus": 1, "is_return": 0, "outstanding_amount": [">", 0]},
			fields=["name"],
			order_by="posting_date asc, creation asc",
		)
	]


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
