import frappe
from erpnext.stock.doctype.stock_entry.stock_entry_utils import make_stock_entry
from frappe.tests import IntegrationTestCase
from frappe.utils.data import flt

from commera.api.admin.fulfilment import (
	add_to_package,
	fulfil_items,
	mark_package_fulfilled,
	mark_processing,
)
from commera.api.admin.orders import fulfil_order, get_order
from commera.tests.test_admin_orders import COMPANY, ITEM_GROUP, ITEM_RATE, make_test_sales_order


class TestShortStockShipping(IntegrationTestCase):
	def setUp(self):
		self.warehouse = frappe.db.get_value(
			"Warehouse", {"company": COMPANY, "is_group": 0, "warehouse_name": "Stores"}
		)
		self.addCleanup(frappe.clear_document_cache, "Stock Settings", "Stock Settings")
		self.allow_negative_stock(0)
		self.shirt = self.make_item("ZZ Linen Shirt", 1)
		self.cap = self.make_item("ZZ Wool Cap", 5)

	def allow_negative_stock(self, allowed: int):
		frappe.db.set_single_value("Stock Settings", "allow_negative_stock", allowed)
		frappe.clear_document_cache("Stock Settings", "Stock Settings")

	def make_item(self, item_name: str, on_hand: float = 0, **fields) -> str:
		item = frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": f"ZZ-SHORT-{frappe.generate_hash(length=8)}",
				"item_name": item_name,
				"item_group": ITEM_GROUP,
				"stock_uom": "Nos",
				"is_stock_item": 1,
				**fields,
			}
		).insert()
		if on_hand:
			self.receive(item.name, on_hand)
		return item.name

	def receive(self, item_code: str, quantity: float):
		make_stock_entry(item_code=item_code, qty=quantity, to_warehouse=self.warehouse, rate=10)

	def place_order(self, *lines):
		order = make_test_sales_order(order_type="Shopping Cart", submit=False)
		order.set("items", [])
		for item_code, quantity, *uom in lines:
			order.append(
				"items",
				{
					"item_code": item_code,
					"qty": quantity,
					"rate": ITEM_RATE,
					"warehouse": self.warehouse,
					"uom": uom[0] if uom else "Nos",
				},
			)
		order.save()
		order.submit()
		return order

	def get_state(self, order) -> tuple:
		detail = get_order(order.name)
		return (
			detail["state"],
			[(package["id"], package["status"]) for package in detail["packages"]],
			sum(line["qty"] for line in detail["unfulfilled_lines"]),
			[flt(self.on_hand(line.item_code)) for line in order.items],
		)

	def on_hand(self, item_code: str) -> float:
		return frappe.db.get_value("Bin", {"item_code": item_code, "warehouse": self.warehouse}, "actual_qty")

	def assert_refused(self, order, shortfalls: str, action, *arguments):
		before = self.get_state(order)
		frappe.db.savepoint("request")
		with self.assertRaises(frappe.ValidationError) as refusal:
			action(order.name, *arguments)
		frappe.db.rollback(save_point="request")
		self.assertEqual(
			str(refusal.exception),
			f"Not enough stock for these items. {shortfalls}. Add stock, or split the order and ship what you have.",
		)
		self.assertEqual(self.get_state(order), before)

	def test_one_short_product_stops_packing_and_shipping_the_order(self):
		order = self.place_order((self.shirt, 2), (self.cap, 2))
		for action in (mark_processing, fulfil_items, fulfil_order):
			with self.subTest(action=action.__name__):
				self.assert_refused(order, "ZZ Linen Shirt: 2 needed, 1 available", action)

	def test_every_short_product_is_named(self):
		order = self.place_order((self.shirt, 2), (self.cap, 7))
		self.assert_refused(
			order,
			"ZZ Linen Shirt: 2 needed, 1 available; ZZ Wool Cap: 7 needed, 5 available",
			mark_processing,
		)

	def test_a_packed_order_stays_packed_when_its_stock_is_gone(self):
		order = self.place_order((self.shirt, 1))
		package = mark_processing(order.name)["delivery_note"]
		make_stock_entry(item_code=self.shirt, qty=1, from_warehouse=self.warehouse)

		self.assert_refused(order, "ZZ Linen Shirt: 1 needed, 0 available", mark_package_fulfilled, package)

		self.receive(self.shirt, 1)
		mark_package_fulfilled(order.name, package)
		self.assertEqual(frappe.db.get_value("Delivery Note", package, "docstatus"), 1)
		self.assertEqual(self.on_hand(self.shirt), 0)

	def test_the_part_in_stock_ships_and_the_rest_waits(self):
		order = self.place_order((self.shirt, 2), (self.cap, 1))
		shirt_line, cap_line = order.items
		fulfil_items(
			order.name, [{"so_detail": shirt_line.name, "qty": 1}, {"so_detail": cap_line.name, "qty": 1}]
		)

		self.assert_refused(order, "ZZ Linen Shirt: 1 needed, 0 available", mark_processing)

		self.receive(self.shirt, 1)
		fulfil_items(order.name)
		self.assertEqual(frappe.db.get_value("Sales Order", order.name, "per_delivered"), 100)

	def test_adding_a_short_product_leaves_the_package_as_it_was(self):
		order = self.place_order((self.shirt, 2), (self.cap, 1))
		shirt_line, cap_line = order.items
		package = mark_processing(order.name, [{"so_detail": cap_line.name, "qty": 1}])["delivery_note"]

		self.assert_refused(
			order,
			"ZZ Linen Shirt: 2 needed, 1 available",
			add_to_package,
			package,
			[{"so_detail": shirt_line.name, "qty": 2}],
		)

	def test_the_last_unit_ships_even_when_two_orders_want_it(self):
		first_order = self.place_order((self.shirt, 1))
		second_order = self.place_order((self.shirt, 1))

		fulfil_items(second_order.name)

		self.assert_refused(first_order, "ZZ Linen Shirt: 1 needed, 0 available", fulfil_items)

	def test_a_store_or_item_that_allows_negative_stock_ships_anyway(self):
		preorder = self.make_item("ZZ Preorder Shirt", allow_negative_stock=1, valuation_rate=10)
		fulfil_items(self.place_order((preorder, 2)).name)
		self.assertEqual(self.on_hand(preorder), -2)

		self.allow_negative_stock(1)
		order = self.place_order((self.shirt, 2))
		mark_package_fulfilled(order.name, mark_processing(order.name)["delivery_note"])
		self.assertEqual(self.on_hand(self.shirt), -1)

	def test_a_bundle_names_the_part_that_is_short(self):
		bundle = self.make_item("ZZ Gift Set", is_stock_item=0)
		product_bundle = frappe.get_doc(
			{
				"doctype": "Product Bundle",
				"new_item_code": bundle,
				"items": [{"item_code": self.shirt, "qty": 1}, {"item_code": self.cap, "qty": 2}],
			}
		).insert()
		if product_bundle.meta.is_submittable:
			product_bundle.submit()
		order = self.place_order((bundle, 2), (self.cap, 2))

		self.assert_refused(
			order,
			"ZZ Wool Cap: 6 needed, 5 available; ZZ Linen Shirt: 2 needed, 1 available",
			mark_processing,
		)

		self.receive(self.shirt, 1)
		self.receive(self.cap, 1)
		fulfil_items(order.name)
		self.assertEqual((self.on_hand(self.shirt), self.on_hand(self.cap)), (0, 0))

	def test_a_box_is_counted_in_boxes(self):
		boxed = self.make_item(
			"ZZ Boxed Socks",
			11,
			uoms=[{"uom": "Nos", "conversion_factor": 1}, {"uom": "Box", "conversion_factor": 12}],
		)
		order = self.place_order((boxed, 1, "Box"))
		self.assert_refused(order, "ZZ Boxed Socks: 1 needed, 0 available", fulfil_items)
