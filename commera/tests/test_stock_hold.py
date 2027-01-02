import threading

import frappe
from frappe.tests import IntegrationTestCase

from commera.api.admin.inventory import get_inventory
from commera.api.admin.orders import confirm_order
from commera.api.storefront.browser_checkout import (
	confirm_payment,
	generate_quotation_for_cart,
	initiate_checkout_with_mode,
	update_quotation_address,
)
from commera.catalog.listing import get_size_stock
from commera.catalog.stock import get_available_stock, get_available_stocks, get_held_qtys
from commera.checkout.cod import COD_PAYMENT_MODE
from commera.checkout.quotation import get_cart_quotation
from commera.checkout.stock import hold_order_stock
from commera.commera.report.items_without_stock.items_without_stock import get_data
from commera.tests import test_cart_checkout
from commera.tests.test_admin_orders import ensure_fiscal_year
from commera.tests.test_server_cart import list_item


class TestStockHold(IntegrationTestCase):
	create_shopper = test_cart_checkout.TestCartCheckout.create_shopper
	create_item = test_cart_checkout.TestCartCheckout.create_item
	cart_line = test_cart_checkout.TestCartCheckout.cart_line
	address_payload = test_cart_checkout.TestCartCheckout.address_payload

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		commera_settings = frappe.get_cached_doc("Commera Settings")
		cls.default_price_list = commera_settings.get_default_price_list()
		cls.sale_price_list = commera_settings.get_sale_price_list()
		cls.warehouse = commera_settings.ecommerce_warehouse

	def setUp(self):
		self.addCleanup(frappe.set_user, "Administrator")
		ensure_fiscal_year()
		self.item = self.create_item(sale_rate=None, stock_qty=1, listed=True)

	def reach_payment(self, *lines) -> tuple[str, str]:
		self.shopper = self.create_shopper()
		frappe.set_user(self.shopper)
		generate_quotation_for_cart({"items": [self.cart_line(*line) for line in lines]})
		update_quotation_address(self.address_payload())
		initiate_checkout_with_mode(COD_PAYMENT_MODE)
		quotation_name = get_cart_quotation().name
		frappe.set_user("Administrator")
		return self.shopper, quotation_name

	def pay_cash_on_delivery(self, shopper: str, quotation_name: str) -> str:
		frappe.set_user(shopper)
		order_name = confirm_payment(quotation_name, payment_mode=COD_PAYMENT_MODE)["order_name"]
		frappe.set_user("Administrator")
		return order_name

	def place(self, *lines) -> str:
		return self.pay_cash_on_delivery(*self.reach_payment(*lines))

	def available(self, item_code: str | None = None) -> float:
		return get_available_stock(item_code or self.item, self.warehouse)["stock_qty"]

	def set_on_hand(self, item_code: str, quantity: float):
		frappe.db.set_value(
			"Bin", {"item_code": item_code, "warehouse": self.warehouse}, "actual_qty", quantity
		)

	def reserved(self) -> float:
		return frappe.db.get_value(
			"Bin", {"item_code": self.item, "warehouse": self.warehouse}, "reserved_qty"
		)

	def test_a_placed_order_holds_the_last_unit_from_the_next_shopper(self):
		self.place((self.item, 1))

		self.assertEqual(
			get_available_stock(self.item, self.warehouse), {"stock_qty": 0, "in_stock": 0, "unlimited": 0}
		)
		with self.assertRaisesRegex(frappe.ValidationError, "out of stock"):
			self.reach_payment((self.item, 1))

	def test_a_shopper_already_at_payment_is_refused_once_the_unit_is_held(self):
		late_shopper = self.reach_payment((self.item, 1))
		self.place((self.item, 1))

		with self.assertRaisesRegex(frappe.ValidationError, "out of stock"):
			self.pay_cash_on_delivery(*late_shopper)

	def test_a_late_shopper_reads_the_product_and_nothing_about_the_order_holding_it(self):
		frappe.db.set_value("Item", self.item, "item_name", self.item)
		list_item(self.item)
		late_shopper = self.reach_payment((self.item, 1))
		order = frappe.get_doc("Sales Order", self.place((self.item, 1)))

		for refused_action in (
			lambda: self.pay_cash_on_delivery(*late_shopper),
			lambda: hold_order_stock(order),
		):
			self.set_on_hand(self.item, 0)
			with self.assertRaises(frappe.ValidationError) as refusal:
				refused_action()
			message = str(refusal.exception)
			self.assertIn("ZZ Cart Variant - S - Requested: 1, In Stock: 0", message)
			for private in (self.item, self.shopper, order.name, order.customer):
				self.assertNotIn(private, message)

	def test_confirming_hands_the_hold_to_the_erpnext_reservation(self):
		self.set_on_hand(self.item, 3)
		order_name = self.place((self.item, 2))
		self.assertEqual((self.available(), self.reserved()), (1, 0))

		confirm_order(order_name)

		self.assertEqual((self.available(), self.reserved()), (1, 2))
		frappe.get_doc("Sales Order", order_name).cancel()
		self.assertEqual((self.available(), self.reserved()), (3, 0))

	def test_deleting_or_discarding_an_unconfirmed_order_frees_its_stock(self):
		frappe.delete_doc("Sales Order", self.place((self.item, 1)))
		self.assertEqual(self.available(), 1)

		order_name = self.place((self.item, 1))
		self.assertEqual(self.available(), 0)
		frappe.get_doc("Sales Order", order_name).discard()
		self.assertEqual(self.available(), 1)

	def test_the_cached_flag_follows_an_order_placed_and_deleted(self):
		frappe.flags.enable_storefront_cache_in_test = True
		self.addCleanup(frappe.flags.pop, "enable_storefront_cache_in_test", None)
		self.assertEqual(self.available(), 1)

		order_name = self.place((self.item, 1))
		self.assertEqual(self.available(), 0)
		frappe.delete_doc("Sales Order", order_name)
		self.assertEqual(self.available(), 1)

	def test_confirm_is_refused_in_plain_words_when_the_stock_is_gone(self):
		order_name = self.place((self.item, 1))
		self.set_on_hand(self.item, 0)

		with self.assertRaisesRegex(
			frappe.ValidationError,
			"Not enough stock to confirm this order.*ZZ Cart Item: 1 needed, 0 available",
		):
			confirm_order(order_name)
		self.assertEqual(frappe.db.get_value("Sales Order", order_name, "docstatus"), 0)

		self.set_on_hand(self.item, 1)
		confirm_order(order_name)
		self.assertEqual(frappe.db.get_value("Sales Order", order_name, "docstatus"), 1)

	def test_confirm_adds_up_lines_of_the_same_item(self):
		self.set_on_hand(self.item, 2)
		order_name = self.place((self.item, 2))
		order = frappe.get_doc("Sales Order", order_name)
		order.items[0].qty = 1
		order.append("items", {"item_code": self.item, "qty": 1, "rate": 1, "warehouse": self.warehouse})
		order.save()
		self.assertEqual(self.available(), 0)
		self.set_on_hand(self.item, 1)

		with self.assertRaisesRegex(frappe.ValidationError, "2 needed, 1 available"):
			confirm_order(order_name)

	def test_drafts_made_in_erpnext_carts_and_copies_hold_nothing(self):
		self.set_on_hand(self.item, 5)
		self.reach_payment((self.item, 1))
		self.assertEqual(self.available(), 5)

		order = frappe.get_doc("Sales Order", self.place((self.item, 1)))
		self.assertEqual(self.available(), 4)
		frappe.copy_doc(order, ignore_no_copy=False).insert()
		self.assertEqual(self.available(), 4)

	def test_a_box_holds_its_stock_units(self):
		boxed = self.create_item(
			sale_rate=None,
			stock_qty=30,
			listed=True,
			uoms=[{"uom": "Nos", "conversion_factor": 1}, {"uom": "Box", "conversion_factor": 12}],
			sales_uom="Box",
		)
		self.assertEqual(self.available(boxed), 2)

		order_name = self.place((boxed, 1))

		self.assertEqual(frappe.db.get_value("Sales Order Item", {"parent": order_name}, "stock_qty"), 12)
		self.assertEqual(get_held_qtys([boxed], self.warehouse), {boxed: 12})
		self.assertEqual(self.available(boxed), 1)
		self.set_on_hand(boxed, 11)
		with self.assertRaisesRegex(frappe.ValidationError, "1 needed, 0 available"):
			confirm_order(order_name)

	def test_only_the_line_warehouse_is_held(self):
		other_warehouse = frappe.get_doc(
			{
				"doctype": "Warehouse",
				"warehouse_name": f"ZZ {frappe.generate_hash(length=6)}",
				"company": frappe.get_cached_value("Warehouse", self.warehouse, "company"),
			}
		).insert()
		order = frappe.get_doc("Sales Order", self.place((self.item, 1)))
		order.items[0].warehouse = other_warehouse.name
		order.save()

		self.assertEqual(self.available(), 1)
		self.assertEqual(get_available_stock(self.item, other_warehouse.name)["stock_qty"], -1)

	def test_an_item_without_stock_keeping_is_never_held_back(self):
		service = self.create_item(sale_rate=None, stock_qty=0, listed=True, is_stock_item=0)
		order_name = self.place((service, 3))
		self.assertEqual(get_available_stock(service, self.warehouse)["in_stock"], 1)

		confirm_order(order_name)

		self.assertEqual(frappe.db.get_value("Sales Order", order_name, "docstatus"), 1)

	def test_the_stock_page_and_product_page_count_the_hold_as_committed(self):
		list_item(self.item)
		self.set_on_hand(self.item, 3)
		order_name = self.place((self.item, 2))

		for step in ("placed", "confirmed"):
			with self.subTest(step=step):
				row = get_inventory(search=self.item)["rows"][0]
				self.assertEqual((row["stock"], row["committed"]), (3, 2))
				self.assertEqual(self.available(), 1)
				self.assertEqual(get_size_stock([self.item])[self.item], {"stock": 3, "committed": 2})
				self.assertEqual(
					get_inventory(search=self.item, conditions=[["available", "=", 1]])["total"], 1
				)
			if step == "placed":
				confirm_order(order_name)

	def test_the_items_without_stock_report_counts_a_held_unit_as_gone(self):
		list_item(self.item)
		self.assertNotIn(self.item, [row.item_style for row in get_data()])

		self.place((self.item, 1))

		row = next(row for row in get_data() if row.item_style == self.item)
		self.assertEqual((row.available_qty, row.published_but_no_stock), (0, 1))

	def test_a_grid_reads_every_hold_in_one_query(self):
		second_item = self.create_item(sale_rate=None, stock_qty=4, listed=True)
		self.place((self.item, 1), (second_item, 1))
		get_available_stocks([self.item], self.warehouse)

		with self.assertQueryCount(6):
			stocks = get_available_stocks([self.item, second_item], self.warehouse)

		self.assertEqual([stock["stock_qty"] for stock in stocks.values()], [0, 3])

	def test_a_gateway_payment_holds_the_last_unit_from_a_second_shopper(self):
		from unittest.mock import patch

		from bwh_payments_core.connectors.stripe.stub import StubStripeClient

		from commera.commera_payment_gateways.doctype.gateway_payment_request.test_gateway_payment_request import (
			GATEWAY,
			configure_stripe_gateway,
		)

		configure_stripe_gateway()
		first_shopper = self.create_shopper()
		second_shopper = self.create_shopper()
		with patch(
			"bwh_payments_core.connectors.stripe.gateway.StripeGateway.get_client",
			return_value=StubStripeClient(),
		):
			self.shopper = first_shopper
			frappe.set_user(first_shopper)
			generate_quotation_for_cart({"items": [self.cart_line(self.item, 1)]})
			update_quotation_address(self.address_payload())
			first_cart = get_cart_quotation().name

			self.shopper = second_shopper
			frappe.set_user(second_shopper)
			generate_quotation_for_cart({"items": [self.cart_line(self.item, 1)]})
			update_quotation_address(self.address_payload())

			frappe.set_user(first_shopper)
			with patch.object(frappe.db, "commit"):
				initiate_checkout_with_mode(GATEWAY)

			frappe.set_user("Administrator")
			self.assertEqual(self.available(), 0)

			# The second shopper cannot start a gateway payment for the held unit.
			frappe.set_user(second_shopper)
			with (
				patch.object(frappe.db, "commit"),
				self.assertRaisesRegex(frappe.ValidationError, "out of stock"),
			):
				initiate_checkout_with_mode(GATEWAY)

			# The first shopper can start their own payment again without colliding with their own hold.
			frappe.set_user(first_shopper)
			with patch.object(frappe.db, "commit"):
				initiate_checkout_with_mode(GATEWAY)

			# Closing the payment unpaid frees the held unit for the second shopper.
			frappe.set_user("Administrator")
			payment_request = frappe.get_last_doc(
				"Gateway Payment Request", {"ref_docname": first_cart, "status": "Pending"}
			)
			payment_request.status = "Cancelled"
			payment_request.save(ignore_permissions=True)
			self.assertEqual(self.available(), 1)

			frappe.set_user(second_shopper)
			with patch.object(frappe.db, "commit"):
				initiate_checkout_with_mode(GATEWAY)
			frappe.set_user("Administrator")
			self.assertEqual(self.available(), 0)

			# Paying the second request consumes its hold and transfers the reservation to ERPNext.
			second_request = frappe.get_last_doc("Gateway Payment Request", {"status": "Pending"})
			company = frappe.get_cached_doc("Commera Settings").company
			account = frappe.db.get_value(
				"Account",
				{"company": company, "account_type": ("in", ["Bank", "Cash"]), "is_group": 0},
				"name",
			)
			if not frappe.db.exists("Mode of Payment", GATEWAY):
				frappe.get_doc(
					{
						"doctype": "Mode of Payment",
						"mode_of_payment": GATEWAY,
						"type": "Bank",
						"accounts": [{"company": company, "default_account": account}],
					}
				).insert(ignore_permissions=True)
			second_request.status = "Paid"
			second_request.save(ignore_permissions=True)
			second_request.reload()
			self.assertEqual(second_request.ref_doctype, "Sales Order")
			self.assertEqual(frappe.db.count("Commera Stock Hold", {"item_code": self.item}), 0)
			self.assertEqual((self.available(), self.reserved()), (0, 1))

	def test_two_shoppers_paying_at_the_same_moment_cannot_both_get_the_last_unit(self):
		checkouts = [self.reach_payment((self.item, 1)) for _shopper in range(2)]
		self.addCleanup(self.delete_committed_run, checkouts)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit

		placed, refused = self.pay_in_parallel(checkouts)

		self.assertEqual((len(placed), len(refused)), (1, 1), refused)
		self.assertRegex(str(refused[0]), "out of stock")
		frappe.db.rollback()
		self.assertEqual(self.available(), 0)

	def test_shoppers_paying_together_all_get_an_order_when_there_is_enough(self):
		self.set_on_hand(self.item, 2)
		checkouts = [self.reach_payment((self.item, 1)) for _shopper in range(2)]
		self.addCleanup(self.delete_committed_run, checkouts)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit

		placed, refused = self.pay_in_parallel(checkouts)

		self.assertEqual((len(placed), refused), (2, []))
		frappe.db.rollback()
		self.assertEqual(self.available(), 0)

	def pay_in_parallel(self, checkouts: list[tuple[str, str]]) -> tuple[list, list]:
		site, sites_path = frappe.local.site, frappe.local.sites_path
		barrier = threading.Barrier(len(checkouts))
		placed, refused = [], []

		def pay(shopper, quotation_name):
			frappe.init(site, sites_path=sites_path)
			frappe.connect()
			frappe.flags.mute_emails = True
			try:
				frappe.set_user(shopper)
				frappe.db.get_value("Quotation", quotation_name, "docstatus")
				barrier.wait(timeout=15)
				order = confirm_payment(quotation_name, payment_mode=COD_PAYMENT_MODE)
				frappe.db.commit()  # nosemgrep: frappe-manual-commit
				placed.append(order["order_name"])
			except Exception as error:
				frappe.db.rollback()
				refused.append(error)
			finally:
				frappe.destroy()

		threads = [threading.Thread(target=pay, args=checkout) for checkout in checkouts]
		for thread in threads:
			thread.start()
		for thread in threads:
			thread.join(timeout=60)
		return placed, refused

	def delete_committed_run(self, checkouts: list[tuple[str, str]]):
		frappe.db.rollback()
		frappe.set_user("Administrator")
		for shopper, quotation_name in checkouts:
			order_names = set(
				frappe.get_all("Sales Order Item", {"prevdoc_docname": quotation_name}, pluck="parent")
			)
			for order_name in order_names:
				frappe.delete_doc("Sales Order", order_name, force=True)
			customer = frappe.db.get_value("Quotation", quotation_name, "party_name")
			quotation = frappe.get_doc("Quotation", quotation_name)
			if quotation.docstatus == 1:
				quotation.cancel()
			frappe.delete_doc("Quotation", quotation_name, force=True)
			frappe.delete_doc("Customer", customer, force=True, ignore_missing=True)
			references = ["in", [*order_names, quotation_name]]
			events = frappe.get_all("Commera Event", {"reference_name": references}, pluck="name")
			frappe.db.delete("Commera Event Delivery", {"parent": ["in", events or [""]]})
			frappe.db.delete("Commera Event", {"name": ["in", events or [""]]})
			emails = frappe.get_all("Email Queue", {"reference_name": references}, pluck="name")
			frappe.db.delete("Email Queue Recipient", {"parent": ["in", emails or [""]]})
			frappe.db.delete("Email Queue", {"name": ["in", emails or [""]]})
			frappe.db.delete("Notification Log", {"document_name": references})
			frappe.db.delete("Commera Abandoned Checkout", {"user": shopper})
			frappe.db.delete("Storefront Analytics Event", {"visitor_user": shopper})
			frappe.delete_doc("User", shopper, force=True)
		variant_parents = frappe.get_all("Color Size Item", {"item_code": self.item}, pluck="parent")
		frappe.db.delete("Color Size Item", {"item_code": self.item})
		if variant_parents:
			frappe.db.delete("Style Attribute Variant", {"name": ["in", variant_parents]})
		frappe.db.delete("Style Attribute Variant", {"item_style": self.item})
		frappe.db.delete("Commera Stock Hold", {"item_code": self.item})
		frappe.db.delete("Bin", {"item_code": self.item})
		frappe.db.delete("Item Price", {"item_code": self.item})
		frappe.delete_doc("Item", self.item, force=True)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
