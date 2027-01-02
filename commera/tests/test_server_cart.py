import re
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import frappe
from frappe.auth import CookieManager
from frappe.tests import IntegrationTestCase
from frappe.utils.data import add_days, now_datetime
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request

from commera.api.storefront.browser_cart import (
	apply_discount_code,
	get_server_cart,
	remove_discount_code,
	sync_server_cart,
)
from commera.api.storefront.browser_checkout import generate_quotation_for_cart
from commera.api.storefront.cart import claim_checkout_cart, get_checkout_url
from commera.checkout.guest import CART_TOKEN_HEADER, GUEST_CART_COOKIE, get_guest_cart_key
from commera.checkout.quotation import get_cart_quotation
from commera.checkout.session import cart_needs_refresh, choose_delivery_option, save_cart_quotation
from commera.checkout.stock import MAX_CART_LINES
from commera.checkout.totals import apply_delivery_option, get_checkout_summary
from commera.commera.doctype.commera_cart.commera_cart import (
	ABANDONED_GUEST_CART_DAYS,
	MAX_LINE_QUANTITY,
	clear_ordered_cart,
	delete_abandoned_guest_carts,
	get_session_cart,
	keep_guest_cart,
)
from commera.commera_payment_gateways.doctype.gateway_payment_request.gateway_payment_request import (
	GatewayPaymentRequest,
)
from commera.discounts.codes import generate_codes, get_code_discount
from commera.discounts.shipping import apply_shipping_discounts
from commera.sdk import cart as cart_sdk
from commera.sdk import checkout as checkout_sdk
from commera.tests.test_delivery_option_charges import make_store_rule, set_store_rule
from commera.tests.test_discount_codes import CAP_RATE, SHIRT_RATE, DiscountCodeTestCase
from commera.www.cart.checkout import refresh_checkout_cart, set_cart_context


class TestServerCart(DiscountCodeTestCase):
	def setUp(self):
		super().setUp()
		sale_price_list = frappe.db.get_single_value("Commera Settings", "sale_price_list")
		self.addCleanup(self.set_sale_price_list, sale_price_list)
		self.set_sale_price_list(self.price_list)
		# The cart SDK sells only items of a published product.
		list_items(self.shirt, self.cap)
		self.shopper = self.create_shopper()
		frappe.set_user(self.shopper)

	def set_sale_price_list(self, price_list: str):
		frappe.db.set_single_value("Commera Settings", "sale_price_list", price_list)
		frappe.clear_document_cache("Commera Settings", "Commera Settings")

	def create_shopper(self) -> str:
		email = f"zz-cart-{frappe.generate_hash(length=8)}@example.com"
		user = frappe.get_doc(
			{
				"doctype": "User",
				"email": email,
				"first_name": "ZZ Cart",
				"send_welcome_email": 0,
				"user_type": "Website User",
			}
		)
		user.append("roles", {"role": "Customer"})
		user.insert(ignore_permissions=True)
		return email

	def browser_line(self, item_code: str, qty: int) -> dict:
		return {"item": {"display_name": item_code}, "variant": {"item_code": item_code}, "qty": qty}

	def test_lines_merge_only_when_item_and_attributes_match(self):
		cart_sdk.add_lines([{"item_code": self.shirt, "qty": 1, "attributes": {"engraving": "AB"}}])
		cart_sdk.add_lines([{"item_code": self.shirt, "qty": 2, "attributes": {"engraving": "AB"}}])

		priced = cart_sdk.add_lines([{"item_code": self.shirt, "qty": 1}])

		self.assertEqual(
			[(line["qty"], line["attributes"]) for line in priced["lines"]],
			[(3, {"engraving": "AB"}), (1, {})],
		)

	def test_browser_quantities_keep_line_attributes(self):
		cart_sdk.add_lines(
			[
				{"item_code": self.shirt, "qty": 1, "attributes": {"gift": "yes"}},
				{"item_code": self.cap, "qty": 1},
			]
		)
		cart = get_session_cart()

		self.assertTrue(cart.set_quantities({self.shirt: 3}))

		self.assertEqual([(row.item_code, row.qty) for row in cart.lines], [(self.shirt, 3)])
		self.assertEqual(frappe.parse_json(cart.lines[0].attributes), {"gift": "yes"})

	def test_a_browser_cannot_sync_an_item_no_published_product_sells(self):
		frappe.set_user("Administrator")
		internal = self.create_item(SHIRT_RATE)
		frappe.set_user(self.shopper)

		with self.assertRaisesRegex(frappe.ValidationError, "is not for sale"):
			sync_server_cart([{"item_code": internal, "qty": 1}])
		self.assertIsNone(get_session_cart())

	def test_a_line_unpublished_after_it_was_added_can_still_be_lowered(self):
		version = sync_server_cart([{"item_code": self.shirt, "qty": 3}])["version"]
		frappe.db.set_value("Style Attribute Variant", {"item_style": self.shirt}, "is_published", 0)

		version = sync_server_cart([{"item_code": self.shirt, "qty": 1}], version)["version"]

		self.assertEqual([(row.item_code, row.qty) for row in get_session_cart().lines], [(self.shirt, 1)])
		with self.assertRaisesRegex(frappe.ValidationError, "is not for sale"):
			sync_server_cart([{"item_code": self.shirt, "qty": 2}], version)

	def test_a_stale_browser_does_not_overwrite_the_server_cart(self):
		version = sync_server_cart([{"item_code": self.shirt, "qty": 1}])["version"]
		server_version = cart_sdk.add_lines([{"item_code": self.cap, "qty": 1}])["version"]

		response = sync_server_cart([{"item_code": self.shirt, "qty": 5}], version)

		self.assertTrue(response["conflict"])
		self.assertEqual(response["version"], server_version)
		self.assertEqual(
			{(row.item_code, row.qty) for row in get_session_cart().lines}, {(self.shirt, 1), (self.cap, 1)}
		)

	def test_a_cart_link_replaces_a_cart_changed_on_another_device(self):
		stale_version = sync_server_cart([{"item_code": self.shirt, "qty": 1}])["version"]
		cart_sdk.add_lines([{"item_code": self.shirt, "qty": 2}])
		link_lines = [{"item_code": self.cap, "qty": 4}]
		self.assertTrue(sync_server_cart(link_lines, stale_version)["conflict"])

		response = sync_server_cart(link_lines, get_server_cart()["version"])

		self.assertNotIn("conflict", response)
		self.assertEqual([(row.item_code, row.qty) for row in get_session_cart().lines], [(self.cap, 4)])

	def test_a_browser_that_never_read_the_cart_cannot_empty_it(self):
		cart_sdk.add_lines([{"item_code": self.shirt, "qty": 2}])

		response = sync_server_cart([])

		self.assertTrue(response["conflict"])
		self.assertEqual([(row.item_code, row.qty) for row in get_session_cart().lines], [(self.shirt, 2)])

	def test_the_browser_cart_shows_a_line_sold_without_stock(self):
		cart_sdk.add_lines([{"item_code": self.shirt, "qty": 2}])
		frappe.db.set_value("Item", self.shirt, "is_stock_item", 0)
		frappe.db.delete("Bin", {"item_code": self.shirt})

		lines = get_server_cart()["lines"]

		self.assertEqual([(line["variant"]["item_code"], line["qty"]) for line in lines], [(self.shirt, 2)])

	def test_sync_refuses_more_than_the_stock(self):
		self.assertTrue(sync_server_cart([{"item_code": self.shirt, "qty": 10}])["version"])

		with self.assertRaisesRegex(frappe.ValidationError, "out of stock"):
			sync_server_cart([{"item_code": self.shirt, "qty": 11}])

	def test_an_app_cannot_add_more_than_the_stock(self):
		cart_sdk.add_lines([{"item_code": self.shirt, "qty": 10}])

		with self.assertRaisesRegex(frappe.ValidationError, "out of stock"):
			cart_sdk.add_lines([{"item_code": self.shirt, "qty": 1}])
		with self.assertRaisesRegex(frappe.ValidationError, "out of stock"):
			cart_sdk.update_lines([{"line_id": get_session_cart().lines[0].name, "qty": 11}])

	def test_a_line_that_ran_out_does_not_block_other_edits(self):
		cart_sdk.add_lines([{"item_code": self.shirt, "qty": 5}])
		self.set_stock(self.shirt, 1)

		priced = cart_sdk.add_lines([{"item_code": self.cap, "qty": 1}])

		self.assertEqual(
			{(line["item_code"], line["qty"]) for line in priced["lines"]}, {(self.shirt, 5), (self.cap, 1)}
		)

	def test_sign_in_caps_the_merged_cart_at_the_stock(self):
		cart_sdk.add_lines([{"item_code": self.shirt, "qty": 6}])
		self.use_guest_cart()
		cart_sdk.add_lines([{"item_code": self.shirt, "qty": 6}])

		frappe.set_user(self.shopper)
		keep_guest_cart()

		self.assertEqual([(row.item_code, row.qty) for row in get_session_cart().lines], [(self.shirt, 10)])

	def test_a_placed_order_clears_the_ordered_lines_from_the_server_cart(self):
		cart_sdk.add_lines(
			[{"item_code": self.shirt, "qty": 1}, {"item_code": self.cap, "qty": 1, "selected": 0}]
		)
		version = get_session_cart().version

		clear_ordered_cart(frappe._dict(custom_guest_cart_key=None), self.shopper)

		cart = get_session_cart()
		self.assertEqual([row.item_code for row in cart.lines], [self.cap])
		self.assertEqual(cart.version, version)

	def test_a_placed_order_clears_only_the_ordered_items_when_more_were_ticked_since(self):
		cart_sdk.add_lines(
			[{"item_code": self.shirt, "qty": 1}, {"item_code": self.cap, "qty": 1, "selected": 1}]
		)

		clear_ordered_cart(
			frappe._dict(custom_guest_cart_key=None, items=[frappe._dict(item_code=self.shirt, qty=1)]),
			self.shopper,
		)

		self.assertEqual([row.item_code for row in get_session_cart().lines], [self.cap])

	def ordered(self, *items):
		return frappe._dict(custom_guest_cart_key=None, items=[frappe._dict(item) for item in items])

	def test_a_placed_order_keeps_an_unticked_line_of_the_same_item(self):
		cart_sdk.add_lines(
			[
				{"item_code": self.shirt, "qty": 1, "attributes": {"engraving": "A"}},
				{"item_code": self.shirt, "qty": 1, "attributes": {"engraving": "B"}, "selected": 0},
			]
		)

		clear_ordered_cart(
			self.ordered({"item_code": self.shirt, "qty": 1, "custom_line_attributes": '{"engraving": "A"}'}),
			self.shopper,
		)

		[line] = get_session_cart().lines
		self.assertEqual((line.item_code, line.qty, line.selected), (self.shirt, 1, 0))

	def test_a_placed_order_keeps_quantity_added_while_the_shopper_paid(self):
		cart_sdk.add_lines([{"item_code": self.shirt, "qty": 3}])

		clear_ordered_cart(self.ordered({"item_code": self.shirt, "qty": 2}), self.shopper)

		self.assertEqual([(row.item_code, row.qty) for row in get_session_cart().lines], [(self.shirt, 1)])

	def test_abandoned_guest_carts_are_deleted(self):
		self.use_guest_cart()
		cart_sdk.add_lines([{"item_code": self.shirt, "qty": 1}])
		guest_cart = get_session_cart().name
		frappe.set_user(self.shopper)
		cart_sdk.add_lines([{"item_code": self.shirt, "qty": 1}])
		account_cart = get_session_cart().name
		old = add_days(now_datetime(), -ABANDONED_GUEST_CART_DAYS - 1)
		frappe.db.set_value(
			"Commera Cart",
			{"name": ["in", [guest_cart, account_cart]]},
			"modified",
			old,
			update_modified=False,
		)

		with patch.object(frappe.db, "commit"):
			delete_abandoned_guest_carts()

		self.assertFalse(frappe.db.exists("Commera Cart", guest_cart))
		self.assertFalse(frappe.db.exists("Commera Cart Line", {"parent": guest_cart}))
		self.assertTrue(frappe.db.exists("Commera Cart", account_cart))

	def test_a_cart_line_holds_a_limited_quantity(self):
		self.set_stock(self.shirt, 1000)
		cart_sdk.add_lines([{"item_code": self.shirt, "qty": MAX_LINE_QUANTITY}])

		with self.assertRaisesRegex(frappe.ValidationError, "at most"):
			cart_sdk.add_lines([{"item_code": self.shirt, "qty": 1}])

	def test_the_store_sets_how_many_units_a_cart_line_holds(self):
		previous = frappe.db.get_single_value("Commera Settings", "max_cart_line_quantity")
		self.addCleanup(self.set_max_line_quantity, previous)
		self.set_max_line_quantity(250)
		self.set_stock(self.shirt, 1000)
		cart_sdk.add_lines([{"item_code": self.shirt, "qty": 250}])
		with self.assertRaisesRegex(frappe.ValidationError, "at most 250"):
			cart_sdk.add_lines([{"item_code": self.shirt, "qty": 1}])

		self.set_max_line_quantity(0)
		with self.assertRaisesRegex(frappe.ValidationError, f"at most {MAX_LINE_QUANTITY} "):
			cart_sdk.add_lines([{"item_code": self.shirt, "qty": 1}])

	def set_stock(self, item_code: str, qty: float):
		frappe.db.set_value("Bin", {"item_code": item_code, "warehouse": self.warehouse}, "actual_qty", qty)

	def set_max_line_quantity(self, quantity: int):
		frappe.db.set_single_value("Commera Settings", "max_cart_line_quantity", quantity)
		frappe.clear_document_cache("Commera Settings", "Commera Settings")

	def test_sign_in_makes_the_guest_cart_the_account_cart(self):
		code = self.create_code(amount=10)
		self.use_guest_cart()
		cart_sdk.add_lines([{"item_code": self.shirt, "qty": 1}])
		cart_sdk.add_discount_code(code)

		frappe.set_user(self.shopper)
		keep_guest_cart()

		cart = get_session_cart()
		self.assertEqual([(row.item_code, row.qty) for row in cart.lines], [(self.shirt, 1)])
		self.assertEqual(cart.discount_codes, code)
		self.assertIsNone(cart.cart_key)
		self.assertIn(GUEST_CART_COOKIE, frappe.local.cookie_manager.to_delete)

	def test_sign_in_merges_the_guest_cart_into_the_account_cart(self):
		code = self.create_code(amount=10)
		cart_sdk.add_lines([{"item_code": self.cap, "qty": 1}])
		account_cart = get_session_cart().name
		self.use_guest_cart()
		cart_sdk.add_lines([{"item_code": self.shirt, "qty": 2}])
		cart_sdk.add_discount_code(code)
		guest_cart = get_session_cart().name

		frappe.set_user(self.shopper)
		keep_guest_cart()

		cart = get_session_cart()
		self.assertEqual(cart.name, account_cart)
		self.assertEqual({(row.item_code, row.qty) for row in cart.lines}, {(self.cap, 1), (self.shirt, 2)})
		self.assertEqual(cart.discount_codes, code)
		self.assertFalse(frappe.db.exists("Commera Cart", guest_cart))

	def use_guest_cart(
		self,
		token: str | None = None,
		header: bool = False,
		path: str = "/api/v2/method/commera.api.storefront.cart.get_cart",
	):
		token = token or frappe.generate_hash(length=32)
		headers = {CART_TOKEN_HEADER: token} if header else {"Cookie": f"{GUEST_CART_COOKIE}={token}"}
		if not hasattr(frappe.local, "request"):
			self.addCleanup(delattr, frappe.local, "request")
		frappe.local.request = Request(EnvironBuilder(path=path, headers=headers).get_environ())
		frappe.local.cookie_manager = CookieManager()
		frappe.set_user("Guest")

	def test_a_cart_token_header_finds_the_same_guest_cart_as_the_cookie(self):
		token = frappe.generate_hash(length=32)
		self.use_guest_cart(token)
		cart_sdk.add_lines([{"item_code": self.shirt, "qty": 2}])
		cookie_cart = get_session_cart().name

		self.use_guest_cart(token, header=True)

		self.assertEqual(get_session_cart().name, cookie_cart)

	def test_the_cart_token_header_reaches_only_the_storefront_api(self):
		token = frappe.generate_hash(length=32)
		self.use_guest_cart(token)
		cart_sdk.add_lines([{"item_code": self.shirt, "qty": 1}])

		for path in (
			"/en/cart/checkout",
			"/api/method/commera.api.admin.refunds.return_items",
		):
			with self.subTest(path):
				self.use_guest_cart(token, header=True, path=path)
				self.assertIsNone(get_session_cart())

	def test_a_short_cart_token_header_is_refused(self):
		self.use_guest_cart("too-short", header=True)

		with self.assertRaisesRegex(frappe.ValidationError, "32 to 128"):
			get_session_cart()

	def test_the_priced_cart_shows_line_and_order_discounts(self):
		product = self.create_code(percentage=10, item_codes=(self.shirt,), combines_with_order=1)
		order = self.create_code(amount=10, combines_with_product=1)
		cart_sdk.add_lines([{"item_code": self.shirt, "qty": 2}, {"item_code": self.cap, "qty": 1}])
		cart_sdk.add_discount_code(product.lower())

		priced = cart_sdk.add_discount_code(order)

		shirt = next(line for line in priced["lines"] if line["item_code"] == self.shirt)
		self.assertEqual((shirt["rate"], shirt["code_discount"]), (81, 9))
		self.assertEqual(shirt["discount"], get_code_discount(product))
		self.assertEqual([state["applied"] for state in priced["discount_codes"]], [True, True])
		self.assertEqual(priced["subtotal"], 2 * 81 + CAP_RATE)
		self.assertEqual(priced["order_discount"], 10)
		self.assertEqual(priced["total"], 2 * 81 + CAP_RATE - 10)

	def test_checkout_takes_attributes_and_codes_from_the_server_cart(self):
		code = self.create_code(amount=10, item_codes=(self.shirt,))
		cart_sdk.add_lines(
			[
				{"item_code": self.shirt, "qty": 1, "attributes": {"engraving": "AB"}},
				{"item_code": self.shirt, "qty": 1, "attributes": {"engraving": "CD"}},
			]
		)
		cart_sdk.add_discount_code(code)

		quotation = generate_quotation_for_cart({"items": [self.browser_line(self.shirt, 2)]})

		self.assertEqual(
			[(row.qty, frappe.parse_json(row.custom_line_attributes)) for row in quotation.items],
			[(1, {"engraving": "AB"}), (1, {"engraving": "CD"})],
		)
		self.assertEqual({row.rate for row in quotation.items}, {SHIRT_RATE - 10})
		self.assertEqual(quotation.custom_discount_codes, code)

	def test_checkout_takes_two_lines_of_one_item_past_the_line_limit(self):
		"""Checkout sums lines per item, so the per-line limit must not apply to the sum."""
		previous = frappe.db.get_single_value("Commera Settings", "max_cart_line_quantity")
		self.addCleanup(self.set_max_line_quantity, previous)
		self.set_max_line_quantity(2)
		self.set_stock(self.shirt, 10)
		cart_sdk.add_lines(
			[
				{"item_code": self.shirt, "qty": 2, "attributes": {"engraving": "AB"}},
				{"item_code": self.shirt, "qty": 2, "attributes": {"engraving": "CD"}},
			]
		)

		quotation = generate_quotation_for_cart({"items": [self.browser_line(self.shirt, 4)]})

		self.assertEqual(sum(row.qty for row in quotation.items), 4)

	def test_checkout_keeps_an_order_code(self):
		code = self.create_code(amount=10)
		cart_sdk.add_lines([{"item_code": self.shirt, "qty": 1}])
		cart_sdk.add_discount_code(code)

		quotation = generate_quotation_for_cart({"items": [self.browser_line(self.shirt, 1)]})

		self.assertEqual(quotation.custom_code_order_discount, 10)
		self.assertEqual(quotation.net_total, SHIRT_RATE - 10)

	def test_a_code_applied_at_checkout_reaches_the_checkout(self):
		code = self.create_code(amount=10)
		cart_sdk.add_lines([{"item_code": self.shirt, "qty": 1}])
		generate_quotation_for_cart({"items": [self.browser_line(self.shirt, 1)]})

		response = apply_discount_code(code.lower())

		quotation = get_cart_quotation()
		self.assertEqual(quotation.custom_discount_codes, code)
		self.assertEqual(quotation.net_total, SHIRT_RATE - 10)
		self.assertEqual(response["checkout_summary"]["discount_amount"], 10)

	def test_a_code_removed_at_checkout_leaves_the_checkout(self):
		code = self.create_code(amount=10)
		cart_sdk.add_lines([{"item_code": self.shirt, "qty": 1}])
		cart_sdk.add_discount_code(code)
		generate_quotation_for_cart({"items": [self.browser_line(self.shirt, 1)]})

		response = remove_discount_code(code)

		quotation = get_cart_quotation()
		self.assertFalse(quotation.custom_discount_codes)
		self.assertEqual(quotation.net_total, SHIRT_RATE)
		self.assertEqual(response["checkout_summary"]["discount_amount"], 0)

	def test_a_code_change_at_checkout_reprices_the_delivery_discount(self):
		self.set_charge_account_head()
		frappe.set_user("Administrator")
		frappe.db.set_value("Commera Discount", {"method": "Automatic"}, "enabled", 0)
		free_shipping = self.create_code(discount_type="Free Shipping", shipping_percentage=100)
		frappe.set_user(self.shopper)
		cart_sdk.add_lines([{"item_code": self.shirt, "qty": 1}])
		cart_sdk.add_discount_code(free_shipping)
		generate_quotation_for_cart({"items": [self.browser_line(self.shirt, 1)]})
		quotation = get_cart_quotation()
		option = {"title": "Standard", "amount": 60}
		apply_delivery_option(quotation, apply_shipping_discounts(quotation, [option])[0])
		save_cart_quotation(quotation)
		self.assertEqual(get_cart_quotation().custom_delivery_charge, 0)

		remove_discount_code(free_shipping)

		quotation = get_cart_quotation()
		self.assertEqual((quotation.custom_delivery_charge, quotation.custom_shipping_discount), (60, 0))
		self.assertFalse(quotation.custom_shipping_discount_id)

	def test_free_delivery_is_judged_after_discounts_in_cart_and_checkout(self):
		self.addCleanup(set_store_rule, frappe.db.get_single_value("Commera Settings", "shipping_rule"))
		frappe.set_user("Administrator")
		make_store_rule(
			[
				{"from_value": 0, "to_value": 100, "shipping_amount": 50},
				{"from_value": 100, "to_value": 0, "shipping_amount": 0, "free_shipping": 1},
			]
		)
		code = self.create_code(amount=40)
		frappe.set_user(self.shopper)
		cart_sdk.add_lines([{"item_code": self.shirt, "qty": 1}, {"item_code": self.cap, "qty": 1}])
		self.assertEqual(cart_sdk.get_priced_cart()["free_delivery_shortfall"], 0)

		priced = cart_sdk.add_discount_code(code)
		generate_quotation_for_cart(
			{"items": [self.browser_line(self.shirt, 1), self.browser_line(self.cap, 1)]}
		)
		summary = get_checkout_summary(get_cart_quotation())

		self.assertEqual((priced["free_delivery_above"], priced["free_delivery_shortfall"]), (100, 10))
		self.assertEqual((summary["free_delivery_above"], summary["free_delivery_shortfall"]), (100, 10))
		self.assertEqual(summary["shipping"], 50)

	def test_a_band_charging_nothing_counts_as_free_delivery(self):
		self.addCleanup(set_store_rule, frappe.db.get_single_value("Commera Settings", "shipping_rule"))
		frappe.set_user("Administrator")
		make_store_rule(
			[
				{"from_value": 0, "to_value": 999, "shipping_amount": 99},
				{"from_value": 999, "to_value": 0, "shipping_amount": 0},
			]
		)
		frappe.set_user(self.shopper)

		priced = cart_sdk.add_lines([{"item_code": self.shirt, "qty": 1}])

		self.assertEqual(
			(priced["free_delivery_above"], priced["free_delivery_shortfall"]), (999, 999 - SHIRT_RATE)
		)

	def test_a_code_that_does_not_apply_yet_says_why(self):
		code = self.create_code(percentage=10, minimum_requirement="Subtotal", minimum_subtotal=500)
		cart_sdk.add_lines([{"item_code": self.cap, "qty": 1}])

		state = cart_sdk.add_discount_code(code)["discount_codes"][0]

		self.assertFalse(state["applied"])
		self.assertIn("more to use", state["reason"])

	def test_a_code_with_nothing_to_discount_says_so(self):
		code = self.create_code(percentage=10, item_codes=(self.shirt,))
		cart_sdk.add_lines([{"item_code": self.cap, "qty": 1}])

		state = cart_sdk.add_discount_code(code)["discount_codes"][0]

		self.assertIn("Nothing in your cart qualifies", state["reason"])

	def test_a_deleted_or_renamed_code_drops_off_with_a_message(self):
		deleted = self.create_code(amount=10)
		renamed = self.create_code(amount=5, combines_with_order=1)
		frappe.db.set_value("Commera Discount", get_code_discount(deleted), "combines_with_order", 1)
		kept = self.create_code(amount=3, combines_with_order=1)
		cart_sdk.add_lines([{"item_code": self.shirt, "qty": 1}])
		cart_sdk.add_discount_code(deleted)
		cart_sdk.add_discount_code(renamed)
		frappe.set_user("Administrator")
		frappe.delete_doc("Commera Discount Code", deleted, force=True)
		frappe.rename_doc("Commera Discount Code", renamed, f"{renamed}NEW", force=True)
		frappe.set_user(self.shopper)

		priced = cart_sdk.get_priced_cart()

		self.assertEqual(
			[(state["code"], state["applied"]) for state in priced["discount_codes"]],
			[(deleted, False), (renamed, False)],
		)
		self.assertIn("no longer a valid", priced["discount_codes"][0]["reason"])
		self.assertEqual(priced["total"], SHIRT_RATE)

		priced = cart_sdk.add_discount_code(kept)

		self.assertEqual([state["code"] for state in priced["discount_codes"]], [kept])
		self.assertEqual(priced["total"], SHIRT_RATE - 3)

	def test_a_code_that_saves_less_stays_on_the_cart_and_says_why(self):
		smaller = self.create_code(amount=5)
		bigger = self.create_code(amount=8)
		cart_sdk.add_lines([{"item_code": self.cap, "qty": 1}])
		cart_sdk.add_discount_code(smaller)

		priced = cart_sdk.add_discount_code(bigger)

		states = {state["code"]: state for state in priced["discount_codes"]}
		self.assertTrue(states[bigger]["applied"])
		self.assertFalse(states[smaller]["applied"])
		self.assertIn(f"doesn't combine with {bigger}, which saves you more", states[smaller]["reason"])
		self.assertEqual(priced["total"], CAP_RATE - 8)

	def test_a_code_that_saves_the_same_says_only_that_it_does_not_combine(self):
		first = self.create_code(amount=5)
		second = self.create_code(amount=5)
		cart_sdk.add_lines([{"item_code": self.cap, "qty": 1}])
		cart_sdk.add_discount_code(first)

		priced = cart_sdk.add_discount_code(second)

		states = {state["code"]: state for state in priced["discount_codes"]}
		self.assertTrue(states[first]["applied"])
		self.assertTrue(states[second]["reason"].endswith(f"doesn't combine with {first}."))
		self.assertEqual(priced["total"], CAP_RATE - 5)

	def test_a_code_that_gives_nothing_does_not_block_another(self):
		waiting = self.create_code(percentage=10, minimum_requirement="Subtotal", minimum_subtotal=500)
		other = self.create_code(amount=5)
		cart_sdk.add_lines([{"item_code": self.cap, "qty": 1}])
		cart_sdk.add_discount_code(waiting)

		priced = cart_sdk.add_discount_code(other)

		states = {state["code"]: state for state in priced["discount_codes"]}
		self.assertTrue(states[other]["applied"])
		self.assertIn("more to use", states[waiting]["reason"])
		self.assertEqual(priced["total"], CAP_RATE - 5)

	def test_a_code_that_cannot_apply_gives_its_own_reason(self):
		combines = {"combines_with_order": 1, "combines_with_shipping": 1}
		single_use = generate_codes(self.create_discount(amount=5, **combines), 1)[0]
		limited = self.create_code(amount=5, usage_limit=1, **combines)
		shipping = self.create_code(discount_type="Free Shipping", shipping_percentage=100, **combines)
		cart_sdk.add_lines([{"item_code": self.shirt, "qty": 1}])
		for code in (single_use, limited, shipping):
			cart_sdk.add_discount_code(code)
		frappe.set_user("Administrator")
		self.place_order(self.create_quotation({self.shirt: 1}, (single_use, limited)))
		frappe.set_user(self.shopper)

		reasons = {state["code"]: state["reason"] for state in cart_sdk.get_priced_cart()["discount_codes"]}

		self.assertIn("has already been used", reasons[single_use])
		self.assertIn("has been used up", reasons[limited])
		self.assertIn("once you choose a delivery option", reasons[shipping])

	def test_checkout_without_a_server_cart_is_unchanged(self):
		quotation = generate_quotation_for_cart({"items": [self.browser_line(self.cap, 2)]})

		self.assertEqual(
			[(row.item_code, row.qty, row.rate) for row in quotation.items], [(self.cap, 2, CAP_RATE)]
		)
		self.assertFalse(quotation.custom_discount_codes)

	def test_the_checkout_ticks_are_kept_on_the_server_cart(self):
		sync_server_cart([{"item_code": self.shirt, "qty": 1}, {"item_code": self.cap, "qty": 2}])
		version = get_server_cart()["version"]

		response = sync_server_cart(
			[{"item_code": self.shirt, "qty": 1, "selected": False}, {"item_code": self.cap, "qty": 2}],
			version,
		)

		self.assertNotEqual(response["version"], version)
		self.assertEqual(
			{line["item_code"]: line["selected"] for line in cart_sdk.get_priced_cart()["lines"]},
			{self.shirt: False, self.cap: True},
		)

	def test_the_priced_cart_discounts_only_the_ticked_lines(self):
		code = self.create_code(percentage=10)
		sync_server_cart(
			[{"item_code": self.shirt, "qty": 2}, {"item_code": self.cap, "qty": 1, "selected": False}]
		)

		priced = cart_sdk.add_discount_code(code)

		cap = next(line for line in priced["lines"] if line["item_code"] == self.cap)
		self.assertEqual((cap["rate"], cap["code_discount"], cap["amount"]), (CAP_RATE, 0, CAP_RATE))
		self.assertEqual(priced["subtotal"], 2 * SHIRT_RATE)
		self.assertEqual(priced["total"], 2 * SHIRT_RATE * 0.9)
		self.assertEqual([row["amount"] for row in priced["discounts"]], [2 * SHIRT_RATE * 0.1])

	def test_checkout_takes_only_the_ticked_lines(self):
		sync_server_cart(
			[{"item_code": self.shirt, "qty": 1}, {"item_code": self.cap, "qty": 1, "selected": False}]
		)

		quotation = generate_quotation_for_cart(
			{"items": [self.browser_line(self.shirt, 1), self.browser_line(self.cap, 1)]}
		)

		self.assertEqual([(row.item_code, row.qty) for row in quotation.items], [(self.shirt, 1)])

	def test_opening_checkout_asks_the_page_to_rebuild_a_changed_cart_and_writes_nothing(self):
		sync_server_cart([{"item_code": self.shirt, "qty": 1}])
		generate_quotation_for_cart({"items": [self.browser_line(self.shirt, 1)]})
		cart_sdk.add_lines([{"item_code": self.cap, "qty": 2}])
		context = frappe._dict()

		set_cart_context(context, frappe.get_cached_doc("Commera Settings"))

		self.assertTrue(context.cart_needs_refresh)
		self.assertEqual([(row.item_code, row.qty) for row in get_cart_quotation().items], [(self.shirt, 1)])
		self.assertFalse(frappe.local.flags.commit)

	def test_the_checkout_page_can_rebuild_the_cart_with_a_post(self):
		sync_server_cart([{"item_code": self.shirt, "qty": 1}])
		generate_quotation_for_cart({"items": [self.browser_line(self.shirt, 1)]})
		self.assertEqual(refresh_checkout_cart(), {"refreshed": False, "redirect": None})
		cart_sdk.add_lines([{"item_code": self.cap, "qty": 2}])
		self.assertTrue(cart_needs_refresh(get_cart_quotation()))

		self.assertEqual(refresh_checkout_cart(), {"refreshed": True, "redirect": None})

		self.assertEqual(
			{(row.item_code, row.qty) for row in get_cart_quotation().items},
			{(self.shirt, 1), (self.cap, 2)},
		)
		sync_server_cart([], get_server_cart()["version"])
		self.assertEqual(refresh_checkout_cart()["redirect"], "/cart")

	def test_an_emptied_server_cart_checks_out_nothing(self):
		sync_server_cart([{"item_code": self.shirt, "qty": 1}])
		generate_quotation_for_cart({"items": [self.browser_line(self.shirt, 1)]})
		sync_server_cart([], get_server_cart()["version"])

		with self.assertRaises(frappe.ValidationError):
			generate_quotation_for_cart({"items": [self.browser_line(self.shirt, 1)]})
		self.assertEqual(refresh_checkout_cart()["redirect"], "/cart")

	def test_opening_checkout_leaves_a_cart_in_payment_alone(self):
		sync_server_cart([{"item_code": self.shirt, "qty": 1}])
		quotation = generate_quotation_for_cart({"items": [self.browser_line(self.shirt, 1)]})
		self.create_pending_payment_request(quotation.name)
		cart_sdk.add_lines([{"item_code": self.cap, "qty": 2}])

		with patch(
			"commera.commera_payment_gateways.doctype.gateway_payment_request.gateway_payment_request"
			".GatewayPaymentRequest.release_if_unpaid",
			return_value=False,
		):
			self.assertEqual(refresh_checkout_cart(), {"refreshed": False, "redirect": None})

		self.assertEqual([(row.item_code, row.qty) for row in get_cart_quotation().items], [(self.shirt, 1)])

	def test_the_theme_checkout_rebuilds_a_changed_cart(self):
		code = self.create_code(percentage=10)
		sync_server_cart([{"item_code": self.shirt, "qty": 1}])
		generate_quotation_for_cart({"items": [self.browser_line(self.shirt, 1)]})
		cart_sdk.remove_lines([cart_sdk.get_priced_cart()["lines"][0]["line_id"]])
		cart_sdk.add_lines([{"item_code": self.cap, "qty": 1}])
		priced = cart_sdk.add_discount_code(code)
		self.assertEqual(checkout_sdk.get()["summary"]["items_total"], SHIRT_RATE)

		summary = checkout_sdk.refresh()["summary"]

		self.assertEqual([row.item_code for row in get_cart_quotation().items], [self.cap])
		self.assertEqual(summary["items_total"], CAP_RATE)
		self.assertEqual(
			[row["amount"] for row in summary["discounts"]], [row["amount"] for row in priced["discounts"]]
		)
		sync_server_cart([], get_server_cart()["version"])
		self.assertIsNone(checkout_sdk.refresh())

	def test_the_theme_checkout_leaves_an_unchanged_cart_alone(self):
		sync_server_cart([{"item_code": self.shirt, "qty": 1}])
		quotation = generate_quotation_for_cart({"items": [self.browser_line(self.shirt, 1)]})
		modified = frappe.db.get_value("Quotation", quotation.name, "modified")

		self.assertEqual(checkout_sdk.refresh()["summary"]["items_total"], SHIRT_RATE)

		self.assertEqual(frappe.db.get_value("Quotation", quotation.name, "modified"), modified)

	def test_the_theme_checkout_leaves_a_cart_in_payment_alone(self):
		sync_server_cart([{"item_code": self.shirt, "qty": 1}])
		quotation = generate_quotation_for_cart({"items": [self.browser_line(self.shirt, 1)]})
		self.create_pending_payment_request(quotation.name)
		cart_sdk.add_lines([{"item_code": self.cap, "qty": 2}])

		with patch(
			"commera.commera_payment_gateways.doctype.gateway_payment_request.gateway_payment_request"
			".GatewayPaymentRequest.release_if_unpaid",
			return_value=False,
		):
			self.assertEqual(checkout_sdk.refresh()["summary"]["items_total"], SHIRT_RATE)

		self.assertEqual([(row.item_code, row.qty) for row in get_cart_quotation().items], [(self.shirt, 1)])

	def test_set_lines_waits_for_a_payment_under_way(self):
		sync_server_cart([{"item_code": self.shirt, "qty": 1}])
		quotation = generate_quotation_for_cart({"items": [self.browser_line(self.shirt, 1)]})
		self.create_pending_payment_request(quotation.name)
		revision = cart_sdk.get_priced_cart()["revision"]

		with (
			patch(
				"commera.commera_payment_gateways.doctype.gateway_payment_request.gateway_payment_request"
				".GatewayPaymentRequest.release_if_unpaid",
				return_value=False,
			),
			self.assertRaisesRegex(frappe.ValidationError, "already in progress"),
		):
			cart_sdk.set_lines([], revision)

		self.assertEqual([row.item_code for row in get_session_cart().lines], [self.shirt])

	def create_pending_payment_request(self, quotation_name: str):
		payment_request = frappe.new_doc("Gateway Payment Request")
		payment_request.update(
			{
				"name": frappe.generate_hash(length=10),
				"ref_doctype": "Quotation",
				"ref_docname": quotation_name,
				"status": "Pending",
			}
		)
		# db_insert, not insert(): insert() opens a real gateway session.
		payment_request.db_insert()

	def test_sign_in_keeps_the_guest_cart_ticks(self):
		cart_sdk.add_lines([{"item_code": self.cap, "qty": 1}])
		self.use_guest_cart()
		cart_sdk.add_lines([{"item_code": self.shirt, "qty": 2, "selected": False}])

		frappe.set_user(self.shopper)
		keep_guest_cart()

		self.assertEqual(
			{(row.item_code, row.selected) for row in get_session_cart().lines},
			{(self.cap, 1), (self.shirt, 0)},
		)

	def test_cart_edits_lock_the_checkout_before_the_server_cart(self):
		code = self.create_code(amount=10)
		cart_sdk.add_lines([{"item_code": self.shirt, "qty": 1}])
		quotation = generate_quotation_for_cart({"items": [self.browser_line(self.shirt, 1)]})
		edits = {
			"apply code": lambda: cart_sdk.add_discount_code(code),
			"remove code": lambda: cart_sdk.remove_discount_code(code),
			"set lines": lambda: cart_sdk.set_lines(
				[{"line_id": row.name, "qty": 2} for row in get_session_cart(for_update=False).lines],
				cart_sdk.get_priced_cart()["revision"],
			),
			"refresh": refresh_checkout_cart,
			"checkout": lambda: generate_quotation_for_cart({"items": [self.browser_line(self.shirt, 1)]}),
		}
		for name, edit in edits.items():
			with self.subTest(name):
				self.assertEqual(get_lock_order(edit), ["Quotation", "Commera Cart"])

		self.use_guest_cart(header=True)
		cart_sdk.add_lines([{"item_code": self.shirt, "qty": 1}])
		quotation.db_set("custom_guest_cart_key", get_guest_cart_key())
		with patch.object(frappe.local, "request_ip", "127.0.0.1", create=True):
			code = parse_qs(urlsplit(get_checkout_url()["path"]).query)["code"][0]
			locks = get_lock_order(lambda: claim_checkout_cart(code))

		self.assertEqual(locks, ["Quotation", "Commera Cart"])

	def test_cart_edits_release_payment_before_locking_the_quotation(self):
		"""The paid hook holds its request while it waits for the Quotation; an edit that locked the
		Quotation first and then released the request would deadlock against it, or another edit."""
		code = self.create_code(amount=10)
		cart_sdk.add_lines([{"item_code": self.shirt, "qty": 1}])
		quotation = generate_quotation_for_cart({})
		edits = {
			"checkout": lambda: generate_quotation_for_cart({}),
			"apply code": lambda: cart_sdk.add_discount_code(code),
			"remove code": lambda: cart_sdk.remove_discount_code(code),
			"set lines": lambda: cart_sdk.set_lines(
				[{"line_id": row.name, "qty": 1} for row in get_session_cart(for_update=False).lines],
				cart_sdk.get_priced_cart()["revision"],
			),
			"delivery option": lambda: choose_delivery_option(get_cart_quotation(), None),
		}

		def release(request):
			request.lock_row()
			return True

		for name, edit in edits.items():
			with self.subTest(name), patch.object(GatewayPaymentRequest, "release_if_unpaid", release):
				self.create_pending_payment_request(quotation.name)
				self.assertEqual(get_lock_order(edit)[:2], ["Gateway Payment Request", "Quotation"])
				frappe.db.set_value(
					"Gateway Payment Request", {"ref_docname": quotation.name}, "status", "Cancelled"
				)

	def test_opening_checkout_refuses_a_payment_seen_only_after_the_quotation_lock(self):
		cart_sdk.add_lines([{"item_code": self.shirt, "qty": 1}])
		generate_quotation_for_cart({})
		new_request = frappe._dict(name="new-payment", status="Pending")

		with (
			patch("frappe.database.get_db") as get_db,
			self.assertRaisesRegex(frappe.ValidationError, "already in progress"),
		):
			get_db.return_value.sql.return_value = [new_request]
			generate_quotation_for_cart({})

	def test_set_lines_can_replace_one_line_at_the_cart_limit(self):
		frappe.db.set_value(
			"Bin", {"item_code": self.shirt, "warehouse": self.warehouse}, "actual_qty", MAX_CART_LINES
		)
		cart = cart_sdk.add_lines(
			[{"item_code": self.shirt, "qty": 1, "attributes": {"index": i}} for i in range(MAX_CART_LINES)]
		)
		lines = [{"line_id": row["line_id"], "qty": 1} for row in cart["lines"]]
		lines[0]["qty"] = 0
		lines.append({"item_code": self.cap, "qty": 1})

		result = cart_sdk.set_lines(lines, cart["revision"])

		self.assertEqual(len(result["lines"]), MAX_CART_LINES)
		self.assertNotIn(lines[0]["line_id"], {row["line_id"] for row in result["lines"]})
		self.assertIn(self.cap, {row["item_code"] for row in result["lines"]})

	def test_an_oversized_line_list_is_refused_before_any_item_lookup(self):
		lines = [{"item_code": self.shirt, "qty": 1}] * (MAX_CART_LINES + 1)

		with (
			patch("commera.sdk.cart.get_listed_items", return_value={self.shirt}) as get_listed_items,
			self.assertRaisesRegex(frappe.ValidationError, "at most"),
		):
			cart_sdk.add_lines(lines)

		get_listed_items.assert_not_called()

	def test_a_negative_or_fractional_quantity_is_refused(self):
		for qty in (-5, 0.5):
			with self.assertRaises(frappe.ValidationError):
				sync_server_cart([{"item_code": self.shirt, "qty": qty}])

		self.assertIsNone(get_session_cart())

	def test_an_unknown_item_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			sync_server_cart([{"item_code": f"ZZ-NO-SUCH-{frappe.generate_hash(length=6)}", "qty": 1}])

	def test_the_storefront_applies_and_removes_a_code_in_any_case(self):
		code = self.create_code(percentage=10)
		cart_sdk.add_lines([{"item_code": self.shirt, "qty": 1}])

		applied = apply_discount_code(f" {code.lower()} ")
		removed = remove_discount_code(code.lower())

		self.assertEqual(
			[(state["code"], state["applied"]) for state in applied["discount_codes"]], [(code, True)]
		)
		self.assertEqual(applied["total"], 81)
		self.assertEqual((removed["discount_codes"], removed["total"]), ([], SHIRT_RATE))


def get_lock_order(call) -> list[str]:
	"""First lock or write of each table involved in editing or paying for a cart."""
	sql = frappe.db.sql
	locked = []

	def record(query, *args, **kwargs):
		text = str(query)
		if write := re.match(r'\s*update\s+[`"]tab([^`"]+)[`"]', text, re.I):
			locked.append(write.group(1))
		elif "for update" in text.lower() and (read := re.search(r'from\s+[`"]tab([^`"]+)[`"]', text, re.I)):
			locked.append(read.group(1))
		return sql(query, *args, **kwargs)

	with patch.object(frappe.db, "sql", side_effect=record):
		call()
	tables = {"Quotation", "Commera Cart", "Gateway Payment Request"}
	return [table for table in dict.fromkeys(locked) if table in tables]


class TestOrderedCartSnapshot(IntegrationTestCase):
	def test_a_placed_order_reads_the_cart_lines_again_under_the_lock(self):
		frappe.db.rollback()
		# MariaDB 11.6+ defaults to snapshot isolation, which refuses a stale locking read.
		if frappe.db.db_type == "mariadb":
			frappe.db.sql("SET SESSION innodb_snapshot_isolation = ON")
			self.addCleanup(frappe.db.sql, "SET SESSION innodb_snapshot_isolation = DEFAULT")
		cart_key = frappe.generate_hash(length=64)
		cart = frappe.get_doc(
			{
				"doctype": "Commera Cart",
				"cart_key": cart_key,
				"lines": [{"item_code": "ZZ-SNAPSHOT-ITEM", "qty": 2, "selected": 1}],
			}
		)
		cart.flags.update({"ignore_validate": True, "ignore_links": True})
		cart.insert(ignore_permissions=True)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # the other connection must see the cart
		self.addCleanup(delete_committed_cart, cart.name)
		# The placing transaction reads the cart, then the shopper's other tab commits a raise to 3.
		frappe.get_all("Commera Cart Line", filters={"parent": cart.name}, pluck="qty")
		commit_on_other_connection("update `tabCommera Cart Line` set qty = 3 where parent = %s", cart.name)

		from commera.platform.db import retry_on_deadlock

		clear_cart = (
			retry_on_deadlock(clear_ordered_cart) if frappe.db.db_type == "postgres" else clear_ordered_cart
		)
		clear_cart(
			frappe._dict(custom_guest_cart_key=cart_key, items=[{"item_code": "ZZ-SNAPSHOT-ITEM", "qty": 2}]),
			None,
		)

		self.assertEqual(frappe.get_all("Commera Cart Line", filters={"parent": cart.name}, pluck="qty"), [1])

	def set_adopt_cart_request(self, token: str):
		from werkzeug.test import EnvironBuilder
		from werkzeug.wrappers import Request

		from commera.checkout.guest import CART_TOKEN_HEADER

		if hasattr(frappe.local, "request"):
			self.addCleanup(setattr, frappe.local, "request", frappe.local.request)
		else:
			self.addCleanup(delattr, frappe.local, "request")
		if hasattr(frappe.local, "cookie_manager"):
			self.addCleanup(setattr, frappe.local, "cookie_manager", frappe.local.cookie_manager)
		else:
			self.addCleanup(delattr, frappe.local, "cookie_manager")
		frappe.local.request = Request(
			EnvironBuilder(
				path="/api/v2/method/commera.api.storefront.cart.adopt_cart",
				headers={CART_TOKEN_HEADER: token},
			).get_environ()
		)
		frappe.local.cookie_manager = CookieManager()

	def make_committed_guest_cart(self):
		from frappe.utils.data import sha256_hash

		from commera.tests import get_test_item

		frappe.db.rollback()
		if frappe.db.db_type == "mariadb":
			frappe.db.sql("SET SESSION innodb_snapshot_isolation = ON")
			self.addCleanup(frappe.db.sql, "SET SESSION innodb_snapshot_isolation = DEFAULT")
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.cache.delete_keys("rl:*127.0.0.1*")
		item_code = get_test_item()
		token = frappe.generate_hash(length=32)
		cart_key = sha256_hash(token)
		cart = frappe.get_doc(
			{
				"doctype": "Commera Cart",
				"cart_key": cart_key,
				"lines": [{"item_code": item_code, "qty": 2, "selected": 1}],
			}
		)
		cart.flags.update({"ignore_validate": True, "ignore_links": True})
		cart.insert(ignore_permissions=True)
		return cart.name, token, cart_key, item_code

	def test_adopt_cart_retries_when_guest_cart_changes_concurrently(self):
		from commera.api.storefront.cart import adopt_cart
		from commera.tests.test_order_access import make_website_user

		cart_name, token, cart_key, item_code = self.make_committed_guest_cart()
		shopper = make_website_user()
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # another connection edits the guest cart
		self.addCleanup(delete_committed_cart_and_shopper, cart_name, shopper)

		self.set_adopt_cart_request(token)
		frappe.set_user(shopper)
		# Open this request's snapshot before another tab updates the guest cart.
		frappe.get_all("Commera Cart", filters={"name": cart_name}, pluck="revision")
		commit_on_other_connection(
			"update `tabCommera Cart` set revision = revision + 1 where name = %s", cart_name
		)
		commit_on_other_connection("update `tabCommera Cart Line` set qty = 3 where parent = %s", cart_name)

		adopted = adopt_cart()

		self.assertEqual([(line["item_code"], line["qty"]) for line in adopted["lines"]], [(item_code, 3)])
		self.assertFalse(frappe.db.exists("Commera Cart", {"cart_key": cart_key}))

	def test_adopt_cart_does_not_steal_a_guest_cart_already_adopted_by_another_shopper(self):
		from commera.api.storefront.cart import adopt_cart
		from commera.tests.test_order_access import make_website_user

		cart_name, token, cart_key, _item_code = self.make_committed_guest_cart()
		shopper_a = make_website_user()
		shopper_b = make_website_user()
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # another shopper adopts the cart
		self.addCleanup(delete_committed_cart_and_shopper, cart_name, shopper_a)
		self.addCleanup(delete_committed_cart_and_shopper, cart_name, shopper_b)

		self.set_adopt_cart_request(token)
		frappe.set_user(shopper_b)
		# Open shopper B's snapshot before shopper A adopts the shared guest cart token.
		self.assertEqual(frappe.db.get_value("Commera Cart", {"cart_key": cart_key}, "name"), cart_name)
		commit_on_other_connection(
			"update `tabCommera Cart` set `user` = %s, cart_key = null where name = %s",
			shopper_a,
			cart_name,
		)

		self.assertIsNone(adopt_cart())
		self.assertFalse(frappe.db.exists("Commera Cart", {"user": shopper_b}))
		frappe.db.rollback()
		self.assertEqual(
			frappe.db.get_value("Commera Cart", cart_name, ["user", "cart_key"]),
			(shopper_a, None),
		)


def commit_on_other_connection(query: str, *values):
	connection = frappe.database.get_db(
		socket=frappe.conf.db_socket,
		host=frappe.conf.db_host,
		port=frappe.conf.db_port,
		user=frappe.conf.db_user or frappe.conf.db_name,
		password=frappe.conf.db_password,
		cur_db_name=frappe.conf.db_name,
	)
	connection.connect()
	connection.sql(query, values)
	connection.commit()
	connection.close()


def delete_committed_cart(cart_name: str):
	frappe.db.rollback()
	frappe.db.delete("Commera Cart Line", {"parent": cart_name})
	frappe.db.delete("Commera Cart", {"name": cart_name})
	frappe.db.commit()  # nosemgrep: frappe-manual-commit  # undoes the committed test cart


def delete_committed_cart_and_shopper(cart_name: str, shopper: str):
	frappe.db.rollback()
	frappe.set_user("Administrator")
	for name in set([cart_name, *frappe.get_all("Commera Cart", filters={"user": shopper}, pluck="name")]):
		frappe.db.delete("Commera Cart Line", {"parent": name})
		frappe.db.delete("Commera Cart", {"name": name})
	for contact in frappe.get_all("Contact", filters={"user": shopper}, pluck="name"):
		frappe.delete_doc("Contact", contact, force=True, ignore_permissions=True)
	frappe.delete_doc("User", shopper, force=True, ignore_permissions=True)
	frappe.db.commit()  # nosemgrep: frappe-manual-commit  # undoes committed test records


def list_items(*item_codes: str):
	for item_code in item_codes:
		list_item(item_code)


def list_item(item_code: str):
	if frappe.db.exists("Color Size Item", {"item_code": item_code}):
		return
	variant = frappe.get_doc(
		{
			"doctype": "Style Attribute Variant",
			"name": f"ZZ-CART-{frappe.generate_hash(length=8)}",
			"item_style": item_code,
			"attribute_value": "Red",
			"display_name": "ZZ Cart Variant",
			"is_published": 1,
		}
	)
	variant.db_insert()
	frappe.get_doc(
		{
			"doctype": "Color Size Item",
			"name": frappe.generate_hash(length=10),
			"parent": variant.name,
			"parenttype": "Style Attribute Variant",
			"parentfield": "sizes",
			"size": "S",
			"item_code": item_code,
		}
	).db_insert()
