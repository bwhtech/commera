# Copyright (c) 2026, company@bwhstudios.com and Contributors

import frappe
from frappe.tests import IntegrationTestCase

from commera.api.admin.customer_products import TOP_PRODUCT_LIMIT
from commera.api.admin.customers import get_customer
from commera.orders.refunds import make_refund_payment_entry
from commera.tests.test_admin_customers import (
	GATEWAY,
	ITEM_RATE,
	ensure_gateway,
	make_customer,
	make_item,
	make_webshop_order,
	pay_for,
)


class TestMostBought(IntegrationTestCase):
	"""Most bought counts what the customer paid for and kept, one row per product."""

	def setUp(self):
		self.addCleanup(frappe.db.rollback)
		ensure_gateway()
		self.customer = make_customer()
		self.item_code = make_item()

	def pay(self, item_code, qty=1, payment_mode=None):
		return pay_for(
			make_webshop_order(self.customer, item_code, qty=qty, submit=True, payment_mode=payment_mode)
		)

	def test_products_are_ranked_by_units_and_capped(self):
		item_codes = [make_item(image="/files/zz-profile.png") for _ in range(TOP_PRODUCT_LIMIT + 1)]
		for index, item_code in enumerate(item_codes):
			self.pay(item_code, qty=len(item_codes) - index)

		profile = get_customer(self.customer)
		top_products = profile["top_products"]

		self.assertEqual([row["product"] for row in top_products], item_codes[:TOP_PRODUCT_LIMIT])
		self.assertEqual([row["units"] for row in top_products], [6.0, 5.0, 4.0, 3.0, 2.0])
		self.assertAlmostEqual(top_products[0]["spend"], ITEM_RATE * 6)
		self.assertEqual(top_products[0]["image"], "/files/zz-profile.png")
		self.assertEqual(top_products[0]["name"], frappe.db.get_value("Item", item_codes[0], "item_name"))
		self.assertEqual(profile["units"], 21)
		self.assertEqual(profile["product_count"], TOP_PRODUCT_LIMIT + 1)

	def test_unpaid_and_refunded_orders_are_left_out(self):
		make_webshop_order(self.customer, self.item_code, qty=4, payment_mode="COD")
		make_refund_payment_entry(self.pay(self.item_code, qty=3).name)
		self.pay(self.item_code, qty=2)

		profile = get_customer(self.customer)

		self.assertEqual(profile["units"], 2)
		self.assertEqual(profile["top_products"][0]["units"], 2)

	def test_returned_units_are_left_out(self):
		order = self.pay(self.item_code, qty=3)
		frappe.db.set_value("Sales Order Item", order.items[0].name, "returned_qty", 1)
		self.pay(make_item(), qty=2).items[0].db_set("returned_qty", 2)

		profile = get_customer(self.customer)

		self.assertEqual(profile["units"], 2)
		self.assertEqual([row["product"] for row in profile["top_products"]], [self.item_code])
		self.assertAlmostEqual(profile["top_products"][0]["spend"], ITEM_RATE * 2)

	def test_sizes_of_one_product_share_its_row(self):
		template = make_item()
		frappe.db.set_value("Item", template, "has_variants", 1)
		small, medium = self.make_variant(template, "S"), self.make_variant(template, "M")
		self.pay(small)
		self.pay(medium, qty=2)

		top_products = get_customer(self.customer)["top_products"]

		self.assertEqual(len(top_products), 1)
		self.assertEqual(top_products[0]["product"], template)
		self.assertEqual(top_products[0]["units"], 3)
		self.assertEqual(top_products[0]["variants"], ["Red · M", "Red · S"])

	def test_spend_carries_the_order_discount(self):
		order = make_webshop_order(self.customer, self.item_code, qty=2)
		order.apply_discount_on = "Net Total"
		order.discount_amount = ITEM_RATE / 2
		order.save()
		order.submit()
		pay_for(order)

		self.assertAlmostEqual(get_customer(self.customer)["top_products"][0]["spend"], ITEM_RATE * 1.5)

	def test_usually_pays_by_reads_paid_orders_only(self):
		for _ in range(2):
			make_webshop_order(self.customer, self.item_code, payment_mode="COD")
		self.assertIsNone(get_customer(self.customer)["payment_mode"])

		self.pay(self.item_code)
		self.assertEqual(get_customer(self.customer)["payment_mode"], GATEWAY)

	def make_variant(self, template, size):
		variant = make_item()
		frappe.db.set_value("Item", variant, "variant_of", template)
		for index, value in enumerate(("Red", size), start=1):
			frappe.get_doc(
				{
					"doctype": "Item Variant Attribute",
					"parent": variant,
					"parenttype": "Item",
					"parentfield": "attributes",
					"attribute": f"ZZ Attribute {index}",
					"attribute_value": value,
					"idx": index,
				}
			).db_insert()
		return variant
