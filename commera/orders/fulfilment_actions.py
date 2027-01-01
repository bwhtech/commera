# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt
"""Package fulfilment lifecycle actions: packing, splitting, shipping, holds, tracking, delivery, labels."""

import frappe
from frappe import _
from frappe.email.doctype.email_account.email_account import EmailAccount
from frappe.utils import sha256_hash, validate_url
from frappe.utils.data import cint, cstr, flt, now_datetime

from commera.checkout.cod import COD_PAYMENT_MODE
from commera.emails.notifications import (
	EVENT_EMAILS,
	get_order_recipient,
	is_customer_email_enabled,
	send_order_email,
)
from commera.events.outbox import fire_event
from commera.orders.invoicing import (
	ensure_sales_invoice,
	get_order_due,
	submit_order_payment_entry,
)
from commera.orders.packages import (
	attach_package_label_revisions,
	build_label_order_context,
	format_amount,
	get_company_ship_from_address,
	get_order_phone,
	get_shipping_address,
	log_fulfilment_event,
	next_package_number,
	read_order_packages,
	submit_fulfilled_delivery_note,
	units_text,
	validate_delivery_stock,
)
from commera.orders.payments import (
	read_order_payments_detail,
	require_payment_permission,
)
from commera.orders.picking import (
	allocate_order_fixed_charges,
	build_delivery_note_for_picks,
	build_split_delivery_note,
	compute_dn_moved_ratio,
	deduct_picks_from_dn,
	delete_draft_package_dn,
	get_linked_shipment_doc,
	get_package_number,
	lock_sales_order,
	resolve_picks_against_order,
	resolve_picks_against_package,
	scale_dn_fixed_charges,
	sync_default_warehouse,
	update_package_shipment,
	validate_editable_packing_dn,
	validate_package_dn,
	validate_packing_slip_edits,
)
from commera.orders.pickup import is_store_pickup
from commera.orders.status import update_sales_order_ecommerce_status
from commera.platform.db import latest_committed_reads
from commera.shipping.shipment import CANCELLABLE_STATUSES
from commera.shipping.tracking import read_delivered_scans

HOLD_REASONS = (
	"Waiting for stock",
	"Address needs checking",
	"Customer asked to wait",
	"Courier pickup delayed",
	"Other",
)


def start_packing_package(sales_order: str, items: str | list | None = None) -> dict:
	"""Move selected (or all) unshipped items into a new Packing package (Draft Delivery Note)."""
	frappe.has_permission("Sales Order", doc=sales_order, ptype="read", throw=True)
	frappe.has_permission("Delivery Note", ptype="create", throw=True)

	order = lock_sales_order(sales_order)
	selected, ratio = resolve_picks_against_order(order, items)
	pkg_no = next_package_number(order.name)

	dn = build_delivery_note_for_picks(order, selected, ratio)
	dn.custom_fulfilment_status = "Processing"
	dn.insert()
	validate_delivery_stock(dn)

	total_units = sum(selected.values())
	log_fulfilment_event(
		order.name,
		_("Started packing Package {0} · {1}").format(pkg_no, units_text(total_units)),
		"lucide-package-open",
	)
	update_sales_order_ecommerce_status(order.name)
	return {"delivery_note": dn.name, "package_no": pkg_no}


def fulfil_order_items(sales_order: str, items: str | list | None = None) -> dict:
	"""Ship selected (or all) unshipped items straight away into a new Shipped package."""
	frappe.has_permission("Sales Order", doc=sales_order, ptype="submit", throw=True)
	frappe.has_permission("Delivery Note", ptype="create", throw=True)
	frappe.has_permission("Delivery Note", ptype="submit", throw=True)

	order = lock_sales_order(sales_order)
	selected, ratio = resolve_picks_against_order(order, items)
	pkg_no = next_package_number(order.name)

	dn = build_delivery_note_for_picks(order, selected, ratio)
	submit_fulfilled_delivery_note(order, dn, pkg_no=pkg_no)
	return {"delivery_note": dn.name, "package_no": pkg_no}


def add_items_to_package(sales_order: str, delivery_note: str, items: str | list | None = None) -> dict:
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
	validate_delivery_stock(dn)

	pkg_no = get_package_number(order.name, dn.name)
	total_units = sum(selected.values())
	log_fulfilment_event(
		order.name,
		_("Added {0} to Package {1}").format(units_text(total_units), pkg_no),
		"lucide-package-plus",
	)
	return {"delivery_note": dn.name, "package_no": pkg_no, "label_invalidated": label_invalidated}


def split_order_package(sales_order: str, delivery_note: str, items: str | list) -> dict:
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


def remove_items_from_package(sales_order: str, delivery_note: str, items: str | list) -> dict:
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
			(
				_("Package {0} unpacked · items back in To prepare")
				if is_store_pickup(order)
				else _("Package {0} unpacked · items back in To ship")
			).format(pkg_no),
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
		(
			_("Removed {0} from Package {1} · back in To prepare")
			if is_store_pickup(order)
			else _("Removed {0} from Package {1} · back in To ship")
		).format(units_text(total_units), pkg_no),
		"lucide-package-minus",
	)
	update_sales_order_ecommerce_status(order.name)
	return {
		"unpacked": False,
		"delivery_note": dn.name,
		"package_no": pkg_no,
		"label_invalidated": label_invalidated,
	}


def fulfil_draft_package(sales_order: str, delivery_note: str) -> dict:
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
	validate_delivery_stock(dn)
	dn.submit()

	total_units = sum(flt(row.qty) for row in dn.items)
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
	return {"delivery_note": dn.name}


def unpack_draft_package(sales_order: str, delivery_note: str) -> dict:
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
		(
			_("Package {0} unpacked · items back in To prepare")
			if is_store_pickup(order)
			else _("Package {0} unpacked · items back in To ship")
		).format(pkg_no),
		"lucide-undo-2",
	)
	update_sales_order_ecommerce_status(order.name)
	return {"unpacked": True}


def cancel_shipped_package(sales_order: str, delivery_note: str) -> dict:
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
		(
			_("Package {0} is no longer ready · items back in To prepare")
			if is_store_pickup(order)
			else _("Shipment of Package {0} cancelled · items back in To ship")
		).format(pkg_no),
		"lucide-ban",
	)
	update_sales_order_ecommerce_status(order.name)
	return {"cancelled": True}


def put_package_on_hold(sales_order: str, delivery_note: str, reason: str, note: str | None = None) -> dict:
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


def release_held_package(sales_order: str, delivery_note: str) -> dict:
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


def update_package_tracking(
	sales_order: str,
	delivery_note: str,
	courier: str,
	number: str,
	url: str | None = None,
	notify: int | bool = False,
) -> dict:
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
		frappe.db.savepoint("tracking_email")
		try:
			notified = send_tracking_email(order, dn, clean_courier, clean_number, clean_url)
		except Exception:
			frappe.db.rollback(save_point="tracking_email")
			frappe.log_error(
				title="Tracking email failed", reference_doctype="Delivery Note", reference_name=dn.name
			)
	return {
		"tracking": {"courier": clean_courier, "number": clean_number, "url": clean_url},
		"notified": notified,
	}


def send_tracking_email(order, dn, courier: str, number: str, url: str) -> bool:
	template = EVENT_EMAILS["order_shipment_dispatched"]
	recipient = get_order_recipient(order)
	if not recipient or not is_customer_email_enabled(template):
		return False
	if not frappe.flags.mute_emails and not EmailAccount.find_outgoing():
		return False
	# The order lock serializes retries. A failed queue insert leaves no message to suppress a retry.
	digest = sha256_hash(frappe.as_json([order.name, dn.name, recipient, courier, number, url]))
	message_id = f"{digest}@{frappe.local.site}"
	with latest_committed_reads():
		queued = frappe.db.get_value(
			"Email Queue", {"message_id": message_id, "status": ["!=", "Error"]}, "name", for_update=True
		)
	if queued:
		return True
	line_items = [
		{"item_code": row.item_code, "item_name": row.item_name, "qty": flt(row.qty)} for row in dn.items
	]
	send_order_email(
		template,
		order,
		[recipient],
		{
			"carrier": courier,
			"awb": number,
			"tracking_url": url,
			"line_items": line_items,
		},
		message_id=message_id,
	)
	first_name = (order.customer_name or order.customer or "").split(" ")[0]
	log_fulfilment_event(
		order.name,
		_("Queued the tracking email for {0}").format(first_name or _("customer")),
		"lucide-mail",
	)
	return True


def deliver_package(
	sales_order: str,
	delivery_note: str,
	collected: str | None = None,
	amount: float | None = None,
) -> dict:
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

	shipment = get_linked_shipment_doc(dn.name)
	delivered_at = dn.custom_delivered_at
	if not delivered_at:
		if shipment and cstr(shipment.custom_shipment_status) == "Delivered":
			# Preserve the historical first scan, or the dispatch fallback if the time is unknown.
			delivered_at = read_delivered_scans([shipment.name]).get(cstr(shipment.name))
		else:
			delivered_at = now_datetime()
	dn.db_set({"custom_fulfilment_status": "Delivered", "custom_delivered_at": delivered_at})

	if shipment and cstr(shipment.custom_shipment_status) != "Delivered":
		update_package_shipment(shipment, {"custom_shipment_status": "Delivered"})

	pkg_no = get_package_number(order.name, dn.name)
	log_fulfilment_event(
		order.name,
		(
			_("Package {0} picked up") if is_store_pickup(order) else _("Package {0} marked as delivered")
		).format(pkg_no),
		"lucide-circle-check",
	)

	update_sales_order_ecommerce_status(order.name)
	return {"delivered": True}


def fail_package_delivery(sales_order: str, delivery_note: str) -> dict:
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
		(
			_("Package {0} marked as not picked up")
			if is_store_pickup(order)
			else _("Package {0} marked as not delivered")
		).format(pkg_no),
		"lucide-circle-dashed",
	)
	update_sales_order_ecommerce_status(order.name)
	return {"delivered": False}


def record_package_label_printed(
	sales_order: str,
	delivery_note: str,
	paper_size: str | None = None,
	revision: str | None = None,
) -> dict:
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
