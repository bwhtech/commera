# Copyright (c) 2026, company@bwhstudios.com and Contributors
# Real-DB integration tests for gift card Storefront SDK and HTTP API contracts (#946).

from __future__ import annotations

from contextlib import contextmanager
from unittest.mock import patch

import frappe
from bwh_payments_core.connectors.stripe.stub import StubStripeClient
from frappe.auth import CookieManager
from frappe.tests import IntegrationTestCase
from frappe.utils.data import add_days, flt, today
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request

from commera.api.storefront import cart as cart_api
from commera.api.storefront import checkout as checkout_api
from commera.checkout.approval import get_checkout_version
from commera.checkout.quotation import get_cart_quotation
from commera.checkout.refusals import CheckoutPriceChangedError
from commera.commera.doctype.commera_cart.commera_cart import get_session_cart
from commera.customers.party import get_party
from commera.discounts.codes import add_code
from commera.gift_cards import ledger
from commera.gift_cards.accounting import ensure_gift_card_accounting
from commera.gift_cards.products import create_gift_card_product
from commera.gift_cards.redemption import INVALID_GIFT_CARD_MESSAGE
from commera.platform.compat import get_company_account

disable_gift_card = ledger.disable
freeze_gift_card = ledger.freeze
issue_gift_card = ledger.issue
from commera.checkout.guest import CART_TOKEN_HEADER
from commera.platform.store_config import get_store_company, get_store_currency
from commera.sdk import cart as cart_sdk
from commera.sdk import checkout as checkout_sdk
from commera.sdk.types import AppliedCodeCart, AppliedGiftCard, CheckoutState, PricedCart
from commera.tests import test_cart_checkout, test_plugin_events
from commera.tests.test_admin_orders import ensure_fiscal_year
from commera.tests.test_market_payment_methods import make_gateway
from commera.tests.test_sdk_checkout import BILLING_ADDRESS

TEST_GATEWAY = "ZZ GC SDK Gateway"


class GiftCardStorefrontSdkBase(IntegrationTestCase):
	create_shopper = test_cart_checkout.TestCartCheckout.create_shopper
	create_item = test_cart_checkout.TestCartCheckout.create_item
	list_item = test_plugin_events.TestPluginEvents.list_item

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		ensure_fiscal_year()
		settings = frappe.get_cached_doc("Commera Settings")
		cls.company = get_store_company()
		cls.currency = get_store_currency(cls.company)
		cls.default_price_list = settings.get_default_price_list()
		cls.sale_price_list = settings.get_sale_price_list()
		cls.warehouse = settings.ecommerce_warehouse

	def setUp(self):
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(frappe.clear_document_cache, "Commera Settings", "Commera Settings")
		self.addCleanup(
			frappe.clear_document_cache, "Commera Gift Card Settings", "Commera Gift Card Settings"
		)
		frappe.set_user("Administrator")
		frappe.cache.delete_keys("rl:*127.0.0.1*")
		self.enable_gift_cards()
		self.shopper = self.create_shopper()
		self.other_shopper = self.create_shopper()
		self.item = self.create_item(sale_rate=100.0)
		self.list_item(self.item)
		frappe.db.set_single_value("Commera Settings", "shipping_rule", None)
		frappe.db.set_single_value("Commera Settings", "allow_guest_checkout", 1)
		frappe.clear_document_cache("Commera Settings", "Commera Settings")

	def enable_gift_cards(self, **overrides):
		accounts = ensure_gift_card_accounting(self.company)
		settings = frappe.get_doc("Commera Gift Card Settings")
		settings.enabled = 1
		settings.enable_public_balance_checker = 1
		settings.liability_account = accounts["liability_account"]
		settings.promotional_expense_account = accounts["promotional_expense_account"]
		settings.breakage_income_account = accounts["breakage_income_account"]
		settings.tax_exempt_item_tax_template = accounts["tax_exempt_item_tax_template"]
		settings.max_cards_per_order = 5
		settings.allow_gift_card_purchase_with_gift_card = 0
		settings.post_gl_on_manual_issue = 0
		for field, value in overrides.items():
			settings.set(field, value)
		settings.save(ignore_permissions=True)
		frappe.clear_document_cache("Commera Gift Card Settings", "Commera Gift Card Settings")
		return accounts

	def use_http_request(
		self,
		*,
		user: str = "Guest",
		token: str | None = None,
		path: str = "/api/v2/method/commera.api.storefront.cart.get_cart",
		ip: str = "127.0.0.1",
	):
		if not hasattr(frappe.local, "request"):
			self.addCleanup(delattr, frappe.local, "request")
		if not hasattr(frappe.local, "response_headers"):
			self.addCleanup(delattr, frappe.local, "response_headers")
		headers = {CART_TOKEN_HEADER: token} if token else {}
		frappe.local.request = Request(EnvironBuilder(path=path, headers=headers).get_environ())
		frappe.local.request_ip = ip
		frappe.local.cookie_manager = CookieManager()
		frappe.local.response_headers = {}
		frappe.set_user(user)

	def issue_card(self, value: float, *, currency: str | None = None, **kwargs) -> tuple[str, str]:
		previous_user = frappe.session.user
		frappe.set_user("Administrator")
		try:
			result = issue_gift_card(
				initial_value=value,
				currency=currency or self.currency,
				company=self.company,
				**kwargs,
			)
			return result["gift_card"]["name"], result["code"]
		finally:
			frappe.set_user(previous_user)

	def make_order_discount(self, amount: float) -> str:
		previous_user = frappe.session.user
		frappe.set_user("Administrator")
		try:
			discount = frappe.get_doc(
				{
					"doctype": "Commera Discount",
					"title": f"ZZ SDK Discount {frappe.generate_hash(length=6)}",
					"method": "Code",
					"discount_type": "Amount Off Order",
					"value_type": "Fixed Amount",
					"value": amount,
					"starts_on": add_days(today(), -1),
					"ends_on": add_days(today(), 10),
					"enabled": 1,
				}
			).insert(ignore_permissions=True)
			code = f"SAVE{frappe.generate_hash(length=6).upper()}"
			add_code(discount.name, code)
			return code
		finally:
			frappe.set_user(previous_user)

	def make_gift_card_variant(self) -> str:
		previous_user = frappe.session.user
		frappe.set_user("Administrator")
		try:
			created = create_gift_card_product(
				title=f"ZZ SDK Gift Card {frappe.generate_hash(length=6)}",
				denominations=[50.0, 100.0],
				publish=1,
			)
			return created["variants"][0]["item_code"]
		finally:
			frappe.set_user(previous_user)

	def assert_shape(self, result: dict, shape, *, exact: bool = False):
		keys = set(result)
		self.assertTrue(shape.__required_keys__ <= keys, f"Missing keys: {shape.__required_keys__ - keys}")
		allowed = shape.__required_keys__ | shape.__optional_keys__
		self.assertTrue(keys <= allowed, f"Unexpected keys: {keys - allowed}")
		if exact:
			self.assertEqual(keys, allowed)


class TestStorefrontCartGiftCardApi(GiftCardStorefrontSdkBase):
	def test_cart_http_and_sdk_apply_code_and_remove_gift_card(self):
		for endpoint_name in ("apply_code", "remove_gift_card"):
			fn = getattr(cart_api, endpoint_name)
			self.assertIn(fn, frappe.whitelisted)
			self.assertIn(fn, frappe.guest_methods)
			self.assertEqual(list(frappe.allowed_http_methods_for_whitelisted_func[fn]), ["POST"])
		self.assertFalse(hasattr(cart_api, "add_gift_card"))
		self.assertFalse(hasattr(cart_sdk, "add_gift_card"))

		discount_code = self.make_order_discount(20.0)
		card_name, card_code = self.issue_card(60.0)
		token = frappe.generate_hash(length=32)
		self.use_http_request(user="Guest", token=token)

		cart = cart_api.add_lines([{"item_code": self.item, "qty": 2}])
		self.assert_shape(cart, PricedCart)
		self.assertFalse(cart["digital_only"])
		self.assertFalse(cart["contains_gift_card"])

		discount_cart = cart_api.apply_code(discount_code)
		self.assert_shape(discount_cart, AppliedCodeCart)
		self.assertEqual(discount_cart["applied_kind"], "discount")
		self.assertEqual(flt(discount_cart["total"], 2), 180.0)

		gift_card_cart = cart_api.apply_code(card_code)
		self.assert_shape(gift_card_cart, AppliedCodeCart)
		self.assertEqual(gift_card_cart["applied_kind"], "gift_card")
		self.assertEqual(flt(gift_card_cart["gift_card_total"], 2), 60.0)
		self.assertEqual(flt(gift_card_cart["amount_due"], 2), 120.0)
		self.assertEqual(len(gift_card_cart["applied_gift_cards"]), 1)
		applied = gift_card_cart["applied_gift_cards"][0]
		self.assert_shape(applied, AppliedGiftCard, exact=True)
		self.assertEqual(applied["gift_card"], card_name)
		self.assertNotIn(card_code, frappe.as_json(gift_card_cart))

		after_remove = cart_api.remove_gift_card(card_name)
		self.assert_shape(after_remove, PricedCart)
		self.assertEqual(after_remove["applied_gift_cards"], [])
		self.assertEqual(flt(after_remove["gift_card_total"], 2), 0.0)
		self.assertEqual(flt(after_remove["amount_due"], 2), 180.0)

		readded = cart_api.apply_code(card_code, kind="gift_card")
		self.assertEqual(flt(readded["gift_card_total"], 2), 60.0)
		self.assertEqual(readded["applied_kind"], "gift_card")

		# Direct Python SDK wrappers work identically.
		removed_via_sdk = cart_sdk.remove_gift_card(card_name)
		self.assertEqual(removed_via_sdk["applied_gift_cards"], [])
		added_via_sdk = cart_sdk.apply_code(card_code, kind="gift_card")
		self.assertEqual(flt(added_via_sdk["gift_card_total"], 2), 60.0)

	def test_priced_cart_and_checkout_state_expose_gift_card_and_digital_flags(self):
		gc_item = self.make_gift_card_variant()
		card_name, card_code = self.issue_card(40.0)

		frappe.set_user(self.shopper)
		digital_cart = cart_sdk.add_lines([{"item_code": gc_item, "qty": 1}])
		self.assert_shape(digital_cart, PricedCart)
		self.assertTrue(digital_cart["digital_only"])
		self.assertTrue(digital_cart["contains_gift_card"])

		digital_state = checkout_sdk.set_addresses(BILLING_ADDRESS)
		self.assert_shape(digital_state, CheckoutState, exact=True)
		self.assertTrue(digital_state["digital_only"])
		self.assertTrue(digital_state["contains_gift_card"])
		self.assertEqual(digital_state["applied_gift_cards"], [])
		self.assertEqual(flt(digital_state["gift_card_total"], 2), 0.0)

		# Switch to a physical cart and apply a gift card; verify CheckoutState mirrors masked tender fields.
		cart_sdk.set_lines([{"item_code": self.item, "qty": 1}], digital_cart["revision"])
		cart_sdk.apply_code(card_code, kind="gift_card")
		state = checkout_sdk.set_addresses(BILLING_ADDRESS)
		self.assert_shape(state, CheckoutState, exact=True)
		self.assertFalse(state["digital_only"])
		self.assertFalse(state["contains_gift_card"])
		self.assertEqual(flt(state["gift_card_total"], 2), 40.0)
		self.assertEqual(flt(state["amount_due"], 2), 60.0)
		self.assertEqual(len(state["applied_gift_cards"]), 1)
		self.assertEqual(state["applied_gift_cards"][0]["gift_card"], card_name)
		self.assertNotIn(card_code, frappe.as_json(state))
		self.assertEqual(checkout_api.get()["gift_card_total"], 40.0)

	def test_checkout_state_says_why_cash_on_delivery_is_refused(self):
		gc_item = self.make_gift_card_variant()
		_card_name, card_code = self.issue_card(40.0)
		self.set_cod_enabled(1)
		frappe.set_user(self.shopper)
		cart_sdk.add_lines([{"item_code": self.item, "qty": 1}])
		self.assertIsNone(checkout_sdk.set_addresses(BILLING_ADDRESS)["cod_refusal_reason"])

		cart = cart_sdk.apply_code(card_code, kind="gift_card")
		self.assertEqual(
			checkout_sdk.set_addresses(BILLING_ADDRESS)["cod_refusal_reason"],
			"Cash on delivery is not available when paying with a gift card.",
		)
		self.set_cod_enabled(0)
		self.assertIsNone(checkout_sdk.get()["cod_refusal_reason"])

		self.set_cod_enabled(1)
		cart = cart_sdk.remove_gift_card(cart["applied_gift_cards"][0]["gift_card"])
		cart_sdk.set_lines([{"item_code": gc_item, "qty": 1}], cart["revision"])
		self.assertEqual(
			checkout_sdk.set_addresses(BILLING_ADDRESS)["cod_refusal_reason"],
			"Cash on delivery is not available for orders containing gift cards.",
		)

	def set_cod_enabled(self, enabled: int):
		frappe.db.set_single_value("Commera Settings", "cod_enabled", enabled)
		frappe.clear_document_cache("Commera Settings", "Commera Settings")

	def test_cart_gift_card_endpoints_enforce_rate_limits(self):
		token = frappe.generate_hash(length=32)
		self.use_http_request(user="Guest", token=token, ip="127.0.0.2")
		frappe.cache.delete_keys("rl:*127.0.0.2*")
		cart_api.add_lines([{"item_code": self.item, "qty": 1}])
		self.use_http_request(
			user="Guest",
			token=token,
			path="/api/v2/method/commera.api.storefront.cart.apply_code",
			ip="127.0.0.2",
		)

		# apply_code is limited to 15 calls / 600s across both auto and gift_card kinds.
		for _index in range(15):
			with self.assertRaises(frappe.ValidationError):
				cart_api.apply_code("INVALID-CODE-9999", kind="gift_card")
		with self.assertRaises(frappe.RateLimitExceededError):
			cart_api.apply_code("INVALID-CODE-9999", kind="gift_card")


class TestStorefrontGiftCardBalanceApi(GiftCardStorefrontSdkBase):
	def test_check_balance_contract_anti_enumeration_settings_and_rate_limit(self):
		from commera import sdk
		from commera.api.storefront import gift_cards as gift_cards_api
		from commera.sdk.types import GiftCardBalance

		self.assertIn("gift_cards", sdk.__all__)
		fn = gift_cards_api.check_balance
		self.assertIn(fn, frappe.whitelisted)
		self.assertIn(fn, frappe.guest_methods)
		self.assertEqual(list(frappe.allowed_http_methods_for_whitelisted_func[fn]), ["POST"])
		self.assertTrue(getattr(fn, "read_only", False))

		expires_on = add_days(today(), 90)
		active_name, active_code = self.issue_card(125.0, expires_on=expires_on)
		frappe.db.set_value("Commera Gift Card", active_name, "reserved_amount", 25.0)
		disabled_name, disabled_code = self.issue_card(50.0)
		frozen_name, frozen_code = self.issue_card(50.0)
		_scheduled_name, scheduled_code = self.issue_card(
			50.0,
			send_to_recipient=1,
			recipient_email="future-recipient@example.com",
			send_on=add_days(today(), 5),
		)
		expired_name, expired_code = self.issue_card(75.0)
		exhausted_name, exhausted_code = self.issue_card(40.0)

		disable_gift_card(disabled_name, reason="Disabled for test")
		freeze_gift_card(frozen_name, reason="Frozen for test")
		frappe.db.set_value("Commera Gift Card", expired_name, "expires_on", add_days(today(), -2))
		frappe.db.set_value("Commera Gift Card", exhausted_name, {"balance": 0.0, "status": "Exhausted"})

		self.use_http_request(
			user="Guest",
			path="/api/v2/method/commera.api.storefront.gift_cards.check_balance",
			ip="127.0.0.10",
		)
		frappe.cache.delete_keys("rl:*127.0.0.10*")

		# Normalized lookup works with lowercase and stripped hyphens; balance subtracts active holds.
		from commera.sdk import format as format_sdk

		payload = gift_cards_api.check_balance(f"  {active_code.replace('-', '').lower()}  ")
		self.assert_shape(payload, GiftCardBalance, exact=True)
		self.assertEqual(flt(payload["balance"], 2), 100.0)
		self.assertEqual(flt(payload["initial_value"], 2), 125.0)
		self.assertEqual(payload["currency"], self.currency)
		self.assertEqual(payload["status"], "Active")
		self.assertEqual(payload["expires_on"], str(expires_on))
		self.assertEqual(payload["formatted_expires_on"], format_sdk.date(expires_on, "long"))
		self.assertEqual(payload["last_characters"], active_code.replace("-", "")[-4:])
		self.assertIn(payload["last_characters"], payload["masked_code"])
		self.assertNotIn(active_code, frappe.as_json(payload))
		self.assertTrue(payload["formatted_balance"])
		self.assertTrue(payload["formatted_initial_value"])

		# Exhausted and expired cards report their status and balance for shopper self-service.
		exhausted_payload = sdk.gift_cards.check_balance(exhausted_code)
		self.assertEqual(exhausted_payload["status"], "Exhausted")
		self.assertEqual(flt(exhausted_payload["balance"], 2), 0.0)
		self.assertIsNone(exhausted_payload["formatted_expires_on"])

		expired_payload = sdk.gift_cards.check_balance(expired_code)
		self.assertEqual(expired_payload["status"], "Expired")

		# Anti-enumeration: nonexistent, disabled, frozen, and scheduled cards raise identical refusal.
		refusals = []
		for candidate in ("NOPE-1111-2222-3333", disabled_code, frozen_code, scheduled_code):
			with self.assertRaises(frappe.ValidationError) as ctx:
				sdk.gift_cards.check_balance(candidate)
			refusals.append(str(ctx.exception))
		self.assertEqual(refusals, [INVALID_GIFT_CARD_MESSAGE] * 4)

		# Opt-in settings check: disabled checker or disabled gift cards refuse lookup.
		frappe.set_user("Administrator")
		self.enable_gift_cards(enable_public_balance_checker=0)
		frappe.set_user("Guest")
		with self.assertRaises(frappe.ValidationError):
			sdk.gift_cards.check_balance(active_code)

		frappe.set_user("Administrator")
		self.enable_gift_cards(enabled=0, enable_public_balance_checker=1)
		frappe.set_user("Guest")
		with self.assertRaises(frappe.ValidationError):
			sdk.gift_cards.check_balance(active_code)

		# Rate limit: 10 requests / 600s on check_balance.
		frappe.set_user("Administrator")
		self.enable_gift_cards(enabled=1, enable_public_balance_checker=1)
		self.use_http_request(
			user="Guest",
			path="/api/v2/method/commera.api.storefront.gift_cards.check_balance",
			ip="127.0.0.11",
		)
		frappe.cache.delete_keys("rl:*127.0.0.11*")
		for _index in range(10):
			with self.assertRaises(frappe.ValidationError):
				gift_cards_api.check_balance("NOPE-1111-2222-3333")
		with self.assertRaises(frappe.RateLimitExceededError):
			gift_cards_api.check_balance("NOPE-1111-2222-3333")


class TestStorefrontMyGiftCardsApi(GiftCardStorefrontSdkBase):
	def test_list_my_gift_cards_requires_auth_and_scopes_strictly_to_shopper(self):
		from commera.api.storefront import gift_cards as gift_cards_api
		from commera.gift_cards.ledger import debit as debit_gift_card
		from commera.sdk import gift_cards as gift_cards_sdk
		from commera.sdk.types import ShopperGiftCard, ShopperGiftCardTransaction

		fn = gift_cards_api.list_my_gift_cards
		self.assertIn(fn, frappe.whitelisted)
		self.assertNotIn(fn, frappe.guest_methods)
		allowed_methods = set(frappe.allowed_http_methods_for_whitelisted_func[fn])
		self.assertIn("GET", allowed_methods)
		self.assertNotIn("POST", allowed_methods)
		self.assertTrue(getattr(fn, "read_only", False))

		# Guest is refused.
		self.use_http_request(
			user="Guest", path="/api/v2/method/commera.api.storefront.gift_cards.list_my_gift_cards"
		)
		with self.assertRaises(frappe.PermissionError):
			gift_cards_api.list_my_gift_cards()

		frappe.set_user(self.shopper)
		shopper_party = get_party(self.shopper)
		frappe.set_user(self.other_shopper)
		other_party = get_party(self.other_shopper)

		# 1. Card directly assigned to shopper's Customer (with a partial debit transaction).
		own_name, own_code = self.issue_card(
			150.0,
			customer=shopper_party.name,
			expires_on=add_days(today(), 120),
			note="Internal staff note must never leak",
		)
		frappe.set_user("Administrator")
		debit_gift_card(own_name, 30.0, note="Internal debit note", post_gl=0)

		# 2. Active card gifted by other_shopper to shopper's email.
		gifted_name, gifted_code = self.issue_card(
			80.0,
			customer=other_party.name,
			send_to_recipient=1,
			recipient_name="Recipient Shopper",
			recipient_email=self.shopper.upper(),
		)

		# 3. Scheduled card gifted to shopper's email (must remain hidden until delivered).
		scheduled_name, _scheduled_code = self.issue_card(
			60.0,
			customer=other_party.name,
			send_to_recipient=1,
			recipient_email=self.shopper,
			send_on=add_days(today(), 10),
		)

		# 4. Card belonging solely to other_shopper (must never appear for shopper).
		other_name, _other_code = self.issue_card(200.0, customer=other_party.name)

		# Shopper A sees own card + active gifted card, NOT scheduled or other_shopper's card.
		self.use_http_request(
			user=self.shopper, path="/api/v2/method/commera.api.storefront.gift_cards.list_my_gift_cards"
		)
		cards = gift_cards_api.list_my_gift_cards()
		by_name = {card["name"]: card for card in cards}
		self.assertEqual(set(by_name), {own_name, gifted_name})
		self.assertNotIn(scheduled_name, by_name)
		self.assertNotIn(other_name, by_name)

		own_card = by_name[own_name]
		self.assert_shape(own_card, ShopperGiftCard, exact=True)
		self.assertEqual(flt(own_card["balance"], 2), 120.0)
		self.assertEqual(flt(own_card["available_balance"], 2), 120.0)
		self.assertEqual(flt(own_card["initial_value"], 2), 150.0)
		self.assertEqual(own_card["status"], "Active")
		self.assertTrue(own_card["url"].startswith("/gift-cards/"))
		own_token = frappe.db.get_value("Commera Gift Card", own_name, "public_token")
		self.assertEqual(own_card["url"], f"/gift-cards/{own_token}")
		self.assertEqual(len(own_card["transactions"]), 2)
		self.assert_shape(own_card["transactions"][0], ShopperGiftCardTransaction, exact=True)
		self.assertEqual(own_card["transactions"][0]["transaction_type"], "Debit")
		self.assertEqual(flt(own_card["transactions"][0]["amount"], 2), -30.0)

		# Plaintext codes and internal staff notes never leak in wallet listing.
		serialized = frappe.as_json(cards)
		self.assertNotIn(own_code, serialized)
		self.assertNotIn(gifted_code, serialized)
		self.assertNotIn("Internal staff note", serialized)

		# Shopper B sees ONLY their own card, NOT Shopper A's card or the card gifted away to Shopper A.
		self.use_http_request(
			user=self.other_shopper,
			path="/api/v2/method/commera.api.storefront.gift_cards.list_my_gift_cards",
		)
		other_cards = gift_cards_sdk.list_my_gift_cards()
		self.assertEqual({card["name"] for card in other_cards}, {other_name})

	def test_two_people_buying_for_one_customer_cannot_see_each_others_cards(self):
		from commera.sdk import gift_cards as gift_cards_sdk

		frappe.set_user(self.shopper)
		customer = get_party(self.shopper).name
		frappe.set_user("Administrator")
		customer_doc = frappe.get_doc("Customer", customer)
		customer_doc.append("portal_users", {"user": self.other_shopper})
		customer_doc.save(ignore_permissions=True)
		self.assertEqual(get_party(self.other_shopper, create=False).name, customer)

		bought, _code = self.issue_card(
			50.0, customer=customer, purchaser_email=self.shopper, source="Purchased"
		)
		refunded, _code = self.issue_card(
			40.0, customer=customer, purchaser_email=self.shopper, source="Refund"
		)
		colleagues, _code = self.issue_card(30.0, customer=customer, purchaser_email=self.other_shopper)
		# No email says whose card it is, so neither colleague is shown it.
		unclaimed, _code = self.issue_card(20.0, customer=customer)
		surprise, _code = self.issue_card(
			60.0,
			customer=customer,
			purchaser_email=self.shopper,
			send_to_recipient=1,
			recipient_email=self.other_shopper,
			send_on=add_days(today(), 10),
		)

		def list_names(user: str) -> set[str]:
			with self.set_user(user):
				return {card["name"] for card in gift_cards_sdk.list_my_gift_cards()}

		self.assertEqual(list_names(self.shopper), {bought, refunded})
		self.assertEqual(list_names(self.other_shopper), {colleagues})
		self.assertNotIn(unclaimed, list_names(self.shopper) | list_names(self.other_shopper))

		frappe.db.set_value("Commera Gift Card", surprise, "status", "Active")
		self.assertEqual(list_names(self.other_shopper), {colleagues, surprise})
		self.assertEqual(list_names(self.shopper), {bought, refunded})

	def test_staff_who_issues_gift_cards_cannot_see_them_in_shopper_wallet(self):
		from commera.api.admin.gift_cards import bulk_issue_gift_cards
		from commera.api.admin.gift_cards import issue_gift_card as admin_issue
		from commera.platform.roles import COMMERA_ADMIN
		from commera.sdk import gift_cards as gift_cards_sdk
		from commera.tests.test_order_access import make_staff_user

		frappe.set_user(self.shopper)
		shopper_party = get_party(self.shopper)
		staff_user = make_staff_user(COMMERA_ADMIN)

		with self.set_user(staff_user):
			manual = admin_issue(
				initial_value=100.0,
				customer=shopper_party.name,
				purchaser_email=self.shopper,
				post_gl=0,
			)
			unassigned = admin_issue(initial_value=75.0, post_gl=0)
			bulk_result = bulk_issue_gift_cards(mode="generate", count=2, initial_value=50.0, post_gl=0)

		issued_names = {
			manual["gift_card"]["name"],
			unassigned["gift_card"]["name"],
			*(card["name"] for card in bulk_result["gift_cards"]),
		}
		for name in issued_names:
			self.assertEqual(frappe.db.get_value("Commera Gift Card", name, "owner"), staff_user)

		self.use_http_request(
			user=staff_user,
			path="/api/v2/method/commera.api.storefront.gift_cards.list_my_gift_cards",
		)
		staff_wallet = gift_cards_sdk.list_my_gift_cards()
		self.assertEqual({card["name"] for card in staff_wallet} & issued_names, set())
		self.assertEqual(staff_wallet, [])

		self.use_http_request(
			user=self.shopper,
			path="/api/v2/method/commera.api.storefront.gift_cards.list_my_gift_cards",
		)
		shopper_wallet = gift_cards_sdk.list_my_gift_cards()
		self.assertEqual({card["name"] for card in shopper_wallet}, {manual["gift_card"]["name"]})

	def test_recipient_change_rotates_code_and_token_and_revokes_former_recipient_access(self):
		from commera.api.admin.gift_cards import update_gift_card
		from commera.gift_cards.codes import find_gift_card_by_code, get_gift_card_secret_code
		from commera.gift_cards.redemption import GiftCardRedemptionError
		from commera.sdk import gift_cards as gift_cards_sdk

		card_name, old_code = self.issue_card(
			90.0,
			send_to_recipient=1,
			recipient_name="Former Recipient",
			recipient_email=self.other_shopper,
		)
		old_token = frappe.db.get_value("Commera Gift Card", card_name, "public_token")

		with self.set_user(self.other_shopper):
			former_wallet = gift_cards_sdk.list_my_gift_cards()
			self.assertIn(card_name, {card["name"] for card in former_wallet})
			self.assertEqual(gift_cards_sdk.get_card_view(old_token)["code"], old_code)

		with self.set_user("Administrator"):
			update_gift_card(card_name, recipient_email=self.shopper)

		new_token = frappe.db.get_value("Commera Gift Card", card_name, "public_token")
		new_code = get_gift_card_secret_code(card_name)
		self.assertNotEqual(new_token, old_token)
		self.assertNotEqual(new_code, old_code)
		self.assertIsNone(find_gift_card_by_code(old_code))
		self.assertEqual(find_gift_card_by_code(new_code), card_name)

		with self.assertRaises(frappe.DoesNotExistError):
			gift_cards_sdk.get_card_view(old_token)
		self.assertEqual(gift_cards_sdk.get_card_view(new_token)["code"], new_code)

		with self.set_user(self.other_shopper):
			self.assertNotIn(card_name, {card["name"] for card in gift_cards_sdk.list_my_gift_cards()})
			cart_sdk.add_lines([{"item_code": self.item, "qty": 1}])
			with self.assertRaises(GiftCardRedemptionError):
				cart_sdk.apply_code(old_code, kind="gift_card")

		with self.set_user(self.shopper):
			self.assertIn(card_name, {card["name"] for card in gift_cards_sdk.list_my_gift_cards()})

		with self.set_user("Administrator"):
			update_gift_card(card_name, send_to_recipient=0)

		cleared = frappe.db.get_value(
			"Commera Gift Card",
			card_name,
			["send_to_recipient", "recipient_email", "recipient_name", "public_token"],
			as_dict=True,
		)
		self.assertEqual(
			(cleared.send_to_recipient, cleared.recipient_email, cleared.recipient_name), (0, None, None)
		)
		self.assertNotEqual(cleared.public_token, new_token)
		self.assertIsNone(find_gift_card_by_code(new_code))

		with self.set_user(self.shopper):
			self.assertNotIn(card_name, {card["name"] for card in gift_cards_sdk.list_my_gift_cards()})


class TestStorefrontGiftCardViewApi(GiftCardStorefrontSdkBase):
	def test_get_card_view_returns_qr_svg_formatted_code_status_flags_and_private_headers(self):
		import xml.etree.ElementTree as ET

		from commera.api.storefront import gift_cards as gift_cards_api
		from commera.sdk import gift_cards as gift_cards_sdk
		from commera.sdk.types import GiftCardView

		fn = gift_cards_api.get_card_view
		self.assertIn(fn, frappe.whitelisted)
		self.assertIn(fn, frappe.guest_methods)
		allowed_methods = set(frappe.allowed_http_methods_for_whitelisted_func[fn])
		self.assertIn("GET", allowed_methods)
		self.assertNotIn("POST", allowed_methods)
		self.assertTrue(getattr(fn, "read_only", False))

		frappe.set_user(self.shopper)
		shopper_party = get_party(self.shopper)
		gc_item = self.make_gift_card_variant()
		expires_on = add_days(today(), 180)
		card_name, card_code = self.issue_card(
			100.0,
			customer=shopper_party.name,
			item_code=gc_item,
			expires_on=expires_on,
			send_to_recipient=1,
			recipient_name="Sam",
			recipient_email="sam@example.com",
			recipient_message="Happy birthday!",
			template_suffix="birthday",
		)
		token = frappe.db.get_value("Commera Gift Card", card_name, "public_token")

		self.use_http_request(
			user="Guest",
			path="/api/v2/method/commera.api.storefront.gift_cards.get_card_view",
			ip="127.0.0.20",
		)
		frappe.cache.delete_keys("rl:*127.0.0.20*")

		view = gift_cards_api.get_card_view(token)
		self.assert_shape(view, GiftCardView, exact=True)
		self.assertEqual(view["code"], card_code)
		self.assertRegex(view["code"], r"^[A-Z0-9]{4}-[A-Z0-9]{4}-[A-Z0-9]{4}-[A-Z0-9]{4}$")
		self.assertEqual(view["last_four_characters"], card_code.replace("-", "")[-4:])
		self.assertIn(view["last_four_characters"], view["masked_code"])
		self.assertEqual(flt(view["balance"], 2), 100.0)
		self.assertEqual(flt(view["initial_value"], 2), 100.0)
		self.assertEqual(view["currency"], self.currency)
		self.assertTrue(view["formatted_balance"])
		self.assertTrue(view["formatted_initial_value"])
		self.assertEqual(view["status"], "Active")
		self.assertTrue(view["enabled"])
		self.assertTrue(view["redeemable"])
		self.assertFalse(view["expired"])
		self.assertFalse(view["frozen"])
		self.assertFalse(view["scheduled"])
		self.assertEqual(view["expires_on"], str(expires_on))
		self.assertTrue(view["formatted_expires_on"])
		self.assertIsNone(view["send_on"])
		self.assertEqual(view["formatted_send_on"], "")
		self.assertEqual(
			view["recipient"],
			{"name": "Sam", "email": "sam@example.com", "message": "Happy birthday!"},
		)
		self.assertEqual(view["customer"], {"name": shopper_party.customer_name})
		self.assertIsNotNone(view["product"])
		self.assertTrue(view["product"]["title"])
		self.assertEqual(view["qr_identifier"], card_code)
		self.assertIsNone(view["pass_url"])
		self.assertEqual(view["template_suffix"], "birthday")
		self.assertEqual(view["url"], f"/gift-cards/{token}")
		self.assertEqual(view["shop_url"], "/")

		# Inline QR SVG is valid XML containing a real path without external JS or remote URLs.
		root = ET.fromstring(view["qr_svg"])
		self.assertTrue(root.tag.endswith("svg"))
		self.assertIn("viewBox", root.attrib)
		self.assertTrue(any(child.tag.endswith("path") and child.attrib.get("d") for child in root))
		self.assertNotIn("<script", view["qr_svg"].lower())

		# Security headers prevent caching, indexing, and referrer token leaks.
		self.assertEqual(frappe.local.response_headers.get("Cache-Control"), "no-store")
		self.assertEqual(frappe.local.response_headers.get("X-Robots-Tag"), "noindex, nofollow")
		self.assertEqual(frappe.local.response_headers.get("Referrer-Policy"), "no-referrer")

		# Scheduled card does not expose plaintext code or QR before delivery date.
		from commera.sdk import format as format_sdk

		scheduled_send_on = add_days(today(), 7)
		scheduled_name, _scheduled_code = self.issue_card(
			50.0,
			send_to_recipient=1,
			recipient_email="later@example.com",
			send_on=scheduled_send_on,
		)
		scheduled_token = frappe.db.get_value("Commera Gift Card", scheduled_name, "public_token")
		scheduled_view = gift_cards_sdk.get_card_view(scheduled_token)
		self.assert_shape(scheduled_view, GiftCardView, exact=True)
		self.assertTrue(scheduled_view["scheduled"])
		self.assertFalse(scheduled_view["enabled"])
		self.assertEqual(scheduled_view["send_on"], str(scheduled_send_on))
		self.assertEqual(scheduled_view["formatted_send_on"], format_sdk.date(scheduled_send_on, "long"))
		self.assertIsNone(scheduled_view["code"])
		self.assertIsNone(scheduled_view["qr_identifier"])
		self.assertIsNone(scheduled_view["qr_svg"])

		# Frozen and disabled states map cleanly to flags and omit plaintext code and QR.
		frappe.set_user("Administrator")
		freeze_gift_card(card_name, reason="Review")
		frozen_view = gift_cards_sdk.get_card_view(token)
		self.assertTrue(frozen_view["frozen"])
		self.assertFalse(frozen_view["enabled"])
		self.assertFalse(frozen_view["redeemable"])
		self.assertIsNone(frozen_view["code"])
		self.assertIsNone(frozen_view["qr_identifier"])
		self.assertIsNone(frozen_view["qr_svg"])

		disable_gift_card(card_name, reason="Closed")
		disabled_view = gift_cards_sdk.get_card_view(token)
		self.assertEqual(disabled_view["status"], "Disabled")
		self.assertFalse(disabled_view["enabled"])
		self.assertFalse(disabled_view["redeemable"])
		self.assertIsNone(disabled_view["code"])
		self.assertIsNone(disabled_view["qr_svg"])

		# Invalid or empty tokens raise DoesNotExistError without naming internal DocTypes.
		for bad_token in ("", "   ", "nonexistent-public-token"):
			with self.assertRaises(frappe.DoesNotExistError):
				gift_cards_sdk.get_card_view(bad_token)

		# Rate limit: 30 requests / 600s on get_card_view.
		self.use_http_request(
			user="Guest",
			path="/api/v2/method/commera.api.storefront.gift_cards.get_card_view",
			ip="127.0.0.21",
		)
		frappe.cache.delete_keys("rl:*127.0.0.21*")
		for _index in range(30):
			with self.assertRaises(frappe.DoesNotExistError):
				gift_cards_api.get_card_view("bad-token")
		with self.assertRaises(frappe.RateLimitExceededError):
			gift_cards_api.get_card_view("bad-token")


class TestGiftCardPaymentStart(GiftCardStorefrontSdkBase):
	def setUp(self):
		super().setUp()
		make_gateway(TEST_GATEWAY, "Stripe Gateway Settings")
		self.make_mode_of_payment()
		self.addCleanup(frappe.clear_document_cache, "Stripe Gateway Settings", "Stripe Gateway Settings")
		frappe.db.set_single_value("Stripe Gateway Settings", "success_url", "https://example.com/paid")
		frappe.clear_document_cache("Stripe Gateway Settings", "Stripe Gateway Settings")
		client = patch(
			"bwh_payments_core.connectors.stripe.gateway.StripeGateway.get_client",
			return_value=StubStripeClient(),
		)
		client.start()
		self.addCleanup(client.stop)
		# A real commit would keep this test's records.
		commit = patch.object(frappe.db, "commit")
		self.commit = commit.start()
		self.addCleanup(commit.stop)

	def make_mode_of_payment(self):
		"""A paid order links to the gateway's mode of payment, and books its receipt in that account."""
		if frappe.db.exists("Mode of Payment", TEST_GATEWAY):
			return
		cash_account = get_company_account(self.company, "default_cash_account")
		frappe.get_doc(
			{
				"doctype": "Mode of Payment",
				"mode_of_payment": TEST_GATEWAY,
				"enabled": 1,
				"type": "Bank",
				"accounts": [{"company": self.company, "default_account": cash_account}],
			}
		).insert(ignore_permissions=True)

	def start_checkout(self, shopper: str, code: str) -> dict:
		frappe.set_user(shopper)
		cart_sdk.add_lines([{"item_code": self.item, "qty": 1}])
		cart_sdk.apply_code(code, kind="gift_card")
		return checkout_sdk.set_addresses(BILLING_ADDRESS)

	def get_payment_requests(self, quotation: str) -> list:
		return frappe.get_all(
			"Gateway Payment Request",
			filters={"ref_doctype": "Quotation", "ref_docname": quotation},
			fields=["name", "status", "amount"],
			order_by="creation asc, name asc",
		)

	@contextmanager
	def failed_request(self):
		"""Undo the work of a refused request, as Frappe does, but keep what the code committed."""
		savepoint = "gc_failed_request"
		frappe.db.savepoint(savepoint)
		self.commit.side_effect = lambda: frappe.db.savepoint(savepoint)
		try:
			with self.assertRaises(CheckoutPriceChangedError):
				yield
		finally:
			self.commit.side_effect = None
			frappe.db.rollback(save_point=savepoint)

	def test_going_back_from_the_gateway_keeps_the_card_for_a_second_try(self):
		card, code = self.issue_card(60.0)
		state = self.start_checkout(self.shopper, code)
		self.assertEqual(flt(state["summary"]["amount_due"], 2), 40.0)

		checkout_sdk.start_payment(TEST_GATEWAY, expected_total=40.0, expected_version=state["version"])
		self.assertEqual(flt(frappe.db.get_value("Commera Gift Card", card, "reserved_amount")), 60.0)

		# Back in the store: this checkout's own hold is not someone else's money.
		cart = cart_sdk.get_priced_cart()
		self.assertEqual([row["gift_card"] for row in cart["applied_gift_cards"]], [card])
		self.assertNotIn("dropped_gift_cards", cart)
		returned = checkout_sdk.get()
		self.assertEqual(returned["version"], state["version"])
		self.assertEqual(flt(returned["summary"]["amount_due"], 2), 40.0)

		checkout_sdk.start_payment(TEST_GATEWAY, expected_total=40.0, expected_version=returned["version"])

		requests = self.get_payment_requests(state["cart"])
		self.assertEqual(len(requests), 2)
		self.assertEqual([row.status for row in requests].count("Pending"), 1)
		self.assertEqual([flt(row.amount, 2) for row in requests], [40.0, 40.0])
		holds = frappe.get_all(
			"Commera Gift Card Hold",
			filters={"gift_card": card},
			fields=["status", "amount", "gateway_payment_request"],
		)
		active = [hold for hold in holds if hold.status == "Active"]
		self.assertEqual([flt(hold.amount, 2) for hold in active], [60.0])
		pending = next(row.name for row in requests if row.status == "Pending")
		self.assertEqual(active[0].gateway_payment_request, pending)
		self.assertEqual(flt(frappe.db.get_value("Commera Gift Card", card, "reserved_amount")), 60.0)

	def test_another_checkouts_hold_still_counts_as_spent(self):
		card, code = self.issue_card(60.0)
		self.start_checkout(self.other_shopper, code)
		state = self.start_checkout(self.shopper, code)
		checkout_sdk.start_payment(TEST_GATEWAY, expected_total=40.0, expected_version=state["version"])

		frappe.set_user(self.other_shopper)
		cart = cart_sdk.get_priced_cart()
		self.assertEqual(cart["applied_gift_cards"], [])
		self.assertEqual([row["gift_card"] for row in cart["dropped_gift_cards"]], [card])

	def test_a_balance_drop_is_refused_once_then_checkout_goes_through(self):
		for shopper, sends_version in ((self.shopper, True), (self.other_shopper, False)):
			with self.subTest(sends_version=sends_version):
				card, code = self.issue_card(60.0)
				state = self.start_checkout(shopper, code)
				frappe.db.set_value("Commera Gift Card", card, "balance", 25.0)

				with self.failed_request():
					checkout_sdk.start_payment(
						TEST_GATEWAY,
						expected_total=40.0,
						expected_version=state["version"] if sends_version else None,
					)
				self.assertEqual(self.get_payment_requests(state["cart"]), [])

				refreshed = checkout_sdk.get()
				self.assertNotEqual(refreshed["version"], state["version"])
				self.assertEqual(flt(refreshed["summary"]["amount_due"], 2), 75.0)
				checkout_sdk.start_payment(
					TEST_GATEWAY,
					expected_total=75.0,
					expected_version=refreshed["version"] if sends_version else None,
				)
				requests = self.get_payment_requests(state["cart"])
				self.assertEqual([(row.status, flt(row.amount, 2)) for row in requests], [("Pending", 75.0)])

	def test_a_frozen_card_leaves_the_cart_even_though_the_request_fails(self):
		card, code = self.issue_card(60.0)
		state = self.start_checkout(self.shopper, code)
		frappe.set_user("Administrator")
		freeze_gift_card(card, reason="Under review")
		frappe.set_user(self.shopper)

		# No expected total or version: the shopper must still hear that they would pay more.
		with self.failed_request():
			checkout_sdk.start_payment(TEST_GATEWAY)

		self.assertFalse(get_session_cart(for_update=False).gift_cards)
		quotation = get_cart_quotation()
		self.assertEqual(flt(quotation.commera_gift_card_amount), 0.0)
		self.assertNotEqual(get_checkout_version(quotation), state["version"])
		checkout_sdk.start_payment(TEST_GATEWAY, expected_total=100.0)
		self.assertEqual(
			[flt(row.amount, 2) for row in self.get_payment_requests(state["cart"])],
			[100.0],
		)

	def test_checkout_refuses_a_gift_whose_send_date_has_passed(self):
		gc_item = self.make_gift_card_variant()
		gift = {"send_to_recipient": "1", "recipient_email": "friend@example.com"}
		frappe.set_user(self.shopper)
		with self.assertRaisesRegex(frappe.ValidationError, "Send date cannot be in the past"):
			cart_sdk.add_lines(
				[{"item_code": gc_item, "attributes": {**gift, "send_on": str(add_days(today(), -2))}}]
			)

		cart_sdk.add_lines(
			[{"item_code": gc_item, "attributes": {**gift, "send_on": str(add_days(today(), 2))}}]
		)
		state = checkout_sdk.set_addresses(BILLING_ADDRESS)
		late = frappe.as_json({**gift, "send_on": str(add_days(today(), -2))}, indent=None)
		line = get_session_cart(for_update=False).lines[0]
		frappe.db.set_value(line.doctype, line.name, "attributes", late)
		frappe.db.set_value("Quotation Item", {"parent": state["cart"]}, "custom_line_attributes", late)

		with self.assertRaisesRegex(frappe.ValidationError, "Send date cannot be in the past"):
			checkout_sdk.start_payment(TEST_GATEWAY)
		self.assertEqual(self.get_payment_requests(state["cart"]), [])

	def test_a_failed_card_issue_never_undoes_the_paid_order(self):
		from commera.gift_cards.fulfillment import fulfill_order_gift_cards

		gc_item = self.make_gift_card_variant()
		frappe.set_user(self.shopper)
		cart_sdk.add_lines([{"item_code": gc_item, "qty": 2}])
		state = checkout_sdk.set_addresses(BILLING_ADDRESS)
		checkout_sdk.start_payment(TEST_GATEWAY, expected_version=state["version"])

		frappe.set_user("Administrator")
		request = frappe.get_doc("Gateway Payment Request", self.get_payment_requests(state["cart"])[0].name)
		StubStripeClient.pay(request.order_ref)
		issue = ledger.issue
		issued = []

		def fail_on_the_second_card(**kwargs):
			if issued:
				raise RuntimeError("ZZ issue failure")
			issued.append(issue(**kwargs))
			return issued[0]

		with (
			patch("commera.gift_cards.fulfillment.ledger.issue", side_effect=fail_on_the_second_card),
			patch("commera.gift_cards.fulfillment.frappe.enqueue") as enqueue,
		):
			request.status = "Paid"
			request.save(ignore_permissions=True)

		self.assertEqual(len(issued), 1)
		request.reload()
		self.assertEqual(request.ref_doctype, "Sales Order")
		order = request.ref_docname
		self.assertEqual(frappe.db.get_value("Sales Order", order, "docstatus"), 1)
		invoice = frappe.db.get_value("Sales Invoice Item", {"sales_order": order, "docstatus": 1}, "parent")
		self.assertTrue(invoice)
		self.assertTrue(
			frappe.db.exists("Payment Entry Reference", {"reference_name": invoice, "docstatus": 1})
		)
		self.assertFalse(frappe.db.exists("Commera Gift Card", {"sales_order": order}))

		retry = next(
			call
			for call in enqueue.call_args_list
			if call.kwargs.get("job_id") == f"commera-gc-fulfill-retry::{order}"
		)
		self.assertEqual(retry.args, ("commera.gift_cards.fulfillment.fulfill_order_gift_cards",))
		self.assertTrue(retry.kwargs["enqueue_after_commit"])
		self.assertEqual(len(fulfill_order_gift_cards(retry.kwargs["sales_order_name"])), 2)
		self.assertEqual(fulfill_order_gift_cards(order), [])


class TestGiftCardCartTotals(GiftCardStorefrontSdkBase):
	def test_the_cart_amount_due_includes_tax_added_on_top(self):
		from commera.discounts.preview import get_preview_quotation
		from commera.gift_cards.redemption import allocate_gift_cards_on_quotation
		from commera.platform.session import system_user_session

		tax_account = frappe.db.get_value(
			"Account", {"company": self.company, "root_type": "Liability", "is_group": 0}, "name"
		)

		def price_with_tax(*args, **kwargs):
			quotation = get_preview_quotation(*args, **kwargs)
			quotation.append(
				"taxes",
				{
					"charge_type": "On Net Total",
					"account_head": tax_account,
					"description": "ZZ VAT",
					"rate": 10.0,
				},
			)
			with system_user_session():
				quotation.calculate_taxes_and_totals()
				allocate_gift_cards_on_quotation(quotation)
			return quotation

		_partial, partial_code = self.issue_card(60.0)
		_cover, cover_code = self.issue_card(500.0)
		frappe.set_user(self.shopper)
		cart_sdk.add_lines([{"item_code": self.item, "qty": 1}])
		cart_sdk.apply_code(partial_code, kind="gift_card")

		with patch(
			"commera.commera.doctype.commera_cart.commera_cart.get_preview_quotation",
			side_effect=price_with_tax,
		):
			cart = cart_sdk.get_priced_cart()
			self.assertEqual(flt(cart["total"], 2), 100.0)
			self.assertEqual(flt(cart["amount_due"], 2), 50.0)

			cart_sdk.apply_code(cover_code, kind="gift_card")
			covered = cart_sdk.get_priced_cart()
			self.assertEqual(flt(covered["gift_card_total"], 2), 110.0)
			self.assertEqual(flt(covered["amount_due"], 2), 0.0)
