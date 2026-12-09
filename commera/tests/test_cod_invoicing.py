# Copyright (c) 2026, company@bwhstudios.com and Contributors

import frappe
from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry
from frappe.tests import IntegrationTestCase
from frappe.utils.data import flt, nowdate

from commera.api.admin.orders import confirm_order, describe_payment, fulfil_order, read_order_invoices
from commera.api.orders import get_order_payments
from commera.core import COD_PAYMENT_MODE
from commera.tests.test_admin_orders import make_test_sales_order
from commera.tests.test_order_status import deliver as ship_lines
from commera.utils import update_sales_order_ecommerce_status


def make_cod_order(submit=True):
	sales_order = make_test_sales_order(order_type="Shopping Cart", submit=False)
	sales_order.db_set("custom_ecommerce_payment_mode", COD_PAYMENT_MODE, update_modified=False)
	sales_order.reload()
	if submit:
		confirm_order(sales_order.name)
	return sales_order.reload()


def deliver(sales_order):
	fulfil_order(sales_order.name)
	update_sales_order_ecommerce_status(sales_order.name)
	return sales_order.reload()


class TestCodInvoicing(IntegrationTestCase):
	def test_confirming_invoices_the_order_unpaid(self):
		sales_order = make_cod_order()
		update_sales_order_ecommerce_status(sales_order.name)

		invoices = read_order_invoices(sales_order.name)
		self.assertEqual(len(invoices), 1)
		invoice = frappe.get_doc("Sales Invoice", invoices[0])
		self.assertEqual(flt(invoice.grand_total), flt(sales_order.grand_total))
		self.assertEqual(flt(invoice.outstanding_amount), flt(invoice.rounded_total or invoice.grand_total))
		self.assertEqual(invoice.status, "Unpaid")
		self.assertEqual(get_order_payments(sales_order.name), [])
		self.assertEqual(describe_payment(sales_order)["label"], "Cash on delivery")

	def test_an_order_confirmed_before_invoicing_on_confirm_is_invoiced_on_delivery(self):
		sales_order = make_cod_order(submit=False)
		sales_order.submit()
		self.assertEqual(read_order_invoices(sales_order.name), [])

		deliver(sales_order)

		self.assertEqual(len(read_order_invoices(sales_order.name)), 1)
		self.assertEqual(len(get_order_payments(sales_order.name)), 1)

	def test_cash_recorded_before_delivery_is_not_booked_again(self):
		sales_order = make_cod_order()
		invoice_name = read_order_invoices(sales_order.name)[0]
		payment_entry = get_payment_entry("Sales Invoice", invoice_name)
		payment_entry.reference_no = "ZZ-COUNTER"
		payment_entry.reference_date = nowdate()
		payment_entry.insert().submit()

		deliver(sales_order)

		self.assertEqual(len(get_order_payments(sales_order.name)), 1)
		self.assertEqual(frappe.db.get_value("Sales Invoice", invoice_name, "outstanding_amount"), 0)

	def test_delivery_books_the_cash_on_the_confirmed_invoice(self):
		sales_order = deliver(make_cod_order())

		invoices = read_order_invoices(sales_order.name)
		self.assertEqual(len(invoices), 1)
		invoice = frappe.get_doc("Sales Invoice", invoices[0])
		self.assertEqual(invoice.outstanding_amount, 0)
		self.assertEqual(flt(invoice.grand_total), flt(sales_order.grand_total))

		payments = get_order_payments(sales_order.name)
		self.assertEqual(len(payments), 1)
		self.assertEqual(payments[0].mode_of_payment, COD_PAYMENT_MODE)
		self.assertEqual(payments[0].reference_no, sales_order.name)
		self.assertEqual(
			flt(payments[0].paid_amount), flt(sales_order.rounded_total or sales_order.grand_total)
		)
		self.assertEqual(
			frappe.db.get_value("Sales Order", sales_order.name, "custom_ecommerce_status"), "Delivered"
		)
		self.assertEqual(describe_payment(sales_order)["key"], "paid")

	def test_a_second_delivered_recompute_bills_nothing_more(self):
		sales_order = deliver(make_cod_order())
		frappe.db.set_value("Sales Order", sales_order.name, "custom_ecommerce_status", "Shipped")

		update_sales_order_ecommerce_status(sales_order.name)
		update_sales_order_ecommerce_status(sales_order.name)

		self.assertEqual(len(read_order_invoices(sales_order.name)), 1)
		self.assertEqual(len(get_order_payments(sales_order.name)), 1)

	def test_a_carrier_delivery_invoices_the_order(self):
		sales_order = make_cod_order()
		frappe.get_doc(
			{
				"doctype": "Shipment",
				"custom_sales_order": sales_order.name,
				"custom_shipment_status": "Delivered",
			}
		).db_insert()

		update_sales_order_ecommerce_status(sales_order.name)

		self.assertEqual(len(read_order_invoices(sales_order.name)), 1)
		self.assertEqual(len(get_order_payments(sales_order.name)), 1)

	def test_a_shipped_cod_order_is_not_paid_yet(self):
		sales_order = make_cod_order()
		frappe.get_doc(
			{
				"doctype": "Shipment",
				"custom_sales_order": sales_order.name,
				"custom_shipment_status": "In Transit",
			}
		).db_insert()

		update_sales_order_ecommerce_status(sales_order.name)

		self.assertEqual(len(read_order_invoices(sales_order.name)), 1)
		self.assertEqual(get_order_payments(sales_order.name), [])

	def test_a_prepaid_order_is_left_to_checkout(self):
		sales_order = make_test_sales_order(order_type="Shopping Cart")
		sales_order.db_set("custom_ecommerce_payment_mode", "ZZ Gateway", update_modified=False)

		deliver(sales_order)

		self.assertEqual(read_order_invoices(sales_order.name), [])

	def test_a_desk_order_is_left_to_the_merchant(self):
		sales_order = make_test_sales_order()

		deliver(sales_order)

		self.assertEqual(sales_order.custom_ecommerce_payment_mode, COD_PAYMENT_MODE)
		self.assertEqual(read_order_invoices(sales_order.name), [])

	def test_a_closed_part_shipped_order_is_not_paid(self):
		sales_order = make_cod_order()
		ship_lines(sales_order, first_line_qty=1)
		frappe.get_doc("Sales Order", sales_order.name).update_status("Closed")

		update_sales_order_ecommerce_status(sales_order.name)

		self.assertEqual(
			frappe.db.get_value("Sales Order", sales_order.name, "custom_ecommerce_status"), "Delivered"
		)
		self.assertEqual(get_order_payments(sales_order.name), [])
