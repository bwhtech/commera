import ast
from pathlib import Path

import frappe
from frappe.tests import IntegrationTestCase

from commera.checkout.cod import COD_PAYMENT_MODE
from commera.customers.party import get_party
from commera.tests.test_order_access import make_website_user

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

	def test_checkout_modules_have_no_endpoints_or_upward_imports(self):
		for path in sorted((REPO_ROOT / "commera/checkout").glob("*.py")):
			rel_path = path.relative_to(REPO_ROOT).as_posix()
			with self.subTest(module=rel_path):
				self.assertFalse(has_frappe_whitelist(rel_path))
				for module in imported_modules(rel_path):
					self.assertFalse(
						f"{module}.".startswith(("commera.api.", "commera.www.")),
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
		from commera.checkout.gateways import get_checkout_payment_methods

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

		# Payment methods reflect the cash on delivery setting.
		frappe.set_user("Administrator")
		frappe.db.set_single_value("Commera Settings", "cod_enabled", 1)
		frappe.clear_document_cache("Commera Settings", "Commera Settings")
		self.assertIn(COD_PAYMENT_MODE, get_checkout_payment_methods(None))

		frappe.db.set_single_value("Commera Settings", "cod_enabled", 0)
		frappe.clear_document_cache("Commera Settings", "Commera Settings")
		self.assertNotIn(COD_PAYMENT_MODE, get_checkout_payment_methods(None))
