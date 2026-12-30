import ast
from pathlib import Path

import frappe
from frappe.tests import IntegrationTestCase

from commera.checkout.quotation import get_cart_quotation
from commera.platform.store_config import get_store_company
from commera.sdk import cart as cart_sdk
from commera.sdk import checkout
from commera.tests import test_cart_checkout, test_plugin_events
from commera.tests.test_admin_orders import ensure_fiscal_year
from commera.tests.test_sdk_checkout import BILLING_ADDRESS

REPO_ROOT = Path(__file__).resolve().parents[2]


def imported_modules(rel_path: str) -> set[str]:
	tree = ast.parse((REPO_ROOT / rel_path).read_text())
	modules: set[str] = set()
	for node in ast.walk(tree):
		if isinstance(node, ast.Import):
			modules.update(alias.name for alias in node.names)
		elif isinstance(node, ast.ImportFrom) and node.module:
			modules.add(node.module)
	return modules


class TestCartChargesSeam(IntegrationTestCase):
	create_shopper = test_cart_checkout.TestCartCheckout.create_shopper
	create_item = test_cart_checkout.TestCartCheckout.create_item
	list_item = test_plugin_events.TestPluginEvents.list_item

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.clear_document_cache("Commera Settings", "Commera Settings")
		commera_settings = frappe.get_cached_doc("Commera Settings")
		cls.default_price_list = commera_settings.get_default_price_list()
		cls.sale_price_list = commera_settings.get_sale_price_list()
		cls.warehouse = commera_settings.ecommerce_warehouse
		ensure_fiscal_year()

	def setUp(self):
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(frappe.clear_document_cache, "Commera Settings", "Commera Settings")
		frappe.cache.delete_keys("rl:*127.0.0.1*")
		self.company = get_store_company()
		self.rule_account, self.charge_account = frappe.get_all(
			"Account",
			{"company": self.company, "root_type": "Income", "is_group": 0},
			pluck="name",
			limit=2,
		)
		self.rule = frappe.get_doc(
			{
				"doctype": "Shipping Rule",
				"label": f"ZZ Seam Delivery {frappe.generate_hash(length=6)}",
				"shipping_rule_type": "Selling",
				"company": self.company,
				"account": self.rule_account,
				"cost_center": frappe.get_cached_value("Company", self.company, "cost_center"),
				"calculate_based_on": "Fixed",
				"shipping_amount": 30,
				"countries": [{"country": "Saudi Arabia"}],
			}
		).insert(ignore_permissions=True)
		frappe.db.set_single_value(
			"Commera Settings",
			{
				"shipping_rule": self.rule.name,
				"charge_account_head": self.charge_account,
				"cod_enabled": 1,
				"cod_charge": 12,
				"cod_charge_applicable_below": 100000,
			},
		)
		frappe.clear_document_cache("Commera Settings", "Commera Settings")
		self.shopper = self.create_shopper()
		self.item = self.create_item(sale_rate=test_cart_checkout.SALE_RATE)
		self.list_item(self.item)

	def test_cart_charges_seam_exports_and_prices_quotation_and_order(self):
		from commera.checkout.charges import (
			CART_CHARGE_FIELD,
			add_cod_charge,
			get_cart_charge_kind,
			get_charge_amount,
			get_charge_lines,
			get_order_charge_lines,
			is_cart_charge,
			keep_shipping_rule_last,
			read_order_taxes,
		)
		from commera.checkout.cod import COD_PAYMENT_MODE
		from commera.checkout.totals import get_checkout_summary, get_priced_checkout_summary

		frappe.set_user(self.shopper)
		cart_sdk.add_lines([{"item_code": self.item, "qty": 1}])
		checkout.set_addresses(BILLING_ADDRESS)
		quotation = get_cart_quotation()

		priced = get_priced_checkout_summary(quotation)
		summary = get_checkout_summary(quotation)
		self.assertEqual(priced["shipping"], 30)
		self.assertEqual(summary["shipping"], 30)
		self.assertEqual(summary["cash_on_delivery"]["cod_charge"], 12)
		self.assertEqual(get_charge_amount(quotation), summary["total"])

		add_cod_charge(quotation, 12, self.charge_account)
		keep_shipping_rule_last(quotation)
		kinds = [get_cart_charge_kind(row, quotation) for row in quotation.taxes]
		self.assertEqual(kinds, ["cod", "shipping_rule"])
		self.assertTrue(all(is_cart_charge(row, quotation) for row in quotation.taxes))
		self.assertEqual(quotation.taxes[0].get(CART_CHARGE_FIELD), "cod")

		lines = get_charge_lines(quotation.taxes, quotation.shipping_rule, quotation)
		self.assertEqual((lines["shipping"], lines["cod_charge"]), (30, 12))

		# Place a COD order and verify order-level charge reads from MariaDB.
		quotation.reload()
		session = checkout.start_payment(COD_PAYMENT_MODE, summary["cash_on_delivery"]["total"])
		order_name = checkout.complete(session["reference_id"])["order"]["name"]
		order_taxes = read_order_taxes([order_name]).get(order_name, [])
		self.assertEqual(len(order_taxes), 2)
		order_lines = get_order_charge_lines(order_name, self.rule.name)
		self.assertEqual((order_lines["shipping"], order_lines["cod_charge"]), (30, 12))

	def test_domain_modules_have_zero_imports_from_the_browser_checkout_api(self):
		callers = (
			"commera/checkout/taxes.py",
			"commera/checkout/plugin_hooks.py",
			"commera/checkout/paid_checkout.py",
			"commera/orders/print_views.py",
			"commera/emails/notifications.py",
			"commera/commera/doctype/commera_cart/commera_cart.py",
			"commera/sdk/cart.py",
			"commera/sdk/checkout.py",
			"commera/b2b/quotes.py",
		)
		for rel_path in callers:
			with self.subTest(module=rel_path):
				self.assertNotIn("commera.api.storefront.browser_checkout", imported_modules(rel_path))

	def test_cart_stock_seam_checks_limits_prices_and_shortfalls(self):
		from commera.checkout.stock import (
			MAX_CART_LINES,
			get_cart_item_codes,
			get_cart_price,
			get_stock_shortfalls,
			validate_stock_available,
		)

		self.assertEqual(MAX_CART_LINES, 50)
		self.assertEqual(
			get_cart_item_codes(
				[{"variant": {"item_code": self.item}}, {"variant": {"item_code": self.item}}]
			),
			[self.item],
		)
		with self.assertRaises(frappe.ValidationError):
			get_cart_item_codes([{"variant": {"item_code": f"ITEM-{i}"}} for i in range(MAX_CART_LINES + 1)])

		_compare_at, sale_price = get_cart_price(self.item)
		self.assertEqual(sale_price, test_cart_checkout.SALE_RATE)

		in_stock = [{"variant": {"item_code": self.item}, "qty": 1}]
		self.assertEqual(get_stock_shortfalls(in_stock), [])
		validate_stock_available(in_stock)

		too_many = [{"variant": {"item_code": self.item}, "qty": 999999}]
		self.assertTrue(get_stock_shortfalls(too_many))
		with self.assertRaises(frappe.ValidationError):
			validate_stock_available(too_many)

	def test_checkout_state_seam_locks_refreshes_and_versions_checkout(self):
		from commera.checkout.approval import get_checkout_version
		from commera.checkout.refusals import CheckoutPriceChangedError
		from commera.checkout.session import (
			cart_needs_refresh,
			checkout_write_lock,
			rebuild_changed_checkout,
			save_cart_quotation,
			validate_cart_is_not_in_checkout,
		)

		self.assertTrue(issubclass(CheckoutPriceChangedError, frappe.ValidationError))
		frappe.set_user(self.shopper)
		cart_sdk.add_lines([{"item_code": self.item, "qty": 1}])
		checkout.set_addresses(BILLING_ADDRESS)
		quotation = get_cart_quotation()
		version_before = get_checkout_version(quotation)

		self.assertFalse(cart_needs_refresh(quotation))
		self.assertEqual(validate_cart_is_not_in_checkout(quotation.name), set())
		with checkout_write_lock(quotation) as locked:
			self.assertEqual(locked.name, quotation.name)
			save_cart_quotation(locked)

		cart_sdk.add_lines([{"item_code": self.item, "qty": 1}])
		self.assertTrue(cart_needs_refresh(quotation))
		self.assertEqual(rebuild_changed_checkout(quotation), "refreshed")
		self.assertFalse(cart_needs_refresh(quotation))
		self.assertNotEqual(get_checkout_version(quotation), version_before)

	def test_domain_modules_stop_importing_upward_from_api_cart_and_www_checkout(self):
		for rel_path in (
			"commera/commera/doctype/commera_cart/commera_cart.py",
			"commera/sdk/cart.py",
			"commera/b2b/quotes.py",
			"commera/api/storefront/browser_checkout.py",
		):
			with self.subTest(module=rel_path, forbidden="commera.api.storefront.browser_cart"):
				self.assertNotIn("commera.api.storefront.browser_cart", imported_modules(rel_path))

		self.assertNotIn("commera.www.cart.checkout", imported_modules("commera/sdk/checkout.py"))

		for rel_path in ("commera/sdk/cart.py", "commera/checkout/charges.py"):
			with self.subTest(module=rel_path, forbidden="commera.api.storefront.browser_checkout"):
				self.assertNotIn("commera.api.storefront.browser_checkout", imported_modules(rel_path))

	def test_use_connectors_overrides_payment_modes_and_restores_on_exception(self):
		from commera.commera_payment_gateways import connectors

		class StubConnector:
			collects_phone = False

			def __init__(self, currencies):
				self._currencies = currencies

			def supported_currencies(self):
				return self._currencies

		class StubPhoneConnector(StubConnector):
			collects_phone = True

		before = connectors.get_available_payment_modes()
		stub_connectors = {
			"StubUSD": StubConnector(("USD", "EUR")),
			"StubKES": StubPhoneConnector(("KES",)),
			"StubAny": StubConnector(None),
		}

		with connectors.use_connectors(stub_connectors):
			self.assertEqual(connectors.get_available_payment_modes(), ["StubUSD", "StubKES", "StubAny"])
			self.assertEqual(connectors.get_payment_modes_for_currency("USD"), ["StubUSD", "StubAny"])
			self.assertEqual(connectors.get_payment_modes_for_currency("kes"), ["StubKES", "StubAny"])
			self.assertEqual(connectors.resolve_payment_mode("stubusd"), "StubUSD")
			self.assertIsNone(connectors.resolve_payment_mode("MissingGateway"))
			self.assertTrue(connectors.is_phone_collected("StubKES"))
			self.assertFalse(connectors.is_phone_collected("StubUSD"))

		self.assertEqual(connectors.get_available_payment_modes(), before)

		with self.assertRaises(RuntimeError):
			with connectors.use_connectors({"OnlyInside": StubConnector(("USD",))}):
				self.assertEqual(connectors.get_available_payment_modes(), ["OnlyInside"])
				raise RuntimeError("boom")

		self.assertEqual(connectors.get_available_payment_modes(), before)

	def test_setup_and_emails_do_not_import_the_browser_checkout_api(self):
		for rel_path in (
			"commera/sdk/__init__.py",
			"commera/setup/migrate.py",
			"commera/emails/notifications.py",
		):
			with self.subTest(module=rel_path):
				modules = imported_modules(rel_path)
				self.assertNotIn("commera.api.storefront.browser_checkout", modules)

	def test_set_gst_details_does_not_redundantly_call_set_charges(self):
		from unittest.mock import patch

		from commera.checkout import addresses
		from commera.taxes.regional import india

		quotation = frappe._dict(company=self.company)
		with (
			patch.object(india, "is_installed", return_value=True),
			patch.object(india, "apply_gst_details") as apply_gst,
			patch.object(addresses, "set_charges") as set_charges_mock,
		):
			addresses.set_gst_details(quotation)

		apply_gst.assert_called_once_with(quotation, pickup_warehouse=None)
		set_charges_mock.assert_not_called()
