# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import frappe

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
