# Copyright (c) 2026, company@bwhstudios.com and Contributors
# Seam tests for orders.refunds, shipping.tracking, order_access, shopper_auth, and SDK imports.

import ast
from pathlib import Path
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from commera.shipping.testing import insert_shipment_record
from commera.tests.test_admin_orders import make_test_sales_order
from commera.tests.test_order_access import make_website_user

APP_ROOT = Path(__file__).resolve().parents[1]


def _collect_imported_modules(path: Path) -> set[str]:
	tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
	imported: set[str] = set()
	for node in ast.walk(tree):
		if isinstance(node, ast.Import):
			for alias in node.names:
				imported.add(alias.name)
		elif isinstance(node, ast.ImportFrom) and node.module:
			imported.add(node.module)
			for alias in node.names:
				imported.add(f"{node.module}.{alias.name}")
	return imported


def _find_whitelisted_functions(path: Path) -> list[str]:
	tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
	found: list[str] = []
	for node in ast.walk(tree):
		if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
			if any("whitelist" in ast.unparse(dec) for dec in node.decorator_list):
				found.append(node.name)
	return found


def _find_unused_top_level_imports(path: Path) -> list[str]:
	tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
	imported: list[str] = []
	for node in tree.body:
		if isinstance(node, ast.Import):
			for alias in node.names:
				imported.append(alias.asname or alias.name.split(".")[0])
		elif isinstance(node, ast.ImportFrom) and node.module != "__future__":
			for alias in node.names:
				if alias.name != "*":
					imported.append(alias.asname or alias.name)

	used_names = {
		node.id for node in ast.walk(tree) if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)
	}
	return sorted(name for name in set(imported) if name not in used_names)


class TestOrdersRefundsAndSdkSeam(IntegrationTestCase):
	def test_orders_refunds_module_contract_and_isolation(self):
		from commera.orders import refunds

		expected = (
			"cancel_shopper_order",
			"read_order_invoice_names",
			"cancel_order_invoices",
			"resolve_refund_amount",
			"refund_order",
			"get_refund_plan",
			"cancel_failed_refund_entries",
			"submit_refund_payment_entry",
			"get_order_payments",
			"read_gateway_captures",
			"read_capture_entries",
			"read_capture_amendment",
			"verified_refund_amount",
			"read_legacy_gateway_captures",
			"get_refund_refusal",
			"read_matching_receipts",
			"lock_receipt_gateway_requests",
			"read_receipt_orders",
			"refund_payments",
			"receipt_refund_limit",
			"get_refund_status",
		)
		for symbol in expected:
			self.assertTrue(hasattr(refunds, symbol), f"commera.orders.refunds missing {symbol}")

		refunds_path = APP_ROOT / "orders" / "refunds.py"
		self.assertEqual(_find_whitelisted_functions(refunds_path), [])
		upward = sorted(
			mod
			for mod in _collect_imported_modules(refunds_path)
			if mod.startswith(("commera.api", "commera.www"))
		)
		self.assertEqual(upward, [], f"commera/orders/refunds.py imports upward modules: {upward}")

	def test_shipping_tracking_order_access_and_shopper_auth_contracts(self):
		from commera.customers import sign_in as shopper_auth
		from commera.orders import access as order_access
		from commera.shipping import tracking

		self.assertTrue(hasattr(tracking, "read_order_tracking"))
		for symbol in ("email_order_link", "send_order_link_email"):
			self.assertTrue(hasattr(order_access, symbol), f"commera.orders.access missing {symbol}")
		for symbol in (
			"MAX_OTP_ATTEMPTS",
			"verify_otp",
			"enqueue_shopper_otp",
			"deliver_shopper_otp",
			"create_shopper_user",
			"start_shopper_session",
			"validate_single_email",
			"validate_user_names",
			"get_placeholder_first_name",
		):
			self.assertTrue(hasattr(shopper_auth, symbol), f"commera.customers.sign_in missing {symbol}")

		for rel_path in (
			Path("shipping") / "tracking.py",
			Path("orders") / "access.py",
			Path("customers") / "sign_in.py",
		):
			full_path = APP_ROOT / rel_path
			self.assertEqual(_find_whitelisted_functions(full_path), [], f"{rel_path} has @whitelist")
			upward = sorted(
				mod
				for mod in _collect_imported_modules(full_path)
				if mod.startswith(("commera.api", "commera.www"))
			)
			self.assertEqual(upward, [], f"{rel_path} imports upward modules: {upward}")

	def test_sdk_auth_account_and_customer_payments_imports_moved_down(self):
		auth_imports = _collect_imported_modules(APP_ROOT / "sdk" / "auth.py")
		auth_upward = sorted(mod for mod in auth_imports if mod.startswith(("commera.api", "commera.www")))
		self.assertEqual(auth_upward, [], f"commera/sdk/auth.py imports upward modules: {auth_upward}")

		account_imports = _collect_imported_modules(APP_ROOT / "sdk" / "account.py")
		for forbidden in (
			"commera.api.storefront.orders",
			"commera.api.storefront.auth",
		):
			self.assertNotIn(forbidden, account_imports)

		customer_payments_imports = _collect_imported_modules(
			APP_ROOT / "api" / "admin" / "customer_payments.py"
		)
		self.assertNotIn("commera.api.admin.refunds", customer_payments_imports)
		self.assertIn("commera.orders.payments", customer_payments_imports)

	def test_thinned_api_modules_are_thin_and_have_no_unused_imports(self):
		orders_api_path = APP_ROOT / "api" / "admin" / "refunds.py"
		line_count = len(orders_api_path.read_text(encoding="utf-8").splitlines())
		self.assertLess(
			line_count, 80, f"commera/api/admin/refunds.py should be thin (<80L), got {line_count}L"
		)
		self.assertEqual(
			sorted(_find_whitelisted_functions(orders_api_path)),
			[
				"create_order_refund",
				"get_sales_order_refund_status",
				"return_items",
			],
		)

		for rel_path in (
			Path("api") / "admin" / "refunds.py",
			Path("api") / "storefront" / "auth.py",
			Path("api") / "storefront" / "orders.py",
		):
			unused = _find_unused_top_level_imports(APP_ROOT / rel_path)
			self.assertEqual(unused, [], f"{rel_path} has unused imports: {unused}")

	def test_cancel_shopper_order_cancels_real_order_in_mariadb(self):
		from commera.orders.refunds import cancel_shopper_order

		self.addCleanup(frappe.set_user, "Administrator")
		shopper = make_website_user()
		sales_order = make_test_sales_order()
		frappe.db.set_value("Sales Order", sales_order.name, "owner", shopper)

		frappe.set_user(shopper)
		cancel_shopper_order(sales_order.name)
		frappe.set_user("Administrator")

		self.assertEqual(frappe.db.get_value("Sales Order", sales_order.name, "docstatus"), 2)

	def test_read_order_tracking_reads_real_shipment_from_mariadb(self):
		from commera.shipping.tracking import read_order_tracking

		sales_order = make_test_sales_order()
		self.assertEqual(read_order_tracking(sales_order.name), {"has_tracking": False})

		shipment_name = insert_shipment_record(sales_order.name, "In Transit")
		frappe.db.set_value(
			"Shipment",
			shipment_name,
			{
				"awb_number": "ZZ-SEAM-AWB-01",
				"carrier": "Delhivery",
				"tracking_url": "https://track.example.com/ZZ-SEAM-AWB-01",
			},
		)

		tracking = read_order_tracking(sales_order.name)
		self.assertTrue(tracking["has_tracking"])
		self.assertEqual(tracking["awb"], "ZZ-SEAM-AWB-01")
		self.assertEqual(tracking["carrier"], "Delhivery")
		self.assertEqual(tracking["status"], "In Transit")
		self.assertEqual(tracking["tracking_url"], "https://track.example.com/ZZ-SEAM-AWB-01")
		self.assertEqual(tracking["events"], [])

	def test_email_order_link_rotates_key_and_sends_for_matching_email(self):
		from commera.orders.access import email_order_link

		sales_order = make_test_sales_order()
		contact_email = f"zz-link-{frappe.generate_hash(length=8)}@example.com"
		sales_order.db_set({"contact_email": contact_email, "custom_order_access_key": "old-key"})

		with patch("commera.emails.notifications.send_order_email") as send_email:
			message = email_order_link(sales_order.name, "wrong@example.com")
			send_email.assert_not_called()
			self.assertEqual(
				frappe.db.get_value("Sales Order", sales_order.name, "custom_order_access_key"),
				"old-key",
			)

			match_message = email_order_link(sales_order.name, f"  {contact_email.upper()} ")
			self.assertEqual(message, match_message)
			send_email.assert_called_once()
			template, order_arg, recipients = send_email.call_args.args
			self.assertEqual(template, "order_link")
			self.assertEqual(order_arg.name, sales_order.name)
			self.assertEqual(recipients, [contact_email])

		new_key = frappe.db.get_value("Sales Order", sales_order.name, "custom_order_access_key")
		self.assertTrue(new_key)
		self.assertNotEqual(new_key, "old-key")

	def test_verify_checkout_otp_allows_only_post(self):
		from commera.api.storefront.auth import sign_in_at_checkout as verify_checkout_otp

		self.assertEqual(
			tuple(frappe.allowed_http_methods_for_whitelisted_func.get(verify_checkout_otp) or ()),
			("POST",),
		)
