# Copyright (c) 2026, company@bwhstudios.com and Contributors
# Seam tests for commera.orders.picking, fulfilment_actions, invoicing payment booking, and thin fulfilment API.

import ast
from pathlib import Path

import frappe
from frappe.core.doctype.user_permission.test_user_permission import create_user
from frappe.tests import IntegrationTestCase
from frappe.utils.data import flt

from commera.api.admin.orders import get_order
from commera.checkout.cod import COD_PAYMENT_MODE
from commera.orders.invoicing import read_order_invoices
from commera.orders.payments import read_order_payments_detail
from commera.tests.test_admin_fulfilment import make_multi_item_order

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
			for dec in node.decorator_list:
				if "whitelist" in ast.unparse(dec):
					found.append(node.name)
	return sorted(found)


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


class TestFulfilmentDomainSeam(IntegrationTestCase):
	def test_orders_picking_module_exposes_helpers_without_whitelist_or_upward_imports(self):
		from commera.orders import picking

		expected = (
			"DROP_CHILD_META_FIELDS",
			"DROP_SPLIT_ITEM_FIELDS",
			"DROP_SPLIT_TAX_FIELDS",
			"get_package_number",
			"parse_item_picks",
			"lock_sales_order",
			"get_remaining_unfulfilled",
			"compute_order_pick_ratio",
			"resolve_picks_against_order",
			"resolve_picks_against_package",
			"validate_packing_slip_edits",
			"split_serial_numbers",
			"sync_default_warehouse",
			"deduct_picks_from_dn",
			"compute_dn_moved_ratio",
			"actual_tax_key",
			"read_allocated_order_fixed_charges",
			"remaining_signed_amount",
			"detach_shipping_rule_if_needed",
			"allocate_order_fixed_charges",
			"scale_dn_fixed_charges",
			"allocate_split_fixed_charges",
			"delete_draft_package_dn",
			"build_delivery_note_for_picks",
			"build_split_delivery_note",
			"validate_package_dn",
			"get_linked_shipment_doc",
			"update_package_shipment",
			"validate_editable_packing_dn",
		)
		for symbol in expected:
			self.assertTrue(hasattr(picking, symbol), f"commera.orders.picking missing {symbol}")

		path = APP_ROOT / "orders" / "picking.py"
		self.assertEqual(_find_whitelisted_functions(path), [])
		upward = sorted(
			mod for mod in _collect_imported_modules(path) if mod.startswith(("commera.api", "commera.www"))
		)
		self.assertEqual(upward, [], f"commera/orders/picking.py imports upward modules: {upward}")

	def test_orders_fulfilment_actions_exposes_lifecycle_without_whitelist_or_upward_imports(self):
		from commera.orders import fulfilment_actions

		expected = (
			"HOLD_REASONS",
			"start_packing_package",
			"fulfil_order_items",
			"add_items_to_package",
			"split_order_package",
			"remove_items_from_package",
			"fulfil_draft_package",
			"unpack_draft_package",
			"cancel_shipped_package",
			"put_package_on_hold",
			"release_held_package",
			"update_package_tracking",
			"send_tracking_email",
			"deliver_package",
			"fail_package_delivery",
			"record_package_label_printed",
		)
		for symbol in expected:
			self.assertTrue(
				hasattr(fulfilment_actions, symbol),
				f"commera.orders.fulfilment_actions missing {symbol}",
			)

		path = APP_ROOT / "orders" / "fulfilment_actions.py"
		self.assertEqual(_find_whitelisted_functions(path), [])
		upward = sorted(
			mod for mod in _collect_imported_modules(path) if mod.startswith(("commera.api", "commera.www"))
		)
		self.assertEqual(upward, [], f"commera/orders/fulfilment_actions.py imports upward modules: {upward}")

	def test_orders_invoicing_exposes_payment_booking_helpers_without_whitelist_or_upward_imports(self):
		from commera.orders import invoicing

		expected = (
			"PAYMENT_MODE_FALLBACKS",
			"book_order_payment",
			"get_order_due",
			"order_outstanding_invoices",
			"invoice_order_amount",
			"ensure_sales_invoice",
			"resolve_mode_of_payment",
			"submit_order_payment_entry",
		)
		for symbol in expected:
			self.assertTrue(hasattr(invoicing, symbol), f"commera.orders.invoicing missing {symbol}")

		path = APP_ROOT / "orders" / "invoicing.py"
		self.assertEqual(_find_whitelisted_functions(path), [])
		upward = sorted(
			mod for mod in _collect_imported_modules(path) if mod.startswith(("commera.api", "commera.www"))
		)
		self.assertEqual(upward, [], f"commera/orders/invoicing.py imports upward modules: {upward}")

	def test_admin_fulfilment_api_is_thin_preserves_endpoints_and_has_no_unused_imports(self):
		path = APP_ROOT / "api" / "admin" / "fulfilment.py"
		line_count = len(path.read_text(encoding="utf-8").splitlines())
		self.assertLess(line_count, 450, f"fulfilment.py should be < 450 lines, got {line_count}")
		self.assertEqual(_find_unused_top_level_imports(path), [])

		expected_endpoints = sorted(
			[
				"mark_processing",
				"fulfil_items",
				"add_to_package",
				"split_package",
				"remove_from_package",
				"mark_package_fulfilled",
				"unpack_package",
				"cancel_package_fulfilment",
				"hold_package",
				"release_package_hold",
				"set_package_tracking",
				"mark_package_delivered",
				"mark_package_not_delivered",
				"record_payment",
				"record_label_printed",
			]
		)
		self.assertEqual(_find_whitelisted_functions(path), expected_endpoints)

	def test_domain_lifecycle_pack_ship_deliver_and_book_payment(self):
		from commera.orders.fulfilment_actions import (
			deliver_package,
			fulfil_draft_package,
			start_packing_package,
		)
		from commera.orders.invoicing import book_order_payment, get_order_due

		order = make_multi_item_order(is_cod=True)
		self.assertEqual(order.custom_ecommerce_payment_mode, COD_PAYMENT_MODE)

		packed = start_packing_package(order.name)
		dn_name = packed["delivery_note"]
		self.assertEqual(packed["package_no"], 1)
		self.assertEqual(frappe.db.get_value("Delivery Note", dn_name, "docstatus"), 0)

		shipped = fulfil_draft_package(order.name, dn_name)
		self.assertEqual(shipped["delivery_note"], dn_name)
		self.assertEqual(frappe.db.get_value("Delivery Note", dn_name, "docstatus"), 1)

		delivered = deliver_package(order.name, dn_name, collected="no", amount=None)
		self.assertEqual(delivered, {"delivered": True})
		self.assertEqual(
			frappe.db.get_value("Delivery Note", dn_name, "custom_fulfilment_status"),
			"Delivered",
		)
		self.assertEqual(len(read_order_invoices(order.name)), 1)
		self.assertEqual(get_order_due(order), flt(order.grand_total))

		half = flt(order.grand_total / 2, 2)
		first_payment = book_order_payment(order.name, half, "Cash")
		self.assertTrue(first_payment["payment_entry"])
		self.assertEqual(get_order_due(order), flt(order.grand_total - half, 2))

		second_payment = book_order_payment(order.name, flt(order.grand_total - half, 2), "Bank transfer")
		self.assertTrue(second_payment["payment_entry"])
		self.assertEqual(get_order_due(order), 0.0)
		self.assertEqual(len(read_order_payments_detail(order.name)), 2)
		self.assertEqual(get_order(order.name)["payment_state"]["key"], "paid")

	def test_domain_actions_enforce_permissions_directly(self):
		from commera.orders.fulfilment_actions import deliver_package, fulfil_order_items
		from commera.orders.invoicing import book_order_payment

		order = make_multi_item_order(is_cod=True)
		dn_name = fulfil_order_items(order.name)["delivery_note"]
		create_user("seam-warehouse@example.com", "Stock User")
		frappe.set_user("seam-warehouse@example.com")
		self.addCleanup(frappe.set_user, "Administrator")

		with self.assertRaises(frappe.PermissionError):
			book_order_payment(order.name, 1, "Cash")
		with self.assertRaises(frappe.PermissionError):
			deliver_package(order.name, dn_name, collected="cash", amount=None)
