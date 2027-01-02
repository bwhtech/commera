# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import hashlib
import json
from contextlib import nullcontext
from datetime import datetime

import frappe
from frappe import _
from frappe.contacts.doctype.address.address import get_company_address
from frappe.utils.data import cint, cstr, flt, get_time, getdate, now_datetime

from commera.catalog.stock import lock_delivery_shortfalls
from commera.checkout.cod import COD_PAYMENT_MODE
from commera.customers.addresses import get_address_lines
from commera.localization.formatter import Formatter
from commera.orders.pickup import is_store_pickup
from commera.orders.status import update_sales_order_ecommerce_status
from commera.platform.db import latest_committed_reads
from commera.shipping.links import get_web_url
from commera.shipping.tracking import read_delivered_scans

FULFILMENT_LOG_SUBJECT = "commera_fulfilment"

ADDRESS_LINE_FIELDS = (
	"address_line1",
	"address_line2",
	"city",
	"state",
	"pincode",
	"country",
)


def locking_reads(for_update: bool):
	return latest_committed_reads() if for_update else nullcontext()


def payable_total(order) -> float:
	"""Match checkout for both projected rows and Sales Order documents."""
	if order.get("disable_rounded_total") or not (
		order.get("rounded_total") or order.get("rounding_adjustment")
	):
		return flt(order.grand_total)
	return flt(order.rounded_total)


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
	"""Read active non-return Delivery Notes and their items. `for_update` under the order lock reads what
	was committed while this request waited, not its older snapshot."""
	with locking_reads(for_update):
		dn_items = frappe.db.get_values(
			"Delivery Note Item",
			{"against_sales_order": sales_order, "docstatus": ["<", 2]},
			["name", "parent", "idx", "so_detail", "item_code", "qty", "rate", "amount"],
			as_dict=True,
			order_by="idx asc",
			for_update=for_update,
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
		notes = frappe.db.get_values(
			"Delivery Note",
			{"name": ["in", dn_names], "docstatus": ["<", 2], "is_return": 0},
			dn_fields,
			as_dict=True,
			order_by="creation asc, name asc",
			for_update=for_update,
		)
		return dn_items, notes


def next_package_number(sales_order: str) -> int:
	_, notes = read_active_order_dn_rows(sales_order, for_update=True)
	return len(notes) + 1


def format_shortfalls(shortfalls: list[dict]) -> str:
	return "; ".join(
		_("{0}: {1} needed, {2} available").format(
			row["item_name"], f"{row['needed']:g}", f"{row['available']:g}"
		)
		for row in shortfalls
	)


def validate_delivery_stock(delivery_note):
	if shortfalls := lock_delivery_shortfalls(delivery_note):
		frappe.throw(
			_(
				"Not enough stock for these items. {0}. Add stock, or split the order and ship what you have."
			).format(format_shortfalls(shortfalls))
		)


def submit_fulfilled_delivery_note(order, delivery_note, pkg_no: int | None = None) -> int:
	"""Stamp fulfilment fields, insert and submit the Delivery Note, and log the shipment milestone."""
	pkg_no = pkg_no or next_package_number(order.name)
	delivery_note.custom_fulfilment_status = "Fulfilled"
	delivery_note.custom_fulfilled_at = now_datetime()
	delivery_note.insert()
	validate_delivery_stock(delivery_note)
	delivery_note.submit()
	total_units = sum(flt(row.qty) for row in delivery_note.items)
	log_fulfilment_event(
		order.name,
		(
			_("Package {0} is ready for pickup · {1}")
			if is_store_pickup(order)
			else _("Package {0} marked as shipped · {1}")
		).format(pkg_no, units_text(total_units)),
		"lucide-package-check" if is_store_pickup(order) else "lucide-truck",
	)
	update_sales_order_ecommerce_status(order.name)
	return pkg_no


def read_order_packages(
	sales_order: str,
	order_lines: list,
	*,
	for_update: bool = False,
	order_status: str | None = None,
	has_delivery_notes: bool | None = None,
) -> tuple[list[dict], list[dict]]:
	"""Return `(packages, unfulfilled_lines)` from non-cancelled, non-return Delivery Notes.
	`for_update` reads the Delivery Notes as committed; see read_active_order_dn_rows."""
	if has_delivery_notes is False and not for_update:
		return [], build_unfulfilled_lines(order_lines, {})
	dn_items, notes = read_active_order_dn_rows(sales_order, for_update=for_update)
	if not notes:
		return [], build_unfulfilled_lines(order_lines, {})

	note_names = [cstr(note.name) for note in notes]
	shipments_by_dn = read_package_shipments(note_names, for_update=for_update)
	scans = read_delivered_scans(get_undated_shipments(notes, shipments_by_dn))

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

	if order_status is None:
		order_status = frappe.db.get_value("Sales Order", sales_order, "custom_ecommerce_status")
	packages = []
	for index, note in enumerate(notes, start=1):
		dn_name = cstr(note.name)
		shipment = shipments_by_dn.get(dn_name)
		status = resolve_package_status(note, shipment, order_status)
		held = resolve_package_hold(note, shipment)
		tracking = resolve_package_tracking(note, shipment)
		lines = items_by_dn.get(dn_name, [])
		label_url = get_web_url(shipment.custom_label_url) if shipment else None
		booked_cod_amount = (
			(flt(shipment.custom_cod_amount, 2) if cint(shipment.custom_cod) else 0.0)
			if shipment and label_url
			else None
		)
		# A real datetime: str() of the timedelta posting_time is "9:05:00", which sorts after "10:00:00".
		posted_at = datetime.combine(getdate(note.posting_date), get_time(note.posting_time or "00:00:00"))
		fulfilled_at = note.custom_fulfilled_at or (posted_at if cint(note.docstatus) == 1 else None)
		delivered_at = get_delivered_at(note, shipment, scans)
		if status == "delivered" and not delivered_at and not shipment:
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


def build_unfulfilled_lines(order_lines: list, allocated_by_detail: dict[str, float]) -> list[dict]:
	unfulfilled = []
	for row in order_lines:
		if cint(row.delivered_by_supplier) or cint(row.get("commera_is_gift_card")):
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
	with locking_reads(for_update):
		links = frappe.db.get_values(
			"Shipment Delivery Note",
			filters={"delivery_note": ["in", dn_names], "docstatus": ["<", 2]},
			fieldname=["parent", "delivery_note"],
			for_update=for_update,
			as_dict=True,
		)
		if not links:
			return {}
		shipment_names = list({cstr(row.parent) for row in links})
		shipment_rows = frappe.db.get_values(
			"Shipment",
			filters={"name": ["in", shipment_names], "docstatus": ["<", 2]},
			fieldname=[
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
			for_update=for_update,
			as_dict=True,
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


def get_undated_shipments(notes: list, shipments_by_dn: dict) -> list[str]:
	"""Delivered Shipments whose Delivery Note holds no delivery time."""
	return [
		shipments_by_dn[cstr(note.name)].name
		for note in notes
		if not note.custom_delivered_at
		and cstr(note.name) in shipments_by_dn
		and cstr(shipments_by_dn[cstr(note.name)].custom_shipment_status) == "Delivered"
	]


def get_delivered_at(note, shipment, scans: dict):
	"""Use a recorded delivery or the first carrier scan. Shipment edits do not date a delivery."""
	if note.custom_delivered_at:
		return note.custom_delivered_at
	if not shipment or cstr(shipment.custom_shipment_status) != "Delivered":
		return None
	return scans.get(cstr(shipment.name))


def resolve_package_status(note, shipment, order_status=None) -> str:
	if cint(note.docstatus) == 0:
		return "in_progress"
	if shipment and cstr(shipment.custom_shipment_status) == "Delivered":
		return "delivered"
	if cstr(note.custom_fulfilment_status) == "Delivered":
		return "delivered"
	if (
		not note.custom_fulfilment_status
		and not shipment
		and order_status in ("Delivered", "Partially Returned", "Returned")
	):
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
	return {"courier": courier, "number": number, "url": get_web_url(url) or ""}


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
		"grand_total": payable_total(order),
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


def read_online_gateway_payment_ids(payments: list[dict]) -> set[str]:
	"""Return Payment Entry names captured through an online gateway rather than manual or offline receipts."""
	payment_ids = [cstr(payment["id"]) for payment in payments if payment.get("id")]
	if not payment_ids:
		return set()
	from commera.commera_payment_gateways.connectors import PROFILE_DOCTYPE, get_available_payment_modes
	from commera.orders.payments import PAYMENT_REMARK_PREFIX

	gateway_modes = set(frappe.get_all(PROFILE_DOCTYPE, pluck="name")) | set(get_available_payment_modes())
	if not gateway_modes:
		return set()
	entries = frappe.db.get_values(
		"Payment Entry",
		{"name": ["in", payment_ids]},
		["name", "mode_of_payment", "remarks"],
		as_dict=True,
	)
	return {
		cstr(row.name)
		for row in entries
		if not cstr(row.remarks).strip().startswith(PAYMENT_REMARK_PREFIX)
		and cstr(row.mode_of_payment).strip() != COD_PAYMENT_MODE
		and cstr(row.mode_of_payment).strip() in gateway_modes
	}


def read_fulfilment_events(
	sales_order: str,
	order,
	payments: list[dict],
	packages: list[dict],
	*,
	logged_rows: list | None = None,
) -> list[dict]:
	"""Build order timeline milestones: persisted fulfilment logs, payments, refunds, and order placement."""
	events = []
	if logged_rows is None:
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
	for row in logged_rows:
		try:
			data = frappe.parse_json(row.content or "{}")
		except (TypeError, ValueError):
			continue
		if not isinstance(data, dict) or not data.get("text"):
			continue
		# Payment comments have no receipt link. Build payment events from the scoped receipts below.
		if data.get("icon") == "lucide-banknote":
			continue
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
						"text": (
							_("Package {0} is ready for pickup · {1}")
							if is_store_pickup(order)
							else _("Package {0} marked as shipped · {1}")
						).format(pkg["no"], units_text(pkg_units)),
						"icon": "lucide-package-check" if is_store_pickup(order) else "lucide-truck",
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
						"text": (
							_("Package {0} picked up")
							if is_store_pickup(order)
							else _("Package {0} marked as delivered")
						).format(pkg["no"]),
						"icon": "lucide-circle-check",
					}
				)

	online_payment_ids = read_online_gateway_payment_ids(payments)
	for payment in payments:
		is_online = cstr(payment.get("id")) in online_payment_ids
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
	placed_text = _("{0} · {1}").format(
		_("Order placed"), format_amount(payable_total(order), order.currency)
	)
	if is_cod:
		placed_text = (
			f"{placed_text} · {_('Pay at pickup') if is_store_pickup(order) else _('Cash on delivery')}"
		)
	events.append(
		{
			"id": f"placed:{order.name}",
			"at": cstr(order.creation or order.transaction_date),
			"text": placed_text,
			"icon": "lucide-shopping-bag",
		}
	)
	return events


def format_order_address(address) -> str | None:
	"""The street lines, then "City, State PIN" on one line, then the country; missing parts are left out."""
	part = {fieldname: cstr(address.get(fieldname)).strip() for fieldname in ADDRESS_LINE_FIELDS}
	place = ", ".join(value for value in (part["city"], part["state"]) if value)
	locality = " ".join(value for value in (place, part["pincode"]) if value)
	lines = (part["address_line1"], part["address_line2"], locality, part["country"])
	return "\n".join(line for line in lines if line) or None


def can_read_order_address(address_name: str | None) -> bool:
	return bool(
		address_name
		and frappe.permissions.has_permission("Address", doc=address_name, ptype="read", print_logs=False)
	)


def get_company_ship_from_address(order) -> str | None:
	address_name = order.get("company_address") or (
		get_company_address(order.company).company_address if order.get("company") else None
	)
	if not can_read_order_address(address_name):
		return None
	address = frappe.db.get_value("Address", address_name, ADDRESS_LINE_FIELDS, as_dict=True)
	return format_order_address(address) if address else None


def get_order_phone(order) -> str | None:
	"""The number to call about the order: the order's contact, then the customer, then the address."""
	phone = (
		order.contact_mobile
		or order.contact_phone
		or frappe.db.get_value("Customer", order.customer, "mobile_no")
	)
	if not phone:
		address_name = order.shipping_address_name or order.customer_address
		if can_read_order_address(address_name):
			phone = frappe.db.get_value("Address", address_name, "phone")
	return phone or None


def get_shipping_address(order) -> str | None:
	"""The address one part per line, as Customer detail shows it. Without an Address record, the order's
	own text, less the email and phone ERPNext appends: the customer panel shows those."""
	address_name = order.get("shipping_address_name") or order.get("customer_address")
	if address_name:
		if not can_read_order_address(address_name):
			return None
		address = frappe.db.get_value("Address", address_name, ADDRESS_LINE_FIELDS, as_dict=True)
		if address:
			return format_order_address(address)
	lines = (
		get_address_lines(order.get("shipping_address") or order.get("address_display")) or ""
	).splitlines()
	labels = tuple(f"{label}:" for word in ("Email", "Phone") for label in (word.lower(), _(word).lower()))
	kept = [line for line in lines if not line.strip().lower().startswith(labels)]
	return "\n".join(kept) or None
