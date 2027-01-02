"""Backfill commera_order_paid_recorded on existing paid store orders before log clearing runs."""

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
from frappe.query_builder import DocType
from frappe.utils import add_days, create_batch, now_datetime

from commera.commera.customizations import CUSTOM_FIELDS
from commera.events.order_events import get_settled_cod_orders_query
from commera.platform.store_config import IN_CLAUSE_CHUNK_SIZE


def execute():
	field = next(
		row for row in CUSTOM_FIELDS["Sales Order"] if row["fieldname"] == "commera_order_paid_recorded"
	)
	create_custom_fields({"Sales Order": [field]})

	sales_order = DocType("Sales Order")
	commera_event = DocType("Commera Event")
	recorded = set(
		frappe.qb.from_(commera_event)
		.select(commera_event.reference_name)
		.where((commera_event.reference_doctype == "Sales Order") & (commera_event.event == "order_paid"))
		.run(pluck=True)
	)
	recorded.update(
		get_settled_cod_orders_query()
		.where(sales_order.modified < add_days(now_datetime(), -1))
		.run(pluck=True)
	)
	for chunk in create_batch(sorted(recorded), IN_CLAUSE_CHUNK_SIZE):
		(
			frappe.qb.update(sales_order)
			.set(sales_order.commera_order_paid_recorded, 1)
			.where(sales_order.name.isin(chunk))
		).run()
