# Copyright (c) 2026, company@bwhstudios.com and Contributors
# Seam tests for commera.orders.status, commera.orders.invoicing, and thinned order/payment APIs.

import ast
from pathlib import Path
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils.data import flt

from commera.api.admin.orders import confirm_order, fulfil_order
from commera.checkout.cod import COD_PAYMENT_MODE
from commera.orders.invoicing import read_order_invoices
from commera.orders.refunds import get_order_payments
from commera.tests.test_admin_orders import make_test_sales_order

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


def _handlers_list(value) -> list[str]:
	if isinstance(value, str):
		return [value]
	return list(value or [])


class TestOrdersStatusAndInvoicingSeam(IntegrationTestCase):
	def test_orders_status_module_exposes_expected_public_symbols(self):
		from commera.orders import status

		expected = (
			"update_so_status_from_related_doc",
			"enqueue_ecommerce_status_update",
			"queue_ecommerce_status_update",
			"update_sales_order_ecommerce_status",
			"fire_status_events",
			"get_status_event_args",
			"get_fulfilment_status",
			"get_supplier_status",
			"get_earlier_status",
			"get_lines_the_store_ships",
			"get_store_status",
			"get_carrier_status",
			"get_delivery_note_lines",
			"SHIPMENT_STATUS_LADDER",
			"FULFILMENT_EVENTS",
			"FORWARD_STATUSES",
		)
		for symbol in expected:
			self.assertTrue(hasattr(status, symbol), f"commera.orders.status missing {symbol}")

		imports = _collect_imported_modules(APP_ROOT / "orders" / "status.py")
		upward = sorted(mod for mod in imports if mod.startswith(("commera.api", "commera.www")))
		self.assertEqual(upward, [], f"commera/orders/status.py imports upward modules: {upward}")

	def test_orders_invoicing_module_exposes_expected_public_symbols(self):
		from commera.orders import invoicing

		expected = (
			"gateway_mode_of_payment",
			"create_sales_invoice",
			"create_payment_entry",
			"invoice_cod_order",
			"get_rounding_tolerance",
			"set_payment_receipt",
			"add_rounding_deduction",
			"get_rounding_account",
			"convert_invoice_amount",
		)
		for symbol in expected:
			self.assertTrue(hasattr(invoicing, symbol), f"commera.orders.invoicing missing {symbol}")

		imports = _collect_imported_modules(APP_ROOT / "orders" / "invoicing.py")
		upward = sorted(mod for mod in imports if mod.startswith(("commera.api", "commera.www")))
		self.assertEqual(upward, [], f"commera/orders/invoicing.py imports upward modules: {upward}")

	def test_hooks_and_doc_events_point_to_orders_status(self):
		from commera import hooks

		canonical = "commera.orders.status.update_so_status_from_related_doc"
		legacy = "commera.utils.update_so_status_from_related_doc"

		checks = (
			("Sales Order", "on_submit"),
			("Sales Order", "on_cancel"),
			("Sales Invoice", "on_submit"),
			("Delivery Note", "after_insert"),
			("Delivery Note", "on_submit"),
			("Delivery Note", "on_cancel"),
			("Delivery Note", "on_trash"),
		)
		for doctype, event in checks:
			handlers = _handlers_list(hooks.doc_events[doctype][event])
			self.assertIn(canonical, handlers, f"{doctype}.{event} should reference {canonical}")
			self.assertNotIn(legacy, handlers, f"{doctype}.{event} still references {legacy}")

		for rel_path in (Path("doc_events") / "sales_order.py", Path("doc_events") / "shipment.py"):
			imports = _collect_imported_modules(APP_ROOT / rel_path)
			self.assertIn("commera.orders.status.update_so_status_from_related_doc", imports)
			self.assertNotIn("commera.utils.update_so_status_from_related_doc", imports)

	def test_queue_ecommerce_status_update_enqueues_orders_status_handler(self):
		from commera.orders.status import queue_ecommerce_status_update

		with (
			patch("commera.orders.status.get_job_status", return_value=None),
			patch.object(frappe, "enqueue") as enqueue,
		):
			queue_ecommerce_status_update("SO-TEST-0001")

		enqueue.assert_called_once()
		self.assertEqual(
			enqueue.call_args.args[0],
			"commera.orders.status.update_sales_order_ecommerce_status",
		)
		self.assertEqual(enqueue.call_args.kwargs["sales_order_name"], "SO-TEST-0001")

	def test_cod_delivery_transitions_status_and_invoices_through_orders_invoicing(self):
		from commera.orders import invoicing, status

		sales_order = make_test_sales_order(order_type="Shopping Cart", submit=False)
		sales_order.db_set("custom_ecommerce_payment_mode", COD_PAYMENT_MODE, update_modified=False)
		confirm_order(sales_order.name)
		sales_order.reload()

		fulfil_order(sales_order.name)
		with patch(
			"commera.orders.status.invoice_cod_order", wraps=invoicing.invoice_cod_order
		) as invoice_spy:
			status.update_sales_order_ecommerce_status(sales_order.name)

		invoice_spy.assert_called_once_with(sales_order.name)
		self.assertEqual(
			frappe.db.get_value("Sales Order", sales_order.name, "custom_ecommerce_status"),
			"Delivered",
		)

		invoices = read_order_invoices(sales_order.name)
		self.assertEqual(len(invoices), 1)
		invoice = frappe.get_doc("Sales Invoice", invoices[0])
		self.assertEqual(invoice.outstanding_amount, 0)
		self.assertEqual(flt(invoice.grand_total), flt(sales_order.grand_total))

		payments = get_order_payments(sales_order.name)
		self.assertEqual(len(payments), 1)
		self.assertEqual(payments[0].mode_of_payment, COD_PAYMENT_MODE)
		self.assertEqual(payments[0].reference_no, sales_order.name)
		self.assertEqual(
			flt(payments[0].paid_amount),
			flt(sales_order.rounded_total or sales_order.grand_total),
		)

	def test_thinned_order_and_payment_api_modules_have_no_unused_imports(self):
		targets = (
			APP_ROOT / "api" / "admin" / "orders.py",
			APP_ROOT / "api" / "admin" / "fulfilment.py",
			APP_ROOT / "api" / "storefront" / "browser_checkout.py",
		)
		for path in targets:
			unused = _find_unused_top_level_imports(path)
			self.assertEqual(unused, [], f"{path.relative_to(APP_ROOT)} has unused imports: {unused}")
