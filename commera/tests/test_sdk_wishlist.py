from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from commera.api.storefront import wishlist as wishlist_api
from commera.sdk import wishlist
from commera.sdk.types import Wishlist
from commera.tests import get_test_configurator
from commera.tests.test_order_access import make_website_user
from commera.tests.test_product_details import ProductDetailPriceTestCase


class TestSdkWishlist(ProductDetailPriceTestCase):
	def setUp(self):
		super().setUp()
		self.addCleanup(frappe.set_user, "Administrator")
		self.route = self.make_priced_variant("WISH", default_rate=40)
		self.product = frappe.db.get_value("Style Attribute Variant", {"route": self.route})
		self.shopper = make_website_user()

	def test_a_shopper_adds_and_removes_a_product(self):
		frappe.set_user(self.shopper)

		added = wishlist.add_to_wishlist(self.product)
		removed = wishlist.remove_from_wishlist(self.product)

		self.assertEqual(set(added), Wishlist.__required_keys__)
		self.assertEqual([card["handle"] for card in added["products"]], [self.route])
		self.assertEqual(added["count"], 1)
		self.assertEqual(removed, {"products": [], "count": 0})

	def test_a_product_is_added_by_its_handle_and_kept_once(self):
		frappe.set_user(self.shopper)

		wishlist.add_to_wishlist(self.route)
		result = wishlist_api.add_to_wishlist(self.product)

		self.assertEqual(result["count"], 1)
		self.assertEqual(frappe.db.count("Commera Wishlist Item", {"user": self.shopper}), 1)

	def test_a_second_tap_racing_the_first_saves_no_duplicate(self):
		frappe.set_user(self.shopper)
		wishlist.add_to_wishlist(self.product)
		frappe.clear_messages()

		with patch("commera.sdk.wishlist.frappe.db.exists", return_value=None):
			result = wishlist.add_to_wishlist(self.product)

		self.assertEqual(result["count"], 1)
		self.assertEqual(frappe.db.count("Commera Wishlist Item", {"user": self.shopper}), 1)
		self.assertEqual(frappe.get_message_log(), [])

	def test_an_unpublished_product_is_refused(self):
		frappe.db.set_value("Style Attribute Variant", self.product, "is_published", 0)
		frappe.set_user(self.shopper)

		with self.assertRaises(frappe.DoesNotExistError):
			wishlist.add_to_wishlist(self.product)

	def test_a_product_unpublished_later_drops_out(self):
		frappe.set_user(self.shopper)
		wishlist.add_to_wishlist(self.product)
		frappe.db.set_value("Style Attribute Variant", self.product, "is_published", 0)

		self.assertEqual(wishlist.get_wishlist(), {"products": [], "count": 0})

	def test_an_empty_wishlist_lists_no_products(self):
		frappe.set_user(self.shopper)

		self.assertEqual(wishlist_api.get_wishlist(), {"products": [], "count": 0})

	def test_a_guest_is_refused(self):
		frappe.set_user("Guest")

		for call in (wishlist.get_wishlist, lambda: wishlist.add_to_wishlist(self.product)):
			with self.subTest(call=call), self.assertRaises(frappe.PermissionError):
				call()

	def test_a_shopper_never_sees_or_removes_another_shoppers_wishlist(self):
		frappe.set_user(self.shopper)
		wishlist.add_to_wishlist(self.product)
		frappe.set_user("Administrator")
		other_shopper = make_website_user()
		frappe.set_user(other_shopper)

		self.assertEqual(wishlist.get_wishlist()["count"], 0)
		wishlist.remove_from_wishlist(self.product)

		self.assertTrue(frappe.db.exists("Commera Wishlist Item", {"user": self.shopper}))


class TestSdkWishlistConcurrency(IntegrationTestCase):
	def setUp(self):
		self.addCleanup(frappe.set_user, "Administrator")

	def test_a_concurrent_add_from_another_request_returns_the_saved_product(self):
		from commera.tests.test_discount_codes import run_in_another_request

		suffix = frappe.generate_hash(length=8).upper()
		item_group = frappe.get_doc(
			{
				"doctype": "Item Group",
				"item_group_name": f"Wish Group {suffix}",
				"parent_item_group": "All Item Groups",
				"is_group": 0,
				"custom_displayname": f"Wish Group {suffix}",
			}
		).insert()
		configurator = get_test_configurator()
		item = frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": f"WISH-RACE-{suffix}",
				"item_name": f"WISH-RACE-{suffix}",
				"item_group": item_group.name,
				"stock_uom": "Nos",
				"is_stock_item": 1,
			}
		).insert()
		route = f"wish-race-{suffix.lower()}"
		variant = frappe.get_doc(
			{
				"doctype": "Style Attribute Variant",
				"configurator": configurator,
				"item_style": item.name,
				"item_group": item_group.name,
				"attribute_value": f"Val {suffix}",
				"display_name": f"Display {route}",
				"route": route,
				"sizes": [{"size": "M", "item_code": item.name}],
				"is_published": 1,
			}
		).insert(ignore_permissions=True)
		shopper = make_website_user()

		# Commit minimal fixtures so another connection can race on the same wishlist row.
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		self.addCleanup(
			self.cleanup_committed,
			shopper=shopper,
			variant=variant.name,
			item=item.name,
			item_group=item_group.name,
		)
		frappe.set_user(shopper)
		self.assertEqual(wishlist.get_wishlist()["count"], 0)
		frappe.local.message_log.append({"message": "keep-existing-message"})
		# An earlier write and commit hook in the caller's transaction must survive the race.
		frappe.db.set_value("User", shopper, "bio", "earlier-write", update_modified=False)
		committed = []
		frappe.db.after_commit.add(lambda: committed.append(True))

		def add_in_other_request():
			frappe.set_user(shopper)
			wishlist.add_to_wishlist(variant.name)

		run_in_another_request(add_in_other_request)

		result = wishlist.add_to_wishlist(variant.name)

		self.assertEqual(result["count"], 1)
		self.assertEqual([card["handle"] for card in result["products"]], [route])
		self.assertEqual(len(frappe.get_message_log()), 1)
		self.assertEqual(frappe.db.get_value("User", shopper, "bio"), "earlier-write")
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		self.assertEqual(committed, [True])

	def cleanup_committed(self, *, shopper, variant, item, item_group):
		frappe.db.rollback()
		frappe.set_user("Administrator")
		frappe.db.delete("Commera Wishlist Item", {"user": shopper})
		frappe.delete_doc("Style Attribute Variant", variant, force=True, ignore_permissions=True)
		frappe.delete_doc("Item", item, force=True, ignore_permissions=True)
		frappe.delete_doc("Item Group", item_group, force=True, ignore_permissions=True)
		for contact in frappe.get_all("Contact", filters={"user": shopper}, pluck="name"):
			frappe.delete_doc("Contact", contact, force=True, ignore_permissions=True)
		frappe.delete_doc("User", shopper, force=True, ignore_permissions=True)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
