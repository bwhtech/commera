# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import json

import frappe
from erpnext.accounts.doctype.journal_entry.journal_entry import get_default_bank_cash_account
from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry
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


def read_order_packages(sales_order: str, order_lines: list) -> tuple[list[dict], list[dict]]:
	"""Return `(packages, unfulfilled_lines)` from non-cancelled, non-return Delivery Notes."""
	dn_items = frappe.get_all(
		"Delivery Note Item",
		filters={"against_sales_order": sales_order, "docstatus": ["<", 2]},
		fields=["name", "parent", "idx", "so_detail", "item_code", "qty", "rate", "amount"],
		order_by="idx asc",
	)
	dn_names = list(dict.fromkeys(cstr(row.parent) for row in dn_items))
	if not dn_names:
		return [], build_unfulfilled_lines(order_lines, {})

	dn_fields = [
		"name",
		"docstatus",
		"is_return",
		"creation",
		"posting_date",
		"posting_time",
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
	if not notes:
		return [], build_unfulfilled_lines(order_lines, {})

	note_names = [cstr(note.name) for note in notes]
	shipments_by_dn = read_package_shipments(note_names)

	items_by_dn: dict[str, list] = {}
	allocated_by_detail: dict[str, float] = {}
	for row in dn_items:
		parent = cstr(row.parent)
		if parent not in set(note_names):
			continue
		items_by_dn.setdefault(parent, []).append(
			{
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

	packages = []
	for index, note in enumerate(notes, start=1):
		dn_name = cstr(note.name)
		shipment = shipments_by_dn.get(dn_name)
		status = resolve_package_status(
			note, shipment, frappe.db.get_value("Sales Order", sales_order, "custom_ecommerce_status")
		)
		held = resolve_package_hold(note, shipment)
		tracking = resolve_package_tracking(note, shipment)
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
				"lines": items_by_dn.get(dn_name, []),
				"created_at": cstr(note.creation),
				"fulfilled_at": cstr(fulfilled_at) if fulfilled_at else None,
				"delivered_at": cstr(delivered_at) if delivered_at else None,
				"label_printed_at": cstr(note.custom_label_printed_at)
				if note.custom_label_printed_at
				else None,
				"tracking": tracking,
				"shipment": cstr(shipment.name) if shipment else None,
				"label_url": shipment.custom_label_url if shipment else None,
			}
		)

	return packages, build_unfulfilled_lines(order_lines, allocated_by_detail)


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


def read_package_shipments(dn_names: list[str]) -> dict[str, frappe._dict]:
	if not dn_names:
		return {}
	links = frappe.get_all(
		"Shipment Delivery Note",
		filters={"delivery_note": ["in", dn_names], "docstatus": ["<", 2]},
		fields=["parent", "delivery_note"],
	)
	if not links:
		return {}
	shipment_names = list({cstr(row.parent) for row in links})
	shipments = {
		cstr(row.name): row
		for row in frappe.get_all(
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
				"custom_order_ref",
				"creation",
				"modified",
			],
			order_by="creation desc",
		)
	}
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
	order_names: list[str], orders: dict | list | None = None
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
	refs = (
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
	).run(as_dict=True)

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


def read_order_payments_detail(sales_order: str, fallback_method: str | None = None) -> list[dict]:
	"""Read only allocated receipts attributable to this order, in its currency."""
	batch = read_orders_payments_batch([sales_order]).get(cstr(sales_order))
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


def get_package_number(sales_order: str, delivery_note: str) -> int:
	"""Return 1-based package number matching creation order of active non-return Delivery Notes."""
	dn_names = frappe.get_all(
		"Delivery Note Item",
		filters={"against_sales_order": sales_order, "docstatus": ["<", 2]},
		pluck="parent",
		distinct=True,
	)
	if not dn_names:
		return 1
	notes = frappe.get_all(
		"Delivery Note",
		filters={"name": ["in", dn_names], "docstatus": ["<", 2], "is_return": 0},
		pluck="name",
		order_by="creation asc, name asc",
	)
	try:
		return notes.index(delivery_note) + 1
	except ValueError:
		return len(notes) + 1


def next_package_number(sales_order: str) -> int:
	dn_names = frappe.get_all(
		"Delivery Note Item",
		filters={"against_sales_order": sales_order, "docstatus": ["<", 2]},
		pluck="parent",
		distinct=True,
	)
	if not dn_names:
		return 1
	return (
		frappe.db.count(
			"Delivery Note",
			{"name": ["in", dn_names], "docstatus": ["<", 2], "is_return": 0},
		)
		+ 1
	)


def parse_item_picks(items) -> list[dict] | None:
	if items is None or items == "":
		return None
	parsed = frappe.parse_json(items) if isinstance(items, str) else items
	if not parsed:
		return None
	if not isinstance(parsed, list):
		frappe.throw(_("Items must be a list of lines and quantities."))
	picks = []
	for row in parsed:
		if not isinstance(row, dict) or not row.get("so_detail"):
			frappe.throw(_("Each item selection must name an order line."))
		qty = flt(row.get("qty"))
		if qty <= 0:
			frappe.throw(_("Selected quantity must be greater than zero."))
		picks.append({"so_detail": cstr(row["so_detail"]), "qty": qty})
	return picks


def lock_sales_order(sales_order: str):
	frappe.has_permission("Sales Order", doc=sales_order, ptype="read", throw=True)
	with latest_committed_reads():
		return frappe.get_doc("Sales Order", sales_order, for_update=True)


def get_remaining_unfulfilled(order) -> dict[str, float]:
	"""Remaining qty per `Sales Order Item.name`, excluding Draft and Submitted non-return Delivery Notes."""
	_, unfulfilled = read_order_packages(order.name, order.items)
	return {row["so_detail"]: flt(row["qty"]) for row in unfulfilled}


def resolve_picks_against_order(order, items) -> dict[str, float]:
	if order.docstatus != 1:
		frappe.throw(_("Confirm this order before packing or shipping its items."))
	if not get_lines_the_store_ships(order.items):
		frappe.throw(_("There are no store-shipped items left to ship on this order."))

	remaining = get_remaining_unfulfilled(order)
	if not remaining:
		frappe.throw(_("All items on this order are already in packages."))

	picks = parse_item_picks(items)
	if picks is None:
		return remaining

	selected: dict[str, float] = {}
	for pick in picks:
		detail = pick["so_detail"]
		if detail not in remaining:
			frappe.throw(_("Selected item is no longer available to pack."))
		selected[detail] = selected.get(detail, 0.0) + pick["qty"]
	for detail, qty in selected.items():
		if qty > remaining[detail]:
			frappe.throw(_("Cannot select more units than remain to ship."))
	return selected


def resolve_picks_against_package(dn, items) -> tuple[dict[str, float], bool]:
	"""Validate picks against a Draft package's lines; return `(selected, selects_all)`."""
	picks = parse_item_picks(items)
	if not picks:
		frappe.throw(_("Select at least one item."))

	available: dict[str, float] = {}
	for row in dn.items:
		detail = cstr(row.so_detail)
		if detail:
			available[detail] = available.get(detail, 0.0) + flt(row.qty)

	selected: dict[str, float] = {}
	for pick in picks:
		detail = pick["so_detail"]
		if detail not in available:
			frappe.throw(_("Selected item is not in this package."))
		selected[detail] = selected.get(detail, 0.0) + pick["qty"]

	for detail, qty in selected.items():
		if qty > available[detail]:
			frappe.throw(_("Cannot select more units than are in this package."))

	total_in_pkg = sum(flt(row.qty) for row in dn.items)
	return selected, sum(selected.values()) >= total_in_pkg - 1e-9


def deduct_picks_from_dn(dn, selected: dict[str, float]) -> None:
	"""Reduce or drop matching Delivery Note Item rows by the picked quantities."""
	remaining_to_remove = dict(selected)
	kept = []
	for row in dn.items:
		detail = cstr(row.so_detail)
		to_remove = remaining_to_remove.get(detail, 0.0)
		if to_remove <= 0:
			kept.append(row)
			continue
		row_qty = flt(row.qty)
		if to_remove >= row_qty - 1e-9:
			remaining_to_remove[detail] = max(to_remove - row_qty, 0.0)
		else:
			row.qty = flt(row_qty - to_remove)
			remaining_to_remove[detail] = 0.0
			kept.append(row)
	dn.items = kept
	for index, row in enumerate(dn.items, start=1):
		row.idx = index


def delete_draft_package_dn(dn) -> None:
	"""Delete a Draft Delivery Note and any linked draft Packing Slips."""
	for slip_name in frappe.get_all(
		"Packing Slip", filters={"delivery_note": dn.name, "docstatus": 0}, pluck="name"
	):
		frappe.delete_doc("Packing Slip", slip_name)
	frappe.delete_doc("Delivery Note", dn.name)


def build_delivery_note_for_picks(sales_order: str, selected: dict[str, float]):
	dn = make_delivery_note(sales_order)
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
	dn.calculate_taxes_and_totals()
	return dn


def validate_package_dn(sales_order: str, delivery_note: str):
	dn = frappe.get_doc("Delivery Note", delivery_note)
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


@frappe.whitelist(methods=["POST"])
def mark_processing(sales_order: str, items: str | list | None = None):
	"""Move selected (or all) unshipped items into a new Packing package (Draft Delivery Note)."""
	frappe.has_permission("Sales Order", doc=sales_order, ptype="read", throw=True)
	frappe.has_permission("Delivery Note", ptype="create", throw=True)

	order = lock_sales_order(sales_order)
	selected = resolve_picks_against_order(order, items)
	pkg_no = next_package_number(order.name)

	dn = build_delivery_note_for_picks(order.name, selected)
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
	selected = resolve_picks_against_order(order, items)
	pkg_no = next_package_number(order.name)

	dn = build_delivery_note_for_picks(order.name, selected)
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
	update_sales_order_ecommerce_status(order.name)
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

	selected = resolve_picks_against_order(order, items)
	existing_by_detail = {cstr(row.so_detail): row for row in dn.items if row.so_detail}
	new_details = {detail: qty for detail, qty in selected.items() if detail not in existing_by_detail}

	for detail, qty in selected.items():
		if detail in existing_by_detail:
			existing_by_detail[detail].qty = flt(existing_by_detail[detail].qty) + qty

	if new_details:
		template_dn = build_delivery_note_for_picks(order.name, new_details)
		for row in template_dn.items:
			row_dict = row.as_dict()
			for meta_key in ("name", "parent", "parentfield", "parenttype", "idx"):
				row_dict.pop(meta_key, None)
			dn.append("items", row_dict)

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
	dn = validate_package_dn(order.name, delivery_note)
	if dn.docstatus != 0:
		frappe.throw(_("Only a package being packed can be split."))
	if cint(dn.custom_fulfilment_on_hold):
		frappe.throw(_("Release the hold on this package before splitting it."))

	shipment = get_linked_shipment_doc(dn.name)
	if shipment and shipment.custom_order_ref and shipment.custom_shipment_status in CANCELLABLE_STATUSES:
		frappe.throw(
			_("Cancel shipment {0} with the carrier before splitting this package.").format(shipment.name)
		)

	selected, selects_all = resolve_picks_against_package(dn, items)
	if selects_all:
		frappe.throw(_("Leave at least one unit in this package when splitting."))

	source_no = get_package_number(order.name, dn.name)
	label_invalidated = bool(dn.custom_label_printed_at)
	deduct_picks_from_dn(dn, selected)
	if label_invalidated:
		dn.custom_label_printed_at = None
	dn.calculate_taxes_and_totals()
	dn.save()

	new_no = next_package_number(order.name)
	new_dn = build_delivery_note_for_picks(order.name, selected)
	new_dn.custom_fulfilment_status = "Processing"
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
	dn = validate_package_dn(order.name, delivery_note)
	if dn.docstatus != 0:
		frappe.throw(_("Only a package being packed can have items removed."))
	if cint(dn.custom_fulfilment_on_hold):
		frappe.throw(_("Release the hold on this package before removing items."))

	shipment = get_linked_shipment_doc(dn.name)
	if shipment and shipment.custom_order_ref and shipment.custom_shipment_status in CANCELLABLE_STATUSES:
		frappe.throw(
			_("Cancel shipment {0} with the carrier before changing this package.").format(shipment.name)
		)

	selected, selects_all = resolve_picks_against_package(dn, items)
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

	deduct_picks_from_dn(dn, selected)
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
def record_label_printed(sales_order: str, delivery_note: str, paper_size: str | None = None):
	"""Record that a shipping label was printed for a package."""
	frappe.has_permission("Delivery Note", doc=delivery_note, ptype="write", throw=True)

	order = lock_sales_order(sales_order)
	dn = validate_package_dn(order.name, delivery_note)
	printed_at = now_datetime()
	dn.db_set("custom_label_printed_at", printed_at)

	pkg_no = get_package_number(order.name, dn.name)
	size_suffix = f" · {cstr(paper_size).strip()}" if paper_size else ""
	log_fulfilment_event(
		order.name,
		_("Shipping label printed for Package {0}{1}").format(pkg_no, size_suffix),
		"lucide-printer",
	)
	return {"printed_at": cstr(printed_at)}


def get_order_due(order) -> float:
	payments = read_order_payments_detail(order.name)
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
