import frappe

from commera.api.storefront import products as products_api
from commera.api.utils import notify_user_product
from commera.sdk import back_in_stock
from commera.tests.test_order_access import make_website_user
from commera.tests.test_product_details import ProductDetailPriceTestCase


class TestSdkBackInStock(ProductDetailPriceTestCase):
	def setUp(self):
		super().setUp()
		self.addCleanup(frappe.set_user, "Administrator")
		route = self.make_priced_variant("OOS", default_rate=40)
		self.product = frappe.db.get_value("Style Attribute Variant", {"route": route})
		self.item_code = frappe.db.get_value("Color Size Item", {"parent": self.product}, "item_code")
		self.shopper = make_website_user()

	def get_subscriptions(self, user=None):
		return frappe.get_all(
			"OOS Notify Subscription",
			filters={"user": user or self.shopper, "item": self.item_code},
			pluck="notified",
		)

	def test_a_shopper_subscribes_to_a_size_once(self):
		frappe.set_user(self.shopper)

		products_api.notify_when_in_stock(self.item_code)
		back_in_stock.notify_when_in_stock(self.item_code)

		self.assertEqual(self.get_subscriptions(), [0])

	def test_a_shopper_already_emailed_is_subscribed_again(self):
		frappe.set_user(self.shopper)
		back_in_stock.notify_when_in_stock(self.item_code)
		frappe.db.set_value("OOS Notify Subscription", {"user": self.shopper}, "notified", 1)

		back_in_stock.notify_when_in_stock(self.item_code)

		self.assertEqual(self.get_subscriptions(), [0])

	def test_the_legacy_endpoint_subscribes_a_shopper(self):
		frappe.set_user(self.shopper)

		notify_user_product(self.item_code)

		self.assertEqual(self.get_subscriptions(), [0])

	def test_a_guest_is_refused(self):
		frappe.set_user("Guest")

		with self.assertRaises(frappe.PermissionError):
			back_in_stock.notify_when_in_stock(self.item_code)

	def test_a_size_of_an_unpublished_or_unknown_product_is_refused(self):
		frappe.db.set_value("Style Attribute Variant", self.product, "is_published", 0)
		frappe.set_user(self.shopper)

		for item_code in (self.item_code, "ZZ-NO-SUCH-ITEM"):
			with self.subTest(item_code=item_code), self.assertRaises(frappe.DoesNotExistError):
				back_in_stock.notify_when_in_stock(item_code)
		self.assertEqual(self.get_subscriptions(), [])

	def test_another_shoppers_subscription_is_left_alone(self):
		other_shopper = make_website_user()
		frappe.set_user(other_shopper)
		back_in_stock.notify_when_in_stock(self.item_code)
		frappe.db.set_value("OOS Notify Subscription", {"user": other_shopper}, "notified", 1)

		frappe.set_user(self.shopper)
		back_in_stock.notify_when_in_stock(self.item_code)

		self.assertEqual(self.get_subscriptions(other_shopper), [1])
		self.assertEqual(self.get_subscriptions(), [0])
