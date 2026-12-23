# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

from datetime import datetime

import frappe
from frappe.utils.data import cstr

from commera.shipping.shipment import get_order_shipments


def read_order_tracking(sales_order: str) -> dict:
	shipments = get_order_shipments(
		sales_order, fields=["name", "awb_number", "carrier", "custom_shipment_status", "tracking_url"]
	)
	if not shipments or not shipments[0].awb_number:
		return {"has_tracking": False}

	shipment = shipments[0]
	events = frappe.get_all(
		"Shipping Tracking Event",
		filters={"parent": shipment.name, "parenttype": "Shipment"},
		fields=["timestamp", "status", "location", "message"],
		order_by="timestamp desc",
	)
	return {
		"has_tracking": True,
		"awb": shipment.awb_number,
		"carrier": shipment.carrier,
		"status": shipment.custom_shipment_status,
		"tracking_url": shipment.tracking_url,
		"events": events,
	}


def is_delivered_scan(status: str | None) -> bool:
	"""Shiprocket shouts "DELIVERED" and AfterShip says "Delivered". "RTO DELIVERED" is back at the store."""
	return cstr(status).strip().lower() == "delivered"


def read_delivered_scans(shipment_names: list) -> dict[str, datetime]:
	"""When the carrier first scanned each Shipment as delivered, by Shipment."""
	if not shipment_names:
		return {}
	scans = {}
	for event in frappe.get_all(
		"Shipping Tracking Event",
		filters={
			"parent": ["in", shipment_names],
			"parenttype": "Shipment",
			"timestamp": ["is", "set"],
			"status": ["like", "%delivered%"],
		},
		fields=["parent", "timestamp", "status"],
		order_by="timestamp asc",
	):
		if is_delivered_scan(event.status):
			scans.setdefault(cstr(event.parent), event.timestamp)
	return scans
