# Copyright (c) 2026, company@bwhstudios.com and Contributors
# Seam tests for commera/orders/ read-models, cancellation, returns, and fulfilment parity.

import ast
from pathlib import Path

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils.data import cstr, flt

from commera.checkout.cod import COD_PAYMENT_MODE
from commera.platform.compat import make_delivery_note
from commera.shipping.testing import insert_shipment_record
from commera.tests.test_admin_orders import make_test_sales_order
from commera.tests.test_order_access import make_website_user

APP_ROOT = Path(__file__).resolve().parents[1]


def collect_imports(path: Path) -> set[str]:
	tree = ast.parse(path.read_text(), filename=str(path))
	imported: set[str] = set()
	for node in ast.walk(tree):
		if isinstance(node, ast.Import):
			for alias in node.names:
				imported.add(alias.name)
		elif isinstance(node, ast.ImportFrom) and node.module:
			imported.add(node.module)
	return imported


class TestOrdersSeamArchitecture(IntegrationTestCase):
	def test_orders_domain_and_consumers_have_no_upward_api_imports(self):
		targets = [
			APP_ROOT / "shop_themes" / "orders_view.py",
			APP_ROOT / "sdk" / "orders.py",
		]
		orders_dir = APP_ROOT / "orders"
		self.assertTrue(orders_dir.is_dir(), "commera/orders/ package must exist")
		targets.extend(sorted(orders_dir.glob("*.py")))

		for path in targets:
			api_imports = sorted(mod for mod in collect_imports(path) if mod.startswith("commera.api"))
			self.assertEqual(
				api_imports, [], f"{path.relative_to(APP_ROOT)} still imports commera.api: {api_imports}"
			)

	def test_orders_api_modules_do_not_form_import_triangle(self):
		admin_orders_imports = collect_imports(APP_ROOT / "api" / "admin" / "orders.py")
		admin_fulfilment_imports = collect_imports(APP_ROOT / "api" / "admin" / "fulfilment.py")
		orders_api_imports = collect_imports(APP_ROOT / "api" / "orders.py")

		self.assertNotIn("commera.api.orders", admin_orders_imports)
		self.assertNotIn("commera.api.admin.orders", admin_fulfilment_imports)
		self.assertNotIn("commera.api.orders", admin_fulfilment_imports)
		self.assertNotIn("commera.api.admin.fulfilment", orders_api_imports)
		self.assertNotIn("commera.api.admin.orders", orders_api_imports)

	def test_no_importlib_workaround_for_returns_in_sdk_or_portal(self):
		for rel_path in (Path("sdk") / "account.py", Path("www") / "account" / "orders" / "index.py"):
			source = (APP_ROOT / rel_path).read_text()
			self.assertNotIn("importlib", source, f"{rel_path} should import commera.orders.returns directly")
			self.assertNotIn(
				"commera.api.return", source, f"{rel_path} should not reference commera.api.return"
			)


class TestOrdersReadModelSeam(IntegrationTestCase):
	def setUp(self):
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(frappe.db.rollback)

	def test_packages_read_model_reads_draft_and_submitted_delivery_notes(self):
		from commera.orders.packages import (
			build_unfulfilled_lines,
			read_order_packages,
			read_package_shipments,
			resolve_package_hold,
			resolve_package_status,
		)

		order = make_test_sales_order(order_type="Shopping Cart", submit=False)
		order.items[0].qty = 3
		order.save()
		order.submit()

		packages, unfulfilled = read_order_packages(order.name, order.items)
		self.assertEqual(packages, [])
		self.assertEqual(len(unfulfilled), 1)
		self.assertEqual(flt(unfulfilled[0]["qty"]), 3.0)

		dn = make_delivery_note(order.name)
		dn.items[0].qty = 1
		dn.custom_fulfilment_status = "Processing"
		dn.custom_fulfilment_on_hold = 1
		dn.custom_hold_reason = "Waiting for stock"
		dn.insert()

		packages, unfulfilled = read_order_packages(order.name, order.items)
		self.assertEqual(len(packages), 1)
		self.assertEqual(packages[0]["id"], dn.name)
		self.assertEqual(packages[0]["status"], "in_progress")
		self.assertEqual(packages[0]["held"]["reason"], "Waiting for stock")
		self.assertEqual(len(unfulfilled), 1)
		self.assertEqual(flt(unfulfilled[0]["qty"]), 2.0)

		self.assertEqual(read_package_shipments([dn.name]), {})
		self.assertEqual(resolve_package_status(dn, None), "in_progress")
		self.assertEqual(resolve_package_hold(dn, None)["reason"], "Waiting for stock")
		self.assertEqual(
			build_unfulfilled_lines(order.items, {cstr(order.items[0].name): 1.0})[0]["qty"],
			2.0,
		)

	def test_payments_read_model_describes_cod_and_paid_states(self):
		from commera.orders.payments import (
			can_record_payment,
			describe_payment_method,
			describe_payment_state,
			group_receipt_payments,
			payment_read_scope,
			read_orders_payments_batch,
			read_paid_orders,
			read_refund_entries,
			read_refunds_by_request,
			require_payment_permission,
			settle_receipt_group,
		)

		order = make_test_sales_order(order_type="Shopping Cart", submit=True)
		order.db_set("custom_ecommerce_payment_mode", COD_PAYMENT_MODE, update_modified=False)
		order.reload()

		self.assertTrue(can_record_payment(order.name))
		require_payment_permission(order.name)
		scope = payment_read_scope()
		self.assertIsNotNone(scope)

		batch = read_orders_payments_batch([order.name], orders=[order], permitted_payments=scope)
		self.assertEqual(batch, {})
		paid = read_paid_orders([order.name], orders=[order], permitted_payments=scope)
		self.assertEqual(paid, {})
		self.assertEqual(describe_payment_state(order, paid)["key"], "cod")
		self.assertEqual(describe_payment_method(COD_PAYMENT_MODE), "Cash on delivery")
		self.assertEqual(group_receipt_payments([]), {})
		self.assertEqual(read_refund_entries([]), {})
		self.assertEqual(read_refunds_by_request([]), {})
		self.assertEqual(
			settle_receipt_group([], [], None, {}, order.name, 1.0, order.currency).payouts,
			[],
		)

	def test_lifecycle_read_model_tracks_order_stages_across_delivery(self):
		from commera.orders.lifecycle import (
			MAX_PAGE_LENGTH,
			STAGE_LABELS,
			STEP_SEQUENCE,
			describe_state,
			pick_stage,
			read_order_lifecycles,
			read_orders,
		)

		self.assertEqual(MAX_PAGE_LENGTH, 100)
		self.assertIn("to_fulfil", STAGE_LABELS)
		self.assertIn("shipped", STEP_SEQUENCE)

		order = make_test_sales_order(order_type="Shopping Cart", submit=True)
		loaded = read_orders([order.name])
		self.assertIn(cstr(order.name), loaded)
		loaded_order = loaded[cstr(order.name)]
		self.assertEqual(pick_stage(loaded_order, loaded_order.lifecycle), "to_fulfil")
		self.assertEqual(describe_state(loaded_order, loaded_order.lifecycle)["key"], "to_fulfil")

		dn = make_delivery_note(order.name)
		dn.insert()
		lifecycles = read_order_lifecycles([order.name])
		self.assertTrue(lifecycles[cstr(order.name)].has_draft_delivery_note)
		self.assertEqual(pick_stage(order, lifecycles[cstr(order.name)]), "delivery_note_drafted")

		dn.submit()
		order.reload()
		lifecycles = read_order_lifecycles([order.name])
		self.assertIn(cstr(dn.name), lifecycles[cstr(order.name)].delivery_notes)
		self.assertEqual(pick_stage(order, lifecycles[cstr(order.name)]), "fulfilled")


class TestOrdersCancellationAndReturnsSeam(IntegrationTestCase):
	def setUp(self):
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(frappe.clear_document_cache, "Commera Settings", "Commera Settings")
		self.addCleanup(frappe.db.rollback)
		self.shopper = make_website_user()
		self.other = make_website_user()
		self.order = make_test_sales_order(order_type="Shopping Cart", submit=True)
		self.order.db_set({"owner": self.shopper, "custom_ecommerce_payment_mode": COD_PAYMENT_MODE})
		self.order.reload()

	def test_can_cancel_order_and_orders_view_agree_with_validate_can_cancel(self):
		from commera.orders.cancellation import can_cancel_order, validate_can_cancel
		from commera.shop_themes.orders_view import build_order_detail_view

		# Open submitted order owned by shopper is cancellable everywhere.
		frappe.set_user(self.shopper)
		self.assertTrue(can_cancel_order(self.order))
		validate_can_cancel(self.order)
		self.assertTrue(build_order_detail_view(self.order.name)["can_cancel"])

		# Another user cannot cancel.
		frappe.set_user(self.other)
		self.assertFalse(can_cancel_order(self.order))
		self.assertRaises(frappe.ValidationError, validate_can_cancel, self.order)

		# A carrier Shipment in Ready To Ship (with no Delivery Note) must block both view and server.
		frappe.set_user("Administrator")
		insert_shipment_record(self.order.name, "Ready To Ship")
		frappe.set_user(self.shopper)
		self.order.reload()
		self.assertFalse(can_cancel_order(self.order))
		self.assertFalse(build_order_detail_view(self.order.name)["can_cancel"])
		self.assertRaisesRegex(
			frappe.ValidationError, "prepared for shipment", validate_can_cancel, self.order
		)

	def test_can_cancel_blocks_held_package_and_closed_or_on_hold_order(self):
		from commera.orders.cancellation import can_cancel_order, validate_can_cancel
		from commera.shop_themes.orders_view import build_order_detail_view

		# Draft held Delivery Note blocks both view and server validation.
		dn = make_delivery_note(self.order.name)
		dn.custom_fulfilment_status = "Processing"
		dn.custom_fulfilment_on_hold = 1
		dn.custom_hold_reason = "Address needs checking"
		dn.insert()

		frappe.set_user(self.shopper)
		self.order.reload()
		self.assertFalse(can_cancel_order(self.order))
		self.assertFalse(build_order_detail_view(self.order.name)["can_cancel"])
		self.assertRaises(frappe.ValidationError, validate_can_cancel, self.order)

		# Closed or On Hold Sales Order status without DN also blocks both view and server.
		frappe.set_user("Administrator")
		second = make_test_sales_order(order_type="Shopping Cart", submit=True)
		second.db_set({"owner": self.shopper, "status": "On Hold"})
		second.reload()
		frappe.set_user(self.shopper)
		self.assertFalse(can_cancel_order(second))
		self.assertFalse(build_order_detail_view(second.name)["can_cancel"])
		self.assertRaises(frappe.ValidationError, validate_can_cancel, second)

	def test_returns_domain_module_handles_return_state_and_request(self):
		from commera.orders.returns import get_return_state, get_returned_items_map, return_items

		frappe.db.set_single_value("Commera Settings", "return_period", 30)
		dn = make_delivery_note(self.order.name)
		dn.insert()
		dn.submit()

		before = get_return_state(self.order)
		self.assertEqual(before["returned_items"], [])
		self.assertEqual(before["returned_items_in_draft"], [])
		self.assertFalse(before["is_fully_returned"])

		item_code = self.order.items[0].item_code
		frappe.set_user(self.shopper)
		result = return_items(self.order.name, [{"item_code": item_code, "reason": "Size"}])
		self.assertTrue(result["success"])

		after = get_returned_items_map(self.order.name)
		self.assertEqual(after["returned_items_in_draft"], [item_code])
		self.assertEqual(after["returned_items"], [])
		self.assertRaisesRegex(
			frappe.ValidationError,
			"already been returned",
			return_items,
			self.order.name,
			[{"item_code": item_code, "reason": "Size"}],
		)


class TestFulfilOrderParitySeam(IntegrationTestCase):
	def setUp(self):
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(frappe.db.rollback)

	def test_fulfil_order_delivers_carrierless_order_without_shipped_stamp(self):
		from commera.api.admin.orders import fulfil_order
		from commera.orders.status import update_sales_order_ecommerce_status

		order = make_test_sales_order(order_type="Shopping Cart", submit=True)
		result = fulfil_order(order.name)
		dn = frappe.get_doc("Delivery Note", result["delivery_note"])
		update_sales_order_ecommerce_status(order.name)

		self.assertEqual(dn.docstatus, 1)
		self.assertFalse(dn.custom_fulfilment_status)
		self.assertEqual(
			frappe.db.get_value("Sales Order", order.name, "custom_ecommerce_status"),
			"Delivered",
		)

	def test_fulfil_items_sets_fulfilment_status_timestamp_and_logs_timeline_comment(self):
		from commera.api.admin.fulfilment import fulfil_items
		from commera.orders.packages import FULFILMENT_LOG_SUBJECT

		order = make_test_sales_order(order_type="Shopping Cart", submit=True)
		result = fulfil_items(order.name)
		dn = frappe.get_doc("Delivery Note", result["delivery_note"])

		self.assertEqual(dn.docstatus, 1)
		self.assertEqual(dn.custom_fulfilment_status, "Fulfilled")
		self.assertTrue(dn.custom_fulfilled_at)
		self.assertEqual(
			frappe.db.get_value("Sales Order", order.name, "custom_ecommerce_status"),
			"Shipped",
		)

		comments = frappe.get_all(
			"Comment",
			filters={
				"reference_doctype": "Sales Order",
				"reference_name": order.name,
				"comment_type": "Info",
				"subject": FULFILMENT_LOG_SUBJECT,
			},
			fields=["content"],
		)
		self.assertEqual(len(comments), 1)
		payload = frappe.parse_json(comments[0].content)
		self.assertIn("Package 1", payload["text"])
		self.assertEqual(payload["icon"], "lucide-truck")
