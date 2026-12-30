# Copyright (c) 2026, company@bwhstudios.com and Contributors

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import now_datetime
from frappe.utils.data import flt

from commera.orders.refunds import cancel_shopper_order
from commera.orders.returns import make_return_note, return_items
from commera.platform.compat import make_delivery_note, make_sales_invoice, make_sales_return
from commera.sdk.account import get_invoice_url
from commera.tests.test_admin_orders import ITEM_RATE, make_shipping_rule, make_test_sales_order
from commera.tests.test_discount_codes import CAP_RATE, SHIRT_RATE, DiscountCodeTestCase
from commera.tests.test_order_access import make_website_user

SHIPPING = 40.0
COD_CHARGE = 25.0
TRACKING = {
	"custom_fulfilment_status": "Delivered",
	"custom_tracking_carrier": "ZZ Carrier",
	"custom_tracking_number": "ZZ-TRACK-1",
	"custom_tracking_url": "https://example.com/track/1",
	"custom_fulfilled_at": "2026-01-01 10:00:00",
}


def make_discounted_order(discount: float, *, shipping_and_cod=True):
	shipping_rule = make_shipping_rule(SHIPPING).name if shipping_and_cod else None
	sales_order = make_test_sales_order(
		submit=False, shipping_rule=shipping_rule, cod_charge=COD_CHARGE if shipping_and_cod else 0
	)
	sales_order.apply_discount_on = "Net Total"
	sales_order.discount_amount = discount
	sales_order.save()
	sales_order.submit()
	return sales_order


def deliver(sales_order):
	note = make_delivery_note(sales_order.name)
	note.insert()
	note.submit()
	note.db_set({**TRACKING, "custom_delivered_at": now_datetime()})
	return frappe.get_doc("Delivery Note", note.name)


def invoice(sales_order):
	sales_invoice = make_sales_invoice(sales_order.name)
	sales_invoice.flags.ignore_permissions = True
	sales_invoice.insert()
	sales_invoice.submit()
	return sales_invoice


class TestShopperReturnNotes(IntegrationTestCase):
	"""Two units at 150 with an order discount, a flat shipping rule, and a COD fee."""

	def setUp(self):
		self.addCleanup(frappe.clear_document_cache, "Commera Settings", "Commera Settings")
		self.addCleanup(frappe.db.rollback)
		frappe.db.set_single_value("Commera Settings", "return_period", 30)
		frappe.clear_document_cache("Commera Settings", "Commera Settings")

	def request_return(self, sales_order, qty):
		return_items(sales_order.name, [{"item_code": sales_order.items[0].item_code, "qty": qty}])
		name = frappe.db.get_value(
			"Delivery Note Item", {"against_sales_order": sales_order.name, "qty": ["<", 0]}, "parent"
		)
		return frappe.get_doc("Delivery Note", name)

	def test_a_full_return_reverses_the_discounted_goods_and_no_charges(self):
		sales_order = make_discounted_order(30)
		self.assertEqual(flt(sales_order.net_total), 2 * ITEM_RATE - 30)
		deliver(sales_order)

		return_note = self.request_return(sales_order, 2)

		self.assertEqual(flt(return_note.net_total), -(2 * ITEM_RATE - 30))
		self.assertEqual(flt(return_note.grand_total), -(2 * ITEM_RATE - 30))
		self.assertEqual([tax for tax in return_note.taxes if flt(tax.tax_amount)], [])
		self.assertFalse(return_note.shipping_rule)
		for field in (*TRACKING, "custom_delivered_at"):
			with self.subTest(field):
				self.assertFalse(return_note.get(field))

	def test_a_partial_return_takes_its_share_of_the_order_discount(self):
		sales_order = make_discounted_order(30)
		deliver(sales_order)

		return_note = self.request_return(sales_order, 1)

		self.assertEqual(flt(return_note.discount_amount), -15)
		self.assertEqual(flt(return_note.net_total), -(ITEM_RATE - 15))
		self.assertEqual(flt(return_note.grand_total), -(ITEM_RATE - 15))

	def test_the_return_note_submits(self):
		sales_order = make_discounted_order(30)
		deliver(sales_order)

		return_note = self.request_return(sales_order, 2)
		return_note.submit()

		self.assertEqual(return_note.docstatus, 1)


class TestCodeDiscountReturnNotes(DiscountCodeTestCase):
	def setUp(self):
		super().setUp()
		self.addCleanup(frappe.db.rollback)
		self.addCleanup(frappe.clear_document_cache, "Stock Settings", "Stock Settings")
		frappe.db.set_single_value("Stock Settings", "allow_negative_stock", 1)
		frappe.clear_document_cache("Stock Settings", "Stock Settings")

	def test_a_code_order_discount_is_reversed_not_doubled(self):
		code = self.create_code(amount=13)
		sales_order = self.place_order(self.create_quotation({self.shirt: 1, self.cap: 1}, (code,)))
		sales_order.submit()
		net = SHIRT_RATE + CAP_RATE - 13
		self.assertEqual(flt(sales_order.net_total), net)
		delivery_note = make_delivery_note(sales_order.name)
		for row in delivery_note.items:
			row.allow_zero_valuation_rate = 1
		delivery_note.insert(ignore_permissions=True)
		delivery_note.submit()

		returned = {row.name: {"qty": row.qty, "reason": "Size"} for row in delivery_note.items}
		return_note = make_return_note(delivery_note, returned, sales_order.name)
		return_note.insert(ignore_permissions=True)

		self.assertEqual(flt(return_note.net_total), -net)
		self.assertEqual({row.custom_reason_for_return for row in return_note.items}, {"Size"})


class TestDiscountCaps(DiscountCodeTestCase):
	def test_a_code_never_takes_the_order_below_zero_on_top_of_an_erpnext_discount(self):
		code = self.create_code(amount=10)
		quotation = self.create_quotation({self.shirt: 1})
		quotation.apply_discount_on = "Net Total"
		quotation.discount_amount = SHIRT_RATE - 5
		quotation.custom_discount_codes = code
		quotation.save(ignore_permissions=True)

		self.assertEqual(flt(quotation.custom_code_order_discount), 5)
		self.assertEqual(flt(quotation.net_total), 0)


class TestFreeOrderCancellation(IntegrationTestCase):
	def setUp(self):
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(frappe.db.rollback)
		self.shopper = make_website_user()

	def test_a_shopper_cancels_a_fully_discounted_order(self):
		sales_order = make_discounted_order(2 * ITEM_RATE, shipping_and_cod=False)
		self.assertEqual(flt(sales_order.grand_total), 0)
		sales_order.db_set({"owner": self.shopper, "custom_ecommerce_payment_mode": ""})
		invoice(sales_order)
		frappe.set_user(self.shopper)

		cancel_shopper_order(sales_order.name)

		frappe.set_user("Administrator")
		self.assertEqual(frappe.db.get_value("Sales Order", sales_order.name, "docstatus"), 2)


class TestInvoiceLink(IntegrationTestCase):
	def setUp(self):
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(frappe.db.rollback)
		self.shopper = make_website_user()

	def test_the_invoice_link_skips_a_newer_credit_note(self):
		sales_order = make_test_sales_order()
		sales_order.db_set("owner", self.shopper)
		sales_invoice = invoice(sales_order)
		credit_note = make_sales_return(sales_invoice.name)
		credit_note.items[0].qty = -1
		credit_note.flags.ignore_permissions = True
		credit_note.insert()
		credit_note.submit()
		frappe.set_user(self.shopper)

		url = get_invoice_url(sales_order.name)

		self.assertIn(f"name={sales_invoice.name}&", url)
		self.assertNotIn(credit_note.name, url)
