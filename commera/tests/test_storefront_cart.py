import time
from urllib.parse import parse_qs, urlsplit

import frappe
from frappe.auth import CookieManager
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request

from commera.api.storefront.cart import (
	CHECKOUT_CODE_PREFIX,
	add_lines,
	adopt_cart,
	adopt_checkout_cart,
	claim_checkout_cart,
	get_cart,
	get_checkout_url,
	open_checkout,
	remove_lines,
	set_lines,
	update_lines,
)
from commera.api.storefront.checkout import set_addresses
from commera.checkout.guest import CART_TOKEN_HEADER, GUEST_CART_COOKIE
from commera.commera.doctype.commera_cart.commera_cart import clear_ordered_cart, get_session_cart
from commera.sdk import cart as cart_sdk
from commera.sdk.cart import CartChangedError
from commera.sdk.types import CartLineProduct, PricedCart, PricedCartLine
from commera.tests.test_content_translation import use_storefront_language
from commera.tests.test_localization import use_storefront_languages
from commera.tests.test_order_access import make_website_user
from commera.tests.test_product_details import ProductDetailPriceTestCase
from commera.tests.test_sdk_checkout import BILLING_ADDRESS


class TestStorefrontCart(ProductDetailPriceTestCase):
	def setUp(self):
		super().setUp()
		self.addCleanup(frappe.set_user, "Administrator")
		use_storefront_languages(self, "en", published=("en", "ar"))
		self.route = self.make_priced_variant("CART", default_rate=40, sale_rate=30)
		self.item_code = frappe.db.get_value(
			"Color Size Item",
			{"parent": frappe.db.get_value("Style Attribute Variant", {"route": self.route})},
			"item_code",
		)
		frappe.get_doc(
			{"doctype": "Bin", "item_code": self.item_code, "warehouse": self.warehouse, "actual_qty": 10}
		).insert(ignore_permissions=True)
		# Every direct call shares one rate-limit counter for this IP, and it outlives the test.
		frappe.cache.delete_keys("rl:*127.0.0.1*")
		self.token = frappe.generate_hash(length=32)
		self.send_token(self.token)

	def send_token(
		self,
		token: str | None,
		user: str = "Guest",
		path: str = "/api/v2/method/commera.api.storefront.cart.get_cart",
	):
		if not hasattr(frappe.local, "request"):
			self.addCleanup(delattr, frappe.local, "request")
		headers = {CART_TOKEN_HEADER: token} if token else {}
		frappe.local.request = Request(EnvironBuilder(path=path, headers=headers).get_environ())
		frappe.local.request_ip = "127.0.0.1"
		frappe.local.cookie_manager = CookieManager()
		frappe.set_user(user)

	def test_added_lines_carry_their_product(self):
		cart = add_lines([{"item_code": self.item_code, "qty": 2}])

		line = cart["lines"][0]
		self.assertEqual((line["qty"], line["rate"]), (2, 30))
		self.assertEqual(line["product"]["handle"], self.route)
		attribute_value = frappe.db.get_value(
			"Style Attribute Variant", {"route": self.route}, "attribute_value"
		)
		self.assertEqual(line["product"]["variant_title"], f"{attribute_value} · M")
		self.assertEqual(cart["total_quantity"], 2)
		for result, shape in ((cart, PricedCart), (line, PricedCartLine), (line["product"], CartLineProduct)):
			self.assertTrue(shape.__required_keys__ <= set(result))
			self.assertTrue(set(result) <= shape.__required_keys__ | shape.__optional_keys__)

	def test_lines_carry_the_quantity_left_in_stock(self):
		self.assertEqual(
			add_lines([{"item_code": self.item_code, "qty": 2}])["lines"][0]["quantity_available"], 10
		)

		frappe.db.set_value("Item", self.item_code, "is_stock_item", 0)

		self.assertIsNone(get_cart()["lines"][0]["quantity_available"])

	def test_a_quantity_above_the_stock_is_refused_and_the_line_keeps_its_quantity(self):
		line_id = add_lines([{"item_code": self.item_code, "qty": 2}])["lines"][0]["line_id"]
		frappe.db.set_value(
			"Bin", {"item_code": self.item_code, "warehouse": self.warehouse}, "actual_qty", 2
		)

		with self.assertRaisesRegex(frappe.ValidationError, "Requested: 3, In Stock: 2"):
			update_lines([{"line_id": line_id, "qty": 3}])
		with self.assertRaisesRegex(frappe.ValidationError, "Requested: 3, In Stock: 2"):
			add_lines([{"item_code": self.item_code, "qty": 1}])

		self.assertEqual([line["qty"] for line in get_cart()["lines"]], [2])

	def set_on_hand(self, quantity: float):
		frappe.db.set_value(
			"Bin", {"item_code": self.item_code, "warehouse": self.warehouse}, "actual_qty", quantity
		)

	def start_checkout(self):
		frappe.db.set_single_value("Commera Settings", "allow_guest_checkout", 1)
		frappe.clear_document_cache("Commera Settings", "Commera Settings")
		return set_addresses(BILLING_ADDRESS, email="zz-guest@example.com")

	def get_checkout_refusal(self) -> str:
		with self.assertRaises(frappe.ValidationError) as refusal:
			self.start_checkout()
		message = str(refusal.exception)
		self.assertNotIn(self.item_code, message)
		return message

	def test_checkout_names_the_product_when_stock_fell_under_the_cart(self):
		title = f"Display {self.route} - M"
		frappe.set_user("Administrator")
		shopper = make_website_user()
		for user in ("Guest", shopper):
			self.set_on_hand(10)
			self.send_token(self.token, user)
			add_lines([{"item_code": self.item_code, "qty": 5}])
			for on_hand, left in ((1, 1), (0, 0), (-2, 0)):
				with self.subTest(user=user, on_hand=on_hand):
					self.set_on_hand(on_hand)
					line = get_cart()["lines"][0]
					self.assertEqual((line["qty"], line["quantity_available"]), (5, on_hand))
					self.assertIn(f"{title} - Requested: 5, In Stock: {left}", self.get_checkout_refusal())

	def test_checkout_names_the_product_in_the_shopper_language(self):
		add_lines([{"item_code": self.item_code, "qty": 2}])
		self.set_on_hand(1)
		frappe.get_doc(
			{
				"doctype": "Translation",
				"language": "ar",
				"source_text": f"Display {self.route}",
				"translated_text": "قميص قطني",
			}
		).insert(ignore_permissions=True)

		self.addCleanup(setattr, frappe.local, "lang", frappe.local.lang)
		frappe.local.lang = "ar"
		use_storefront_language(self, "ar")

		self.assertIn("قميص قطني - M - المطلوب: 2، المتوفر: 1", self.get_checkout_refusal())

	def test_two_lines_of_one_item_are_named_once_with_their_total(self):
		for engraving in ("A", "B"):
			add_lines([{"item_code": self.item_code, "qty": 2, "attributes": {"engraving": engraving}}])
		self.set_on_hand(3)

		lines = get_cart()["lines"]

		self.assertEqual([(line["qty"], line["quantity_available"]) for line in lines], [(2, 3), (2, 3)])
		self.assertEqual(self.get_checkout_refusal().count("Requested: 4, In Stock: 3"), 1)

	def test_an_item_without_stock_keeping_checks_out_above_its_stock(self):
		add_lines([{"item_code": self.item_code, "qty": 5}])
		self.set_on_hand(0)
		frappe.db.set_value("Item", self.item_code, "is_stock_item", 0)

		self.assertIsNone(get_cart()["lines"][0]["quantity_available"])
		self.assertEqual(self.start_checkout()["summary"]["total"], 150)

	def test_an_item_no_product_sells_is_refused(self):
		frappe.set_user("Administrator")
		unlisted = self.make_item("UNLISTED")
		self.send_token(self.token)

		with self.assertRaisesRegex(frappe.ValidationError, "is not for sale"):
			add_lines([{"item_code": unlisted, "qty": 1}])

	def test_a_template_item_is_refused(self):
		frappe.set_user("Administrator")
		template = self.make_item("TEMPLATE")
		frappe.db.set_value("Style Attribute Variant", {"route": self.route}, "item_style", template)
		self.send_token(self.token)

		with self.assertRaisesRegex(frappe.ValidationError, "is not for sale"):
			cart_sdk.add_lines([{"item_code": template, "qty": 1}])

	def test_adding_a_negative_or_zero_quantity_is_refused(self):
		add_lines([{"item_code": self.item_code, "qty": 3}])

		for qty in (-2, 0):
			with self.subTest(qty=qty), self.assertRaises(frappe.ValidationError):
				add_lines([{"item_code": self.item_code, "qty": qty}])

		self.assertEqual([line["qty"] for line in get_cart()["lines"]], [3])

	def test_the_line_cap_is_named_without_a_row_number(self):
		frappe.db.set_single_value("Commera Settings", "max_cart_line_quantity", 2)
		frappe.clear_document_cache("Commera Settings", "Commera Settings")
		line_id = add_lines([{"item_code": self.item_code, "qty": 2}])["lines"][0]["line_id"]

		with self.assertRaises(frappe.ValidationError) as refusal:
			update_lines([{"line_id": line_id, "qty": 3}])

		self.assertEqual(str(refusal.exception), f"You can add at most 2 of {self.item_code} (requested 3).")

	def test_a_zero_quantity_removes_the_line(self):
		line_id = add_lines([{"item_code": self.item_code, "qty": 1}])["lines"][0]["line_id"]

		cart = update_lines([{"line_id": line_id, "qty": 0}])

		self.assertEqual(cart["lines"], [])
		self.assertEqual(get_cart()["total_quantity"], 0)

	def get_checkout_code(self) -> str:
		return parse_qs(urlsplit(get_checkout_url()["path"]).query)["code"][0]

	def test_the_checkout_path_keeps_the_storefront_language(self):
		add_lines([{"item_code": self.item_code, "qty": 1}])
		self.addCleanup(setattr, frappe.local, "lang", frappe.local.lang)
		frappe.local.lang = "ar"

		query = parse_qs(urlsplit(get_checkout_url()["path"]).query)
		self.assertEqual(query["_lang"], ["ar"])

	def test_set_lines_starts_a_cart_from_no_revision(self):
		cart = set_lines([{"item_code": self.item_code, "qty": 2}], None)

		self.assertEqual([(line["item_code"], line["qty"]) for line in cart["lines"]], [(self.item_code, 2)])

	def test_set_lines_keeps_listed_lines_adds_new_ones_and_drops_the_rest(self):
		other_item = self.make_other_item()
		cart = add_lines([{"item_code": self.item_code, "qty": 1}, {"item_code": other_item, "qty": 1}])
		kept = cart["lines"][0]["line_id"]

		cart = set_lines([{"line_id": kept, "qty": 3}], cart["revision"])
		self.assertEqual([(line["line_id"], line["qty"]) for line in cart["lines"]], [(kept, 3)])

		cart = set_lines([{"item_code": other_item, "qty": 2}], cart["revision"])
		self.assertEqual([(line["item_code"], line["qty"]) for line in cart["lines"]], [(other_item, 2)])

	def test_set_lines_with_a_stale_revision_changes_nothing(self):
		cart = add_lines([{"item_code": self.item_code, "qty": 1}])

		for revision in (cart["revision"] - 1, None):
			with self.subTest(revision=revision), self.assertRaises(CartChangedError):
				set_lines([], revision)
		self.assertEqual(get_cart()["lines"][0]["qty"], 1)
		self.assertEqual(get_cart()["revision"], cart["revision"])

	def test_a_placed_order_makes_an_earlier_replacement_stale(self):
		cart = add_lines([{"item_code": self.item_code, "qty": 1}])
		quotation = frappe._dict(custom_guest_cart_key=get_session_cart().cart_key)

		clear_ordered_cart(quotation, None)

		self.assertEqual(get_cart()["version"], cart["version"])
		with self.assertRaises(CartChangedError):
			set_lines([{"item_code": self.item_code, "qty": 1}], cart["revision"])
		self.assertEqual(get_cart()["lines"], [])

	def test_set_lines_refuses_an_unknown_line_and_an_item_not_for_sale(self):
		frappe.set_user("Administrator")
		unlisted = self.make_item("UNLISTED-SET")
		self.send_token(self.token)
		cart = add_lines([{"item_code": self.item_code, "qty": 1}])

		with self.assertRaises(frappe.DoesNotExistError):
			set_lines([{"line_id": "no-such-line", "qty": 1}], cart["revision"])
		with self.assertRaisesRegex(frappe.ValidationError, "is not for sale"):
			set_lines([{"item_code": unlisted, "qty": 1}], cart["revision"])

	def test_set_lines_drops_a_kept_line_at_zero_and_refuses_a_new_one(self):
		cart = add_lines([{"item_code": self.item_code, "qty": 2}])
		line_id = cart["lines"][0]["line_id"]

		with self.assertRaisesRegex(frappe.ValidationError, "new line 1 or more"):
			set_lines([{"item_code": self.item_code, "qty": 0}], cart["revision"])
		with self.assertRaisesRegex(frappe.ValidationError, "qty for every line"):
			set_lines([{"line_id": line_id}], cart["revision"])

		self.assertEqual(set_lines([{"line_id": line_id, "qty": 0}], cart["revision"])["lines"], [])

	def test_a_stale_first_write_sets_no_cart_cookie(self):
		self.send_token(None)

		with self.assertRaises(CartChangedError):
			set_lines([{"item_code": self.item_code, "qty": 1}], 5)
		self.assertNotIn(GUEST_CART_COOKIE, frappe.local.cookie_manager.cookies)

	def test_set_lines_to_nothing_without_a_cart_makes_none(self):
		self.assertIsNone(set_lines([], None))
		self.assertIsNone(get_session_cart())

	def make_other_item(self) -> str:
		frappe.set_user("Administrator")
		route = self.make_priced_variant("CARTB", default_rate=20, sale_rate=None)
		item_code = frappe.db.get_value(
			"Color Size Item",
			{"parent": frappe.db.get_value("Style Attribute Variant", {"route": route})},
			"item_code",
		)
		frappe.get_doc(
			{"doctype": "Bin", "item_code": item_code, "warehouse": self.warehouse, "actual_qty": 10}
		).insert(ignore_permissions=True)
		self.send_token(self.token)
		return item_code

	def test_a_checkout_code_moves_the_cart_to_a_new_browser_token_once(self):
		add_lines([{"item_code": self.item_code, "qty": 1}])
		code = self.get_checkout_code()
		self.send_token("unused-browser-token-0000000000000000")

		open_checkout(code)

		self.assertEqual(frappe.local.response["location"], f"/storefront-cart?code={code}")
		self.assertNotIn(GUEST_CART_COOKIE, frappe.local.cookie_manager.cookies)
		self.assertTrue(frappe.cache.get_value(f"{CHECKOUT_CODE_PREFIX}{code}"))
		claim_checkout_cart(code)

		browser_token = frappe.local.cookie_manager.cookies[GUEST_CART_COOKIE]["value"]
		self.assertNotIn(browser_token, (self.token, "unused-browser-token-0000000000000000"))
		self.assertEqual(frappe.local.response["location"], "/cart/checkout")
		self.assertTrue(
			frappe.db.exists("Commera Cart", {"cart_key": frappe.utils.sha256_hash(browser_token)})
		)
		claim_checkout_cart(code)
		self.assertEqual(frappe.local.response["location"], "/cart")

		self.send_token(self.token)
		self.assertIsNone(get_cart())

	def test_a_signed_in_browser_merges_the_storefront_cart_only_once_confirmed(self):
		add_lines([{"item_code": self.item_code, "qty": 3}])
		code = self.get_checkout_code()
		self.send_token(None, user=make_website_user())

		open_checkout(code)

		self.assertEqual(frappe.local.response["location"], f"/storefront-cart?code={code}")
		claim_checkout_cart(code)
		self.assertEqual(frappe.local.response["location"], f"/storefront-cart?code={code}")
		self.assertIsNone(get_session_cart())
		adopt_checkout_cart(code)
		self.assertEqual(
			[(row.item_code, row.qty) for row in get_session_cart().lines], [(self.item_code, 3)]
		)
		self.assertFalse(frappe.cache.get_value(f"{CHECKOUT_CODE_PREFIX}{code}"))

	def test_an_expired_checkout_code_opens_the_cart(self):
		add_lines([{"item_code": self.item_code, "qty": 1}])
		code = self.get_checkout_code()
		key = f"{CHECKOUT_CODE_PREFIX}{code}"
		frappe.cache.set_value(key, {**frappe.cache.get_value(key), "expires_at": 0}, expires_in_sec=60)
		self.send_token(None)

		open_checkout(code)

		self.assertEqual(frappe.local.response["location"], "/cart")
		self.assertNotIn(GUEST_CART_COOKIE, frappe.local.cookie_manager.cookies)
		use_storefront_language(self, "ar")
		open_checkout(code)
		self.assertEqual(frappe.local.response["location"], "/ar/cart")

	def test_a_signed_in_checkout_code_leaves_time_to_sign_in_but_never_extends(self):
		self.send_token(None, user=make_website_user())
		add_lines([{"item_code": self.item_code, "qty": 1}])
		code = self.get_checkout_code()
		key = f"{CHECKOUT_CODE_PREFIX}{code}"
		expires_at = frappe.cache.get_value(key)["expires_at"]
		self.assertAlmostEqual(expires_at - time.time(), 15 * 60, delta=5)

		for _visit in range(2):
			self.send_token(None)
			open_checkout(code)

		self.assertEqual(frappe.cache.get_value(key)["expires_at"], expires_at)

	def test_lines_that_are_not_a_list_of_objects_are_refused(self):
		for lines in (None, "", "not json", '{"item_code": "x"}', "[1, 2]", ["x"]):
			with self.subTest(lines=lines):
				with self.assertRaisesRegex(frappe.ValidationError, "list of objects"):
					add_lines(lines)
				with self.assertRaisesRegex(frappe.ValidationError, "list of objects"):
					update_lines(lines)
		for line_ids in (None, "x", "[1]", [{"line_id": "x"}]):
			with self.subTest(line_ids=line_ids):
				with self.assertRaisesRegex(frappe.ValidationError, "list of strings"):
					remove_lines(line_ids)

	def test_checkout_needs_a_cart(self):
		with self.assertRaises(frappe.DoesNotExistError):
			get_checkout_url()

	def test_a_signed_in_shopper_adopts_the_guest_cart_of_the_token(self):
		add_lines([{"item_code": self.item_code, "qty": 2}])
		self.send_token(self.token, user=make_website_user())

		cart = adopt_cart()

		self.assertEqual([(line["item_code"], line["qty"]) for line in cart["lines"]], [(self.item_code, 2)])
		self.assertFalse(frappe.db.exists("Commera Cart", {"cart_key": frappe.utils.sha256_hash(self.token)}))

	def test_adopting_needs_the_cart_token(self):
		self.send_token(None, user="Administrator")

		with self.assertRaisesRegex(frappe.ValidationError, "cart token"):
			adopt_cart()

	def test_a_signed_in_checkout_code_opens_only_in_a_browser_of_the_same_shopper(self):
		shopper = make_website_user()
		self.send_token(None, user=shopper)
		add_lines([{"item_code": self.item_code, "qty": 1}])
		path = get_checkout_url()["path"]
		code = parse_qs(urlsplit(path).query)["code"][0]

		for browser_user in ("Guest", make_website_user()):
			with self.subTest(browser_user):
				self.send_token(None, user=browser_user, path=path)
				open_checkout(code)
				location = urlsplit(frappe.local.response["location"])
				self.assertEqual(location.path, "/storefront-login")
				self.assertEqual(parse_qs(location.query), {"prompt": ["login"], "redirect-to": [path]})

		self.send_token(None, user=shopper, path=path)
		open_checkout(code)
		self.assertEqual(frappe.local.response["location"], "/cart?checkout=1")
