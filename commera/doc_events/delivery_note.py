import frappe
from frappe.utils import flt

from commera.compat import make_sales_return
from commera.core import system_user_session


def on_submit(delivery_note, method=None):
	if delivery_note.is_return:
		create_credit_notes(delivery_note)


def create_credit_notes(return_note):
	returned_qty = {}
	for item in return_note.items:
		if item.so_detail:
			returned_qty[item.so_detail] = returned_qty.get(item.so_detail, 0) + abs(flt(item.qty))
	if not returned_qty:
		return

	for invoice_name in get_invoices_for_order_lines(list(returned_qty)):
		with system_user_session():
			save_credit_note(invoice_name, returned_qty)


def get_invoices_for_order_lines(so_details: list) -> list:
	sales_invoice = frappe.qb.DocType("Sales Invoice")
	sales_invoice_item = frappe.qb.DocType("Sales Invoice Item")
	rows = (
		frappe.qb.from_(sales_invoice_item)
		.join(sales_invoice)
		.on(sales_invoice.name == sales_invoice_item.parent)
		.select(sales_invoice.name)
		.distinct()
		.where(sales_invoice_item.so_detail.isin(so_details))
		.where(sales_invoice.docstatus == 1)
		.where(sales_invoice.is_return == 0)
	).run(as_dict=True)
	return [row.name for row in rows]


def save_credit_note(invoice_name: str, returned_qty: dict):
	invoice = frappe.get_doc("Sales Invoice", invoice_name)
	credit_note = make_sales_return(invoice_name)

	credit_note.items = [item for item in credit_note.items if item.so_detail in returned_qty]
	for item in credit_note.items:
		item.qty = -min(returned_qty[item.so_detail], abs(flt(item.qty)))
	if not credit_note.items:
		return

	credit_note.shipping_rule = None
	credit_note.taxes = [tax for tax in credit_note.taxes if tax.charge_type != "Actual"]
	for index, tax in enumerate(credit_note.taxes, start=1):
		tax.idx = index

	credit_note.calculate_taxes_and_totals()
	if flt(invoice.discount_amount) and not flt(invoice.get("custom_code_order_discount")):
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
