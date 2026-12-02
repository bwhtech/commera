# Copyright (c) 2026, company@bwhstudios.com and Contributors

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils.data import flt

from commera.compat import make_delivery_note, make_sales_invoice
from commera.doc_events.delivery_note import save_credit_note
from commera.tests.test_admin_orders import (
	ITEM_RATE,
	get_company_account,
	make_shipping_rule,
	make_test_sales_order,
)
from commera.tests.test_discount_codes import CAP_RATE, SHIRT_RATE, DiscountCodeTestCase

try:
	from erpnext.stock.doctype.delivery_note.mapper import make_sales_return as make_delivery_return
except ImportError:
	from erpnext.stock.doctype.delivery_note.delivery_note import make_sales_return as make_delivery_return

SHIPPING = 40.0
COD_CHARGE = 25.0
TAX_RATE = 10.0


def make_order(shipping_and_cod=False, tax=False, discount=0.0):
	shipping_rule = make_shipping_rule(SHIPPING).name if shipping_and_cod else None
	sales_order = make_test_sales_order(
		submit=False, shipping_rule=shipping_rule, cod_charge=COD_CHARGE if shipping_and_cod else 0
	)
	if tax:
		sales_order.append(
			"taxes",
			{
				"charge_type": "On Net Total",
				"account_head": get_company_account(),
				"description": "ZZ VAT",
				"rate": TAX_RATE,
			},
		)
	if discount:
		sales_order.apply_discount_on = "Net Total"
		sales_order.discount_amount = discount
	sales_order.save()
	sales_order.submit()
	return sales_order


def invoice(sales_order):
	sales_invoice = make_sales_invoice(sales_order.name)
	sales_invoice.insert()
	sales_invoice.submit()
	return sales_invoice


def ship(sales_order):
	delivery_note = make_delivery_note(sales_order.name)
	delivery_note.insert()
	delivery_note.submit()
	return delivery_note


def return_items(delivery_note, qty):
	return_note = make_delivery_return(delivery_note.name)
	for item in return_note.items:
		item.qty = -qty
	return_note.insert()
	return_note.submit()
	return return_note


def get_credit_notes(sales_invoice):
	names = frappe.get_all(
		"Sales Invoice",
		filters={"return_against": sales_invoice.name, "is_return": 1, "docstatus": 1},
		pluck="name",
		order_by="creation asc",
	)
	return [frappe.get_doc("Sales Invoice", name) for name in names]


class TestReturnCreditNotes(IntegrationTestCase):
	def test_a_return_credits_only_the_returned_qty(self):
		sales_order = make_order()
		sales_invoice = invoice(sales_order)
		return_items(ship(sales_order), 1)

		credit_notes = get_credit_notes(sales_invoice)
		self.assertEqual(len(credit_notes), 1)
		self.assertEqual([flt(item.qty) for item in credit_notes[0].items], [-1])
		self.assertEqual(flt(credit_notes[0].grand_total), -ITEM_RATE)

	def test_shipping_and_the_cod_fee_are_never_credited_but_the_tax_on_the_lines_is(self):
		sales_order = make_order(shipping_and_cod=True, tax=True)
		sales_invoice = invoice(sales_order)
		self.assertEqual(
			flt(sales_invoice.grand_total), 2 * ITEM_RATE * (1 + TAX_RATE / 100) + SHIPPING + COD_CHARGE
		)

		return_items(ship(sales_order), 2)

		credit_note = get_credit_notes(sales_invoice)[0]
		self.assertEqual([tax.charge_type for tax in credit_note.taxes], ["On Net Total"])
		self.assertEqual(flt(credit_note.total_taxes_and_charges), -2 * ITEM_RATE * TAX_RATE / 100)
		self.assertEqual(flt(credit_note.grand_total), -2 * ITEM_RATE * (1 + TAX_RATE / 100))

	def test_an_order_discount_is_credited_in_proportion_to_the_returned_lines(self):
		sales_order = make_order(discount=30)
		sales_invoice = invoice(sales_order)

		return_items(ship(sales_order), 1)

		credit_note = get_credit_notes(sales_invoice)[0]
		self.assertEqual(flt(credit_note.discount_amount), -15)
		self.assertEqual(flt(credit_note.grand_total), -(ITEM_RATE - 15))

	def test_two_partial_returns_credit_the_whole_sale_once(self):
		sales_order = make_order(tax=True)
		sales_invoice = invoice(sales_order)
		delivery_note = ship(sales_order)

		return_items(delivery_note, 1)
		return_items(delivery_note, 1)

		credit_notes = get_credit_notes(sales_invoice)
		self.assertEqual(len(credit_notes), 2)
		self.assertEqual(sum(flt(note.grand_total) for note in credit_notes), -flt(sales_invoice.grand_total))
		self.assertEqual(
			[flt(note.outstanding_amount) for note in credit_notes],
			[flt(note.grand_total) for note in credit_notes],
		)

	def test_a_return_on_an_order_with_no_invoice_makes_no_credit_note(self):
		sales_order = make_order()

		return_note = return_items(ship(sales_order), 1)

		self.assertEqual(return_note.docstatus, 1)
		self.assertFalse(
			frappe.db.exists("Sales Invoice", {"is_return": 1, "customer": sales_order.customer})
		)


class TestCodeDiscountCreditNotes(DiscountCodeTestCase):
	def test_a_code_order_discount_is_credited_in_proportion_to_the_returned_lines(self):
		code = self.create_code(percentage=10)
		sales_order = self.place_order(self.create_quotation({self.shirt: 1, self.cap: 1}, (code,)))
		sales_order.submit()
		sales_invoice = make_sales_invoice(sales_order.name)
		sales_invoice.insert(ignore_permissions=True)
		sales_invoice.submit()
		order_discount = flt((SHIRT_RATE + CAP_RATE) / 10)
		self.assertEqual(flt(sales_invoice.discount_amount), order_discount)

		cap_line = self.get_line(sales_order, self.cap).name
		credit_note = save_credit_note(sales_invoice.name, {cap_line: 1})

		cap_discount = flt(order_discount * CAP_RATE / (SHIRT_RATE + CAP_RATE))
		self.assertEqual(flt(credit_note.discount_amount), -cap_discount)
		self.assertEqual(flt(credit_note.net_total), -(CAP_RATE - cap_discount))
