import frappe
from frappe.utils import flt

from commera.platform.compat import make_sales_return
from commera.platform.db import latest_committed_reads
from commera.platform.session import system_user_session


def on_submit(delivery_note, method=None):
	if delivery_note.is_return:
		create_credit_notes(delivery_note)
		announce_returns(delivery_note)


def announce_returns(note):
	from commera.events.plugin_events import fire_event
	from commera.orders.packages import read_package_shipments
	from commera.orders.status import get_fulfilment_status

	if note.return_against:
		shipment = read_package_shipments([note.return_against]).get(note.return_against)
		if shipment and shipment.custom_shipment_status == "RTO":
			return
	for order in sorted(get_store_orders(note)):
		status = get_fulfilment_status(order)
		if status not in ("Returned", "Partially Returned"):
			continue
		fire_event("order_fulfilled", "Sales Order", order)
		fire_event(
			"order_returned",
			"Sales Order",
			order,
			data={"status": status, "partial": status == "Partially Returned", "delivery_note": note.name},
			key=note.name,
		)


def get_store_orders(note) -> set:
	from commera.events.plugin_events import STORE_ORDER_TYPE

	order_names = {item.against_sales_order for item in note.items if item.against_sales_order}
	if not order_names:
		return set()
	return set(
		frappe.get_all(
			"Sales Order",
			filters={"name": ["in", list(order_names)], "order_type": STORE_ORDER_TYPE},
			pluck="name",
		)
	)


@latest_committed_reads()
def create_credit_notes(return_note):
	# Only store orders get automatic credit notes; staff handle other ERPNext returns themselves.
	store_orders = get_store_orders(return_note)
	items = [
		item for item in return_note.items if item.so_detail and item.against_sales_order in store_orders
	]
	if not items:
		return
	invoiced = get_invoiced_lines(list({item.so_detail for item in items}))
	parcel_qty = {}
	for item in items:
		key = (item.so_detail, item.dn_detail)
		parcel_qty[key] = parcel_qty.get(key, 0) + abs(flt(item.qty))

	# A parcel can be invoiced partly on its own and partly against the order.
	parcels = {item.dn_detail for item in items if item.dn_detail}
	parcel_bills = {row.name for row in invoiced if row.dn_detail in parcels}
	order_bills = {row.name for row in invoiced if not row.dn_detail}
	with system_user_session():
		if parcel_bills and order_bills:
			# Take the same lock order even when concurrent returns prioritise different parcels.
			frappe.db.get_values(
				"Sales Invoice",
				{"name": ["in", sorted(parcel_bills | order_bills)]},
				order_by="name asc",
				for_update=True,
			)
		for invoice_name in sorted(parcel_bills):
			save_credit_note(invoice_name, parcel_qty)
			if not any(parcel_qty.values()):
				return

		order_qty = {}
		for (order_line, _), qty in parcel_qty.items():
			order_qty[order_line] = order_qty.get(order_line, 0) + qty
		for invoice_name in sorted(order_bills):
			save_credit_note(invoice_name, order_qty)
			if not any(order_qty.values()):
				return


def get_invoiced_lines(so_details: list) -> list:
	sales_invoice = frappe.qb.DocType("Sales Invoice")
	sales_invoice_item = frappe.qb.DocType("Sales Invoice Item")
	return (
		frappe.qb.from_(sales_invoice_item)
		.join(sales_invoice)
		.on(sales_invoice.name == sales_invoice_item.parent)
		.select(sales_invoice.name, sales_invoice_item.dn_detail)
		.distinct()
		.where(sales_invoice_item.so_detail.isin(so_details))
		.where(sales_invoice.docstatus == 1)
		.where(sales_invoice.is_return == 0)
	).run(as_dict=True)


def creditable_stock(invoice):
	"""Lock posted credits too. The mapper may still see a snapshot from before the invoice lock."""
	remaining = {row.name: abs(flt(row.qty)) * (flt(row.conversion_factor) or 1) for row in invoice.items}
	credits = frappe.db.get_values(
		"Sales Invoice",
		{"return_against": invoice.name, "docstatus": 1, "is_return": 1},
		"name",
		pluck=True,
		for_update=True,
	)
	if not credits:
		return remaining
	for row in frappe.db.get_values(
		"Sales Invoice Item",
		{"parent": ["in", credits]},
		["sales_invoice_item", "qty", "conversion_factor"],
		as_dict=True,
		for_update=True,
	):
		if row.sales_invoice_item in remaining:
			remaining[row.sales_invoice_item] -= abs(flt(row.qty)) * (flt(row.conversion_factor) or 1)
	return remaining


@latest_committed_reads()
def save_credit_note(invoice_name: str, returned_qty: dict):
	invoice = frappe.get_doc("Sales Invoice", invoice_name, for_update=True)
	if invoice.docstatus != 1 or invoice.is_return:
		return
	remaining = creditable_stock(invoice)
	credit_note = make_sales_return(invoice_name)

	# ERPNext maps only the remaining creditable units. Consume the request across all invoices.
	allocated = []
	for item in credit_note.items:
		# An invoice made from a parcel only credits that parcel. Order-level invoices share the remainder.
		key = (item.so_detail, item.dn_detail) if item.dn_detail else item.so_detail
		factor = flt(item.conversion_factor) or 1
		available = remaining.get(item.sales_invoice_item, 0) / factor
		qty = min(returned_qty.get(key, 0), abs(flt(item.qty)), available)
		if qty > 0:
			item.qty = -qty
			returned_qty[key] -= qty
			remaining[item.sales_invoice_item] -= qty * factor
			allocated.append(item)
	credit_note.items = allocated
	if not credit_note.items:
		return

	credit_note.shipping_rule = None
	credit_note.taxes = [tax for tax in credit_note.taxes if tax.charge_type != "Actual"]
	for index, tax in enumerate(credit_note.taxes, start=1):
		tax.idx = index

	credit_note.calculate_taxes_and_totals()
	if (
		flt(invoice.discount_amount)
		and flt(invoice.total) > 0
		and not flt(invoice.get("custom_code_order_discount"))
	):
		share = abs(flt(credit_note.total)) / flt(invoice.total)
		credit_note.additional_discount_percentage = 0
		credit_note.discount_amount = -flt(
			flt(invoice.discount_amount) * share, credit_note.precision("discount_amount")
		)
		credit_note.calculate_taxes_and_totals()

	credit_note.flags.ignore_permissions = True
	credit_note.insert()
	credit_note.submit()
	return credit_note
