from commera.orders.delivery_dates import record_delivery
from commera.orders.status import update_so_status_from_related_doc
from commera.shipping.shipment import (
	fire_dispatched_events,
	get_erpnext_status,
	sync_erpnext_status,
	validate_carrier_cancel,
	validate_carrier_links,
	validate_tracking_url,
)


def validate(doc, method=None):
	validate_tracking_url(doc)
	validate_carrier_links(doc)
	sync_erpnext_status(doc)


def before_update_after_submit(doc, method=None):
	validate_tracking_url(doc)
	validate_carrier_links(doc)
	sync_erpnext_status(doc)


def on_update(doc, method=None):
	record_delivery(doc)
	update_so_status_from_related_doc(doc, method)


def on_submit(doc, method=None):
	doc.db_set("status", get_erpnext_status(doc))
	update_so_status_from_related_doc(doc, method)
	fire_dispatched_events(doc)


def on_update_after_submit(doc, method=None):
	record_delivery(doc)
	update_so_status_from_related_doc(doc, method)
	if doc.has_value_changed("custom_shipment_status"):
		fire_dispatched_events(doc)


def before_cancel(doc, method=None):
	validate_carrier_cancel(doc)


def on_cancel(doc, method=None):
	update_so_status_from_related_doc(doc, method)
