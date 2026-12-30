import ast
from pathlib import Path

import frappe
from frappe.tests import IntegrationTestCase

from commera.checkout.cod import COD_PAYMENT_MODE
from commera.customers.party import get_party
from commera.tests.test_order_access import make_website_user

REPO_ROOT = Path(__file__).resolve().parents[2]

EXPECTED_ADDRESS_SYMBOLS = (
	"ADDRESS_KINDS",
	"add_billing_address",
	"add_customer_address",
	"add_party_address",
	"add_shipping_address",
	"delete_shopper_address",
	"get_address_saved_response",
	"get_guest_party",
	"get_party_address",
	"get_party_address_country",
	"get_plugin_address_values",
	"is_party_address",
	"replace_placeholder_names",
	"save_contact_details",
	"save_guest_cart",
	"save_quotation_address",
	"set_cod_charges",
	"set_gst_details",
	"set_guest_cart_party",
	"update_delivery_charges",
	"validate_address_countries",
	"validate_delivery_available",
	"validate_guest_address_is_new",
	"validate_persisted_address_countries",
	"validate_saved_addresses_belong_to_party",
	"validate_store_pickup",
)

EXPECTED_PAYMENT_SYMBOLS = (
	"MPESA_QUERY_INTERVAL_SECONDS",
	"MPESA_STK_RATE_LIMIT",
	"MPESA_STK_RATE_WINDOW_SECONDS",
	"MpesaPromptLimitError",
	"drop_refused_codes",
	"enforce_mpesa_phone_rate_limit",
	"get_checkout_payment_methods",
	"get_gateway_customer",
	"get_gateway_email",
	"get_gateway_payment_request",
	"get_reference_quotation",
	"get_sold_item_codes",
	"note_withdrawn_lines",
	"open_checkout",
	"place_cod_order",
	"place_order",
	"place_paid_order",
	"purchase_summary",
	"quotation_purchase_summary",
	"resolve_checkout_payment",
	"sales_order_purchase_summary",
	"save_replacement_checkout",
	"sync_pending_request",
	"validate_cart",
	"validate_cart_hooks",
	"validate_cart_market",
	"validate_delivery_option",
	"validate_expected_total",
	"validate_invoice_currency",
	"validate_mpesa_checkout",
	"validate_reference_owner",
)


def imported_modules(rel_path: str) -> set[str]:
	tree = ast.parse((REPO_ROOT / rel_path).read_text())
	modules: set[str] = set()
	for node in ast.walk(tree):
		if isinstance(node, ast.Import):
			modules.update(alias.name for alias in node.names)
		elif isinstance(node, ast.ImportFrom) and node.module:
			modules.add(node.module)
	return modules


def has_frappe_whitelist(rel_path: str) -> bool:
	tree = ast.parse((REPO_ROOT / rel_path).read_text())
	for node in ast.walk(tree):
		if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
			continue
		for decorator in node.decorator_list:
			target = decorator.func if isinstance(decorator, ast.Call) else decorator
			if isinstance(target, ast.Attribute) and target.attr == "whitelist":
				return True
			if isinstance(target, ast.Name) and target.id == "whitelist":
				return True
	return False


def unused_imports(rel_path: str) -> set[str]:
	tree = ast.parse((REPO_ROOT / rel_path).read_text())
	imported: set[str] = set()
	used: set[str] = set()
	for node in ast.walk(tree):
		if isinstance(node, ast.Import):
			for alias in node.names:
				imported.add(alias.asname or alias.name.split(".", 1)[0])
		elif isinstance(node, ast.ImportFrom):
			for alias in node.names:
				imported.add(alias.asname or alias.name)
		elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
			used.add(node.id)
	return imported - used


class TestCheckoutDomainSeam(IntegrationTestCase):
	def setUp(self):
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(frappe.clear_document_cache, "Commera Settings", "Commera Settings")

	def test_checkout_modules_expose_symbols_without_whitelist_or_upward_imports(self):
		from commera.checkout import addresses, payments

		for symbol in EXPECTED_ADDRESS_SYMBOLS:
			with self.subTest(module="addresses", symbol=symbol):
				self.assertTrue(hasattr(addresses, symbol))
		for symbol in EXPECTED_PAYMENT_SYMBOLS:
			with self.subTest(module="payments", symbol=symbol):
				self.assertTrue(hasattr(payments, symbol))

		for rel_path in ("commera/checkout/addresses.py", "commera/checkout/payments.py"):
			with self.subTest(module=rel_path):
				self.assertFalse(has_frappe_whitelist(rel_path))
				for module in imported_modules(rel_path):
					self.assertFalse(
						module == "commera.api"
						or module.startswith("commera.api.")
						or module == "commera.www"
						or module.startswith("commera.www."),
						f"{rel_path} imports upward module {module}",
					)

	def test_domain_callers_have_zero_upward_api_imports(self):
		for rel_path in (
			"commera/b2b/quotes.py",
			"commera/doc_events/payment_request.py",
			"commera/sdk/checkout.py",
		):
			with self.subTest(module=rel_path):
				for module in imported_modules(rel_path):
					self.assertFalse(
						module == "commera.api" or module.startswith("commera.api."),
						f"{rel_path} imports upward module {module}",
					)

	def test_browser_checkout_api_is_thin_and_has_no_unused_imports(self):
		rel_path = "commera/api/storefront/browser_checkout.py"
		source = (REPO_ROOT / rel_path).read_text()
		self.assertLess(len(source.splitlines()), 180)
		self.assertEqual(unused_imports(rel_path), set())

		tree = ast.parse(source)
		top_level_defs = [
			node.name for node in tree.body if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
		]
		self.assertEqual(
			top_level_defs,
			[
				"initiate_checkout_with_mode",
				"generate_quotation_for_cart",
				"update_quotation_address",
				"confirm_payment",
				"apply_shipping_rule",
				"get_shipping_options",
				"set_delivery_option",
			],
		)

	def test_checkout_domain_address_lifecycle_and_payment_methods(self):
		from commera.checkout.addresses import add_customer_address, delete_shopper_address
		from commera.checkout.payments import get_checkout_payment_methods

		shopper = make_website_user()
		other_shopper = make_website_user()
		frappe.set_user(shopper)
		party = get_party()

		address_doc = add_customer_address(
			party.name,
			{
				"address_type": "Shipping",
				"address_line1": "18 Seam Avenue",
				"city": "Riyadh",
				"country": "Saudi Arabia",
				"phone": "500112233",
			},
		)
		self.assertTrue(frappe.db.exists("Address", address_doc.name))

		# Another shopper cannot delete this address.
		frappe.set_user(other_shopper)
		with self.assertRaises(frappe.ValidationError):
			delete_shopper_address(address_doc.name)
		self.assertTrue(frappe.db.exists("Address", address_doc.name))

		# The owning shopper can delete it through the domain helper.
		frappe.set_user(shopper)
		delete_shopper_address(address_doc.name)
		self.assertFalse(frappe.db.exists("Address", address_doc.name))

		# Payment methods reflect COD setting through commera.checkout.payments.
		frappe.set_user("Administrator")
		frappe.db.set_single_value("Commera Settings", "cod_enabled", 1)
		frappe.clear_document_cache("Commera Settings", "Commera Settings")
		self.assertIn(COD_PAYMENT_MODE, get_checkout_payment_methods(None))

		frappe.db.set_single_value("Commera Settings", "cod_enabled", 0)
		frappe.clear_document_cache("Commera Settings", "Commera Settings")
		self.assertNotIn(COD_PAYMENT_MODE, get_checkout_payment_methods(None))
