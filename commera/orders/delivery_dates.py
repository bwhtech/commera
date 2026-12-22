# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt
"""When each parcel of an order reached the shopper. Datetimes are in the site's time zone, the store's own."""

from datetime import datetime

import frappe
from frappe.utils.data import cstr, get_datetime, get_time, getdate, now_datetime

from commera.orders.packages import read_package_shipments, resolve_package_status
from commera.shipping.shipment import get_delivery_notes
from commera.shipping.tracking import is_delivered_scan, read_delivered_scans

NOTE_FIELDS = [
	"name",
	"docstatus",
	"posting_date",
	"posting_time",
	"custom_fulfilment_status",
	"custom_fulfilled_at",
	"custom_delivered_at",
]


def read_delivery_dates(sales_order: str, note_names: list[str], *, for_update=False) -> dict[str, datetime]:
	"""The delivery time of each delivered parcel, by Delivery Note: as recorded, else the first carrier scan,
	else the dispatch time. That is never later than the real delivery, so it cannot lengthen a window."""
	notes = frappe.db.get_values(
		"Delivery Note",
		{"name": ["in", note_names], "docstatus": 1, "is_return": 0},
		NOTE_FIELDS,
		as_dict=True,
		for_update=for_update,
	)
	shipments = read_package_shipments(note_names, for_update=for_update)
	unlinked = [note for note in notes if is_order_tracked(note, shipments)]
	if unlinked:
		order_shipment = read_order_shipment(sales_order)
		shipments.update({cstr(note.name): order_shipment for note in unlinked if order_shipment})

	# A legacy Desk note without tracking counts as delivered, as in get_store_status.
	delivered = [
		note
		for note in notes
		if resolve_package_status(note, shipments.get(cstr(note.name)), "Delivered") == "delivered"
	]
	scans = read_delivered_scans(
		[
			shipments[cstr(note.name)].name
			for note in delivered
			if not note.custom_delivered_at and cstr(note.name) in shipments
		]
	)
	return {
		cstr(note.name): note.custom_delivered_at
		or scans.get(cstr(shipments.get(cstr(note.name), frappe._dict()).name))
		or get_dispatch_time(note)
		for note in delivered
	}


def record_delivery(shipment):
	"""Date the parcels of a shipment the moment its carrier reports it delivered."""
	if (
		shipment.docstatus == 2
		or shipment.custom_shipment_status != "Delivered"
		or not shipment.has_value_changed("custom_shipment_status")
	):
		return
	delivered_at = get_carrier_delivery_time(shipment) or now_datetime()
	for note in get_undated_notes(shipment):
		frappe.db.set_value("Delivery Note", note, "custom_delivered_at", delivered_at, update_modified=False)


def get_carrier_delivery_time(shipment) -> datetime | None:
	"""The latest Delivered scan on the Shipment, so a parcel delivered again is not dated by the first try."""
	scans = [
		get_datetime(event.timestamp)
		for event in shipment.custom_tracking_events
		if event.timestamp and is_delivered_scan(event.status)
	]
	return min(max(scans), now_datetime()) if scans else None


def get_undated_notes(shipment) -> list[str]:
	"""Parcels this delivery dates. One staff already marked delivered keeps the time they gave it."""
	names = get_delivery_notes(shipment)
	if not names and shipment.custom_sales_order:
		names = get_order_tracked_notes(shipment.custom_sales_order)
	if not names:
		return []
	notes = frappe.get_all(
		"Delivery Note",
		filters={"name": ["in", names], "docstatus": 1, "is_return": 0},
		fields=["name", "custom_fulfilment_status"],
	)
	return [note.name for note in notes if note.custom_fulfilment_status != "Delivered"]


def get_order_tracked_notes(sales_order: str) -> list[str]:
	order_shipment = read_order_shipment(sales_order)
	# Another of the order's shipments is still on its way, and nothing says which parcel it carries.
	if not order_shipment or order_shipment.custom_shipment_status != "Delivered":
		return []
	names = frappe.get_all(
		"Delivery Note Item",
		filters={"against_sales_order": sales_order, "docstatus": 1, "qty": [">", 0]},
		pluck="parent",
		distinct=True,
	)
	if not names:
		return []
	shipments = read_package_shipments(names)
	notes = frappe.get_all(
		"Delivery Note",
		filters={"name": ["in", names], "custom_delivered_at": ["is", "not set"]},
		fields=["name", "custom_fulfilment_status"],
	)
	return [note.name for note in notes if is_order_tracked(note, shipments)]


def is_order_tracked(note, shipments: dict) -> bool:
	"""A plugin's Shipment can name only the order. It then tracks the notes with no status of their own."""
	return not note.custom_fulfilment_status and cstr(note.name) not in shipments


def read_order_shipment(sales_order: str) -> frappe._dict | None:
	"""The order's Shipment that names no Delivery Note, one not delivered yet before one that is."""
	# On an order with drop-ship lines, such a Shipment is the supplier's parcel.
	if frappe.db.exists("Sales Order Item", {"parent": sales_order, "delivered_by_supplier": 1}):
		return None
	shipments = frappe.get_all(
		"Shipment",
		filters=[
			["custom_sales_order", "=", sales_order],
			["docstatus", "<", 2],
			["custom_shipment_status", "!=", "Cancelled"],
			["Shipment Delivery Note", "delivery_note", "is", "not set"],
		],
		fields=["name", "custom_shipment_status"],
		order_by="creation desc",
	)
	return next(
		(shipment for shipment in shipments if shipment.custom_shipment_status != "Delivered"),
		shipments[0] if shipments else None,
	)


def get_dispatch_time(note) -> datetime:
	return note.custom_fulfilled_at or datetime.combine(
		getdate(note.posting_date), get_time(note.posting_time or "00:00:00")
	)
