# Cart and checkout edges: free-shipping thresholds, sales units, free items, merged carts, and pickup.

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from commera.api.storefront.browser_checkout import generate_quotation_for_cart, update_quotation_address
from commera.catalog.stock import get_available_stocks
from commera.checkout.delivery_settings import get_free_delivery
from commera.checkout.quotation import get_cart_quotation
from commera.checkout.stock import get_stock_shortfalls
from commera.commera.doctype.commera_cart import commera_cart
from commera.commera.doctype.commera_cart.commera_cart import (
	get_max_line_quantity,
	get_paid_items,
	merge_carts,
)
from commera.shipping.providers import use_providers
from commera.storefront.cache import bump_catalog_and_prices
from commera.tests import test_cart_checkout
from commera.tests.test_delivery_option_charges import make_service, make_store_rule, set_store_rule
from commera.tests.test_payment_hooks import patch_app_hooks

GIFT_WRAP = "Gift Wrap"
GIFT_WRAP_FEE = 25.0


def charge_gift_wrap(quotation):
	return [{"description": GIFT_WRAP, "amount": GIFT_WRAP_FEE}]


class CartTestCase(IntegrationTestCase):
	create_shopper = test_cart_checkout.TestCartCheckout.create_shopper
	create_item = test_cart_checkout.TestCartCheckout.create_item
	cart_line = test_cart_checkout.TestCartCheckout.cart_line
	address_payload = test_cart_checkout.TestCartCheckout.address_payload
	set_commera_settings = test_cart_checkout.TestCartCheckout.set_commera_settings
	set_store_pickup = test_cart_checkout.TestCartCheckout.set_store_pickup
	create_pickup_warehouse = test_cart_checkout.TestCartCheckout.create_pickup_warehouse
	create_shop_address = test_cart_checkout.TestCartCheckout.create_shop_address
	pickup_payload = test_cart_checkout.TestCartCheckout.pickup_payload

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		settings = frappe.get_cached_doc("Commera Settings")
		cls.default_price_list = settings.get_default_price_list()
		cls.sale_price_list = settings.get_sale_price_list()
		cls.warehouse = settings.ecommerce_warehouse

	def setUp(self):
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(set_store_rule, frappe.db.get_single_value("Commera Settings", "shipping_rule"))
		self.shopper = self.create_shopper()


class TestFreeDeliveryThreshold(CartTestCase):
	def setUp(self):
		super().setUp()
		from commera.shipping.pricing import get_enabled_services

		self.enterContext(use_providers({}))
		self.addCleanup(get_enabled_services.clear_cache)
		get_enabled_services.clear_cache()
		self.standard = make_service(f"_Test Standard {frappe.generate_hash(length=6)}")

	def bands(self, shipping_service=None):
		return [
			{"from_value": 0, "to_value": 79.99, "shipping_amount": 7, "shipping_service": shipping_service},
			{"from_value": 80, "to_value": 0, "free_shipping": 1, "shipping_service": shipping_service},
		]

	def test_a_delivery_options_free_band_sets_the_threshold(self):
		make_store_rule(self.bands(self.standard))

		free_delivery = get_free_delivery(frappe._dict(base_net_total=50, conversion_rate=1))

		self.assertEqual(free_delivery, {"free_delivery_above": 80, "free_delivery_shortfall": 30})

	def test_a_disabled_rule_offers_no_threshold(self):
		rule = make_store_rule(self.bands())
		rule.db_set("disabled", 1)
		frappe.clear_document_cache("Shipping Rule", rule.name)

		free_delivery = get_free_delivery(frappe._dict(base_net_total=50, conversion_rate=1))

		self.assertIsNone(free_delivery["free_delivery_above"])


class TestSalesUnitStock(CartTestCase):
	def make_boxed_item(self, stock_qty: float) -> str:
		if not frappe.db.exists("UOM", "Box"):
			frappe.get_doc({"doctype": "UOM", "uom_name": "Box"}).insert(ignore_permissions=True)
		item_code = self.create_item(sale_rate=None, stock_qty=stock_qty)
		item = frappe.get_doc("Item", item_code)
		item.sales_uom = "Box"
		item.append("uoms", {"uom": "Box", "conversion_factor": 12})
		item.save(ignore_permissions=True)
		return item_code

	def test_stock_short_of_one_box_sells_no_box(self):
		item_code = self.make_boxed_item(stock_qty=5)

		self.assertEqual(get_available_stocks([item_code], self.warehouse)[item_code]["stock_qty"], 0)
		self.assertTrue(get_stock_shortfalls([{"variant": {"item_code": item_code}, "qty": 1}]))

	def test_stock_counts_whole_boxes(self):
		item_code = self.make_boxed_item(stock_qty=30)

		self.assertEqual(get_available_stocks([item_code], self.warehouse)[item_code]["stock_qty"], 2)
		self.assertFalse(get_stock_shortfalls([{"variant": {"item_code": item_code}, "qty": 2}]))
		self.assertTrue(get_stock_shortfalls([{"variant": {"item_code": item_code}, "qty": 3}]))


class TestServerCartLimits(CartTestCase):
	def make_cart(self, lines: list[tuple[str, int]], **fields):
		cart = frappe.new_doc("Commera Cart")
		cart.update(fields)
		for item_code, qty in lines:
			cart.append("lines", {"item_code": item_code, "qty": qty, "selected": 1})
		return cart.insert(ignore_permissions=True)

	def test_a_free_item_from_an_erpnext_pricing_rule_does_not_break_the_priced_cart(self):
		item_code = self.create_item(sale_rate=test_cart_checkout.SALE_RATE)
		company = frappe.db.get_value("Warehouse", self.warehouse, "company")
		frappe.get_doc(
			{
				"doctype": "Pricing Rule",
				"title": f"ZZ Free Item {frappe.generate_hash(length=6)}",
				"apply_on": "Item Code",
				"items": [{"item_code": item_code}],
				"price_or_product_discount": "Product",
				"selling": 1,
				"company": company,
				"min_qty": 1,
				"same_item": 1,
				"free_qty": 1,
			}
		).insert(ignore_permissions=True)
		# The preview skips ERPNext's pricing while the cached flag says no rule exists.
		bump_catalog_and_prices()
		self.addCleanup(bump_catalog_and_prices)
		cart = self.make_cart([(item_code, 2)], user=self.shopper)

		preview = cart.get_quotation_preview()
		priced = cart.get_priced_cart()

		self.assertTrue(any(item.is_free_item for item in preview.items))
		self.assertEqual(len(get_paid_items(preview)), 1)
		self.assertEqual([(line["item_code"], line["qty"]) for line in priced["lines"]], [(item_code, 2)])

	def test_merging_a_guest_cart_keeps_the_line_and_quantity_limits(self):
		max_qty = get_max_line_quantity()
		first, second, third = (self.create_item(sale_rate=10, stock_qty=max_qty * 3) for _ in range(3))
		account_cart = self.make_cart([(first, max_qty - 1), (second, 1)], user=self.shopper)
		guest_cart = self.make_cart([(first, 5), (third, 1)], cart_key=frappe.generate_hash(length=24))

		with patch.object(commera_cart, "MAX_CART_LINES", 2):
			merge_carts(guest_cart, account_cart)

		merged = frappe.get_doc("Commera Cart", account_cart.name)
		self.assertEqual([(row.item_code, row.qty) for row in merged.lines], [(first, max_qty), (second, 1)])
		self.assertFalse(frappe.db.exists("Commera Cart", guest_cart.name))

	def test_duplicate_browser_cart_lines_cannot_exceed_the_item_quantity_limit(self):
		from commera.checkout.review import validate_cart
		from commera.tests.test_server_cart import list_item

		previous = frappe.db.get_single_value("Commera Settings", "max_cart_line_quantity")
		self.addCleanup(frappe.db.set_single_value, "Commera Settings", "max_cart_line_quantity", previous)
		self.addCleanup(frappe.clear_document_cache, "Commera Settings", "Commera Settings")
		frappe.db.set_single_value("Commera Settings", "max_cart_line_quantity", 2)
		frappe.clear_document_cache("Commera Settings", "Commera Settings")

		item_code = self.create_item(sale_rate=test_cart_checkout.SALE_RATE, stock_qty=10)
		list_item(item_code)
		frappe.set_user(self.shopper)
		with self.assertRaisesRegex(frappe.ValidationError, "at most 2"):
			generate_quotation_for_cart(
				{"items": [self.cart_line(item_code, 2), self.cart_line(item_code, 2)]}
			)

		quotation = generate_quotation_for_cart({"items": [self.cart_line(item_code, 2)]})
		quotation.append("items", {"item_code": item_code, "qty": 1, "warehouse": self.warehouse})
		with self.assertRaisesRegex(frappe.ValidationError, "at most 2"):
			validate_cart(quotation)

	def test_signed_in_browser_cart_refuses_unlisted_items(self):
		unlisted_item = self.create_item(sale_rate=test_cart_checkout.SALE_RATE, stock_qty=5, listed=False)
		frappe.set_user(self.shopper)

		with self.assertRaisesRegex(frappe.ValidationError, "not for sale"):
			generate_quotation_for_cart({"items": [self.cart_line(unlisted_item, 1)]})


class TestDeliveryToPickup(CartTestCase):
	def setUp(self):
		super().setUp()
		from commera.shipping.pricing import get_enabled_services

		self.enterContext(use_providers({}))
		self.addCleanup(get_enabled_services.clear_cache)
		self.item = self.create_item(sale_rate=test_cart_checkout.SALE_RATE, listed=True)
		self.set_commera_settings({"cod_enabled": 1, "cod_charge": 0})

	def test_switching_to_pickup_drops_the_shipping_rule_and_keeps_one_plugin_fee(self):
		patch_app_hooks(self, {"commera_hooks": {"cart_fees": [f"{__name__}.charge_gift_wrap"]}})
		rule = make_store_rule([{"from_value": 0, "to_value": 0, "shipping_amount": 15}])
		self.set_store_pickup(1)
		warehouse = self.create_pickup_warehouse()
		frappe.set_user(self.shopper)
		generate_quotation_for_cart({"items": [self.cart_line(self.item, 1)]})
		update_quotation_address(self.address_payload())
		self.assertEqual(get_cart_quotation().shipping_rule, rule.name)

		update_quotation_address(self.pickup_payload(warehouse))

		quotation = get_cart_quotation()
		self.assertFalse(quotation.shipping_rule)
		self.assertEqual(
			[row.tax_amount for row in quotation.taxes if row.commera_plugin_fee], [GIFT_WRAP_FEE]
		)
		self.assertEqual(quotation.grand_total, test_cart_checkout.SALE_RATE + GIFT_WRAP_FEE)
