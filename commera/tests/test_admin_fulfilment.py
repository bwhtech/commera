# Copyright (c) 2026, company@bwhstudios.com and Contributors
# Tests for package-based order fulfilment, tracking, holds, and payment recording.

import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest.mock import patch

import frappe
from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry
from frappe.core.doctype.user_permission.test_user_permission import create_user
from frappe.tests import IntegrationTestCase
from frappe.utils.data import flt

from commera.api.admin.fulfilment import (
	add_to_package,
	cancel_package_fulfilment,
	fulfil_items,
	hold_package,
	mark_package_delivered,
	mark_package_fulfilled,
	mark_package_not_delivered,
	mark_processing,
	record_label_printed,
	record_payment,
	release_package_hold,
	remove_from_package,
	set_package_tracking,
	split_package,
	unpack_package,
)
from commera.api.admin.orders import confirm_order, get_order
from commera.checkout.cod import COD_PAYMENT_MODE
from commera.orders.invoicing import book_order_payment, get_order_due, read_order_invoices
from commera.orders.payments import read_order_payments_detail
from commera.orders.picking import get_linked_shipment_doc, lock_sales_order, validate_package_dn
from commera.orders.refunds import get_order_payments
from commera.patches import close_shipment_booking_fields_after_submit
from commera.platform.compat import make_sales_invoice
from commera.platform.roles import COMMERA_ADMIN
from commera.shipping.providers import OFFLINE_SETTINGS_DOCTYPE
from commera.shipping.shipment import apply_booking_result
from commera.shipping.testing import insert_shipment_record
from commera.tests.test_admin_orders import (
	COMPANY,
	ITEM_GROUP,
	ITEM_RATE,
	get_company_account,
	make_shipping_rule,
	make_test_sales_order,
)

# Each sums to 30.999999999999996 unrounded, in any order: Python's sum() and a += loop alike.
SPLIT_OF_31 = (1.13, 8.04, 21.83)


def make_order_totalling(total):
	sales_order = make_test_sales_order(order_type="Shopping Cart", submit=False)
	sales_order.items[0].update({"qty": 1, "rate": total})
	sales_order.save()
	sales_order.db_set("custom_ecommerce_payment_mode", "Cash", update_modified=False)
	sales_order.reload()
	sales_order.submit()
	return sales_order


def record_queries(action) -> list[str]:
	"""Lower-cased SQL that `action` runs, in order, with identifier quotes normalised to `"`."""
	queries = []
	run_sql = frappe.db.sql

	def record(query, *args, **kwargs):
		queries.append(str(query).lower().replace("`", '"'))
		return run_sql(query, *args, **kwargs)

	with patch.object(frappe.db, "sql", side_effect=record):
		action()
	return queries


def locking_reads_before_insert(queries: list[str], doctype: str) -> list[str]:
	insert = f'insert into "tab{doctype.lower()}" '
	end = next(index for index, query in enumerate(queries) if query.lstrip().startswith(insert))
	return [query for query in queries[:end] if "for update" in query]


def make_multi_item_order(is_cod=False):
	sales_order = make_test_sales_order(order_type="Shopping Cart", submit=False)
	second_item = frappe.copy_doc(frappe.get_doc("Item", sales_order.items[0].item_code))
	second_item.item_code = f"ZZ-PKG-{frappe.generate_hash(length=8)}"
	second_item.item_name = "ZZ Second Package Item"
	second_item.insert(ignore_permissions=True)
	sales_order.append("items", {"item_code": second_item.name, "qty": 3, "rate": ITEM_RATE})
	sales_order.save()
	if is_cod:
		sales_order.db_set("custom_ecommerce_payment_mode", COD_PAYMENT_MODE, update_modified=False)
		sales_order.reload()
		confirm_order(sales_order.name)
	else:
		sales_order.db_set("custom_ecommerce_payment_mode", "Cash", update_modified=False)
		sales_order.reload()
		sales_order.submit()
	return sales_order.reload()


class TestAdminFulfilment(IntegrationTestCase):
	def test_split_cod_refund_is_counted_once_per_entry(self):
		from commera.api.admin.analytics import get_refund_totals_by_order
		from commera.api.admin.customers import get_customer
		from commera.api.admin.refunds import create_order_refund

		order = make_multi_item_order(is_cod=True)
		dn = fulfil_items(order.name)["delivery_note"]
		half = order.grand_total / 2
		before = get_customer(order.customer)["spent"]
		mark_package_delivered(order.name, dn, collected="cash", amount=half)
		record_payment(order.name, half)
		first = create_order_refund(order.name, half)["payment_entry"]
		second = create_order_refund(order.name, half)["payment_entry"]
		detail = get_order(order.name)
		self.assertCountEqual([row["name"] for row in detail["refunds"]], [first, second])
		self.assertAlmostEqual(get_customer(order.customer)["spent"], before)
		self.assertAlmostEqual(get_refund_totals_by_order([order.name])[order.name], order.base_grand_total)

	def test_processing_add_unpack_and_partial_split_lifecycle(self):
		order = make_multi_item_order()
		line1, line2 = order.items[0], order.items[1]

		res = mark_processing(order.name, [{"so_detail": line1.name, "qty": 1}])
		detail = get_order(order.name)
		self.assertEqual(len(detail["packages"]), 1)
		pkg = detail["packages"][0]
		self.assertEqual(pkg["id"], res["delivery_note"])
		self.assertEqual(pkg["no"], 1)
		self.assertEqual(pkg["status"], "in_progress")
		self.assertEqual(sum(line["qty"] for line in pkg["lines"]), 1)
		self.assertEqual(sum(line["qty"] for line in detail["unfulfilled_lines"]), 4)

		add_to_package(
			order.name, pkg["id"], [{"so_detail": line1.name, "qty": 1}, {"so_detail": line2.name, "qty": 1}]
		)
		detail = get_order(order.name)
		self.assertEqual(sum(line["qty"] for line in detail["packages"][0]["lines"]), 3)
		self.assertEqual(sum(line["qty"] for line in detail["unfulfilled_lines"]), 2)

		unpack_package(order.name, pkg["id"])
		detail = get_order(order.name)
		self.assertEqual(detail["packages"], [])
		self.assertEqual(sum(line["qty"] for line in detail["unfulfilled_lines"]), 5)

	def test_mid_pack_split_and_remove_from_package_lifecycle(self):
		order = make_multi_item_order()
		line1, line2 = order.items[0], order.items[1]

		p1 = mark_processing(order.name)["delivery_note"]
		record_label_printed(order.name, p1, "4 x 6 in")
		self.assertTrue(get_order(order.name)["packages"][0]["label_printed_at"])

		# Cannot split out all units into a new package; must leave at least 1 unit behind.
		with self.assertRaises(frappe.ValidationError):
			split_package(
				order.name,
				p1,
				[{"so_detail": line1.name, "qty": 2}, {"so_detail": line2.name, "qty": 3}],
			)

		# Split partial qty of line2 into Package 2; invalidates Package 1's printed label.
		split_res = split_package(order.name, p1, [{"so_detail": line2.name, "qty": 2}])
		p2 = split_res["delivery_note"]
		self.assertEqual((split_res["source_package_no"], split_res["package_no"]), (1, 2))
		self.assertTrue(split_res["label_invalidated"])

		detail = get_order(order.name)
		pkgs = {pkg["id"]: pkg for pkg in detail["packages"]}
		self.assertEqual(sum(line["qty"] for line in pkgs[p1]["lines"]), 3)
		self.assertEqual(sum(line["qty"] for line in pkgs[p2]["lines"]), 2)
		self.assertIsNone(pkgs[p1]["label_printed_at"])
		self.assertEqual(detail["unfulfilled_lines"], [])

		# Remove 1 unit from Package 1 back to To ship after reprinting its label.
		record_label_printed(order.name, p1, "4 x 6 in")
		rem_res = remove_from_package(order.name, p1, [{"so_detail": line2.name, "qty": 1}])
		self.assertFalse(rem_res["unpacked"])
		self.assertTrue(rem_res["label_invalidated"])

		detail = get_order(order.name)
		pkgs = {pkg["id"]: pkg for pkg in detail["packages"]}
		self.assertEqual(sum(line["qty"] for line in pkgs[p1]["lines"]), 2)
		self.assertIsNone(pkgs[p1]["label_printed_at"])
		self.assertEqual(sum(line["qty"] for line in detail["unfulfilled_lines"]), 1)

		# Adding the removed unit back to Package 2 clears Package 2's printed label too.
		record_label_printed(order.name, p2, "4 x 6 in")
		add_res = add_to_package(order.name, p2, [{"so_detail": line2.name, "qty": 1}])
		self.assertTrue(add_res["label_invalidated"])
		self.assertIsNone(
			{pkg["id"]: pkg for pkg in get_order(order.name)["packages"]}[p2]["label_printed_at"]
		)

		# Removing all units from Package 2 unpacks (deletes) it back to To ship.
		unpack_res = remove_from_package(order.name, p2, [{"so_detail": line2.name, "qty": 3}])
		self.assertTrue(unpack_res["unpacked"])
		detail = get_order(order.name)
		self.assertEqual([pkg["id"] for pkg in detail["packages"]], [p1])
		self.assertEqual(sum(line["qty"] for line in detail["unfulfilled_lines"]), 3)

		# Held or already-shipped packages refuse split and remove.
		hold_package(order.name, p1, "Waiting for stock")
		with self.assertRaises(frappe.ValidationError):
			split_package(order.name, p1, [{"so_detail": line1.name, "qty": 1}])
		with self.assertRaises(frappe.ValidationError):
			remove_from_package(order.name, p1, [{"so_detail": line1.name, "qty": 1}])
		release_package_hold(order.name, p1)
		mark_package_fulfilled(order.name, p1)
		with self.assertRaises(frappe.ValidationError):
			split_package(order.name, p1, [{"so_detail": line1.name, "qty": 1}])
		with self.assertRaises(frappe.ValidationError):
			remove_from_package(order.name, p1, [{"so_detail": line1.name, "qty": 1}])

	def test_fulfil_hold_tracking_deliver_and_undo_lifecycle(self):
		order = make_multi_item_order()
		line1, line2 = order.items[0], order.items[1]

		p1 = mark_processing(order.name, [{"so_detail": line1.name, "qty": 2}])["delivery_note"]
		p2 = fulfil_items(order.name, [{"so_detail": line2.name, "qty": 3}])["delivery_note"]

		# Hold Package 1 without blocking Package 2 or the Sales Order.
		hold_package(order.name, p1, "Waiting for stock", "Back Friday")
		self.assertNotEqual(frappe.db.get_value("Sales Order", order.name, "status"), "On Hold")

		# Package 2 can still receive tracking and be delivered while Package 1 is held.
		set_package_tracking(
			order.name,
			p2,
			"Delhivery",
			"1490 2231 8876",
			"https://www.delhivery.com/track/package/149022318876",
			notify=False,
		)
		record_label_printed(order.name, p2, "4 x 6 in")
		mark_package_delivered(order.name, p2)

		detail = get_order(order.name)
		pkgs = {pkg["id"]: pkg for pkg in detail["packages"]}
		self.assertEqual(pkgs[p1]["held"]["reason"], "Waiting for stock")
		self.assertEqual(pkgs[p1]["held"]["note"], "Back Friday")
		self.assertEqual(pkgs[p2]["status"], "delivered")
		self.assertEqual(pkgs[p2]["tracking"]["courier"], "Delhivery")
		self.assertEqual(pkgs[p2]["tracking"]["number"], "1490 2231 8876")
		self.assertTrue(pkgs[p2]["label_printed_at"])

		# Release Package 1 and mark it fulfilled, then cancel fulfilment to return items to Unfulfilled.
		release_package_hold(order.name, p1)
		mark_package_fulfilled(order.name, p1)
		self.assertEqual(
			frappe.db.get_value("Sales Order", order.name, "custom_ecommerce_status"),
			"Shipped",
		)

		cancel_package_fulfilment(order.name, p1)
		detail = get_order(order.name)
		self.assertEqual(len(detail["packages"]), 1)
		self.assertEqual(sum(line["qty"] for line in detail["unfulfilled_lines"]), 2)

		# Mark Package 2 as not delivered moves it back to fulfilled.
		mark_package_not_delivered(order.name, p2)
		detail = get_order(order.name)
		self.assertEqual(detail["packages"][0]["status"], "fulfilled")

	def test_cod_delivery_with_collection_and_later_payment(self):
		# Case 1: COD collected by UPI on delivery.
		order_upi = make_multi_item_order(is_cod=True)
		dn_upi = fulfil_items(order_upi.name)["delivery_note"]
		mark_package_delivered(order_upi.name, dn_upi, collected="upi")

		detail = get_order(order_upi.name)
		self.assertEqual(detail["state"]["key"], "delivered")
		self.assertEqual(detail["payment_state"]["key"], "paid")
		self.assertEqual(len(detail["payments"]), 1)
		self.assertEqual(detail["payments"][0]["method"], "UPI on delivery")
		self.assertEqual(flt(detail["paid_amount"]), flt(order_upi.grand_total))

		# Case 2: COD delivered without collection yet, then paid in two parts later.
		order_later = make_multi_item_order(is_cod=True)
		dn_later = fulfil_items(order_later.name)["delivery_note"]
		mark_package_delivered(order_later.name, dn_later, collected="no")

		self.assertEqual(len(read_order_invoices(order_later.name)), 1)
		self.assertEqual(get_order_payments(order_later.name), [])
		detail = get_order(order_later.name)
		self.assertEqual(detail["payment_state"]["key"], "cod")
		self.assertEqual(flt(detail["paid_amount"]), 0)

		half = flt(order_later.grand_total) / 2
		record_payment(order_later.name, half, "Bank transfer", expected_due=half * 2)
		with self.assertRaisesRegex(frappe.ValidationError, "balance changed"):
			record_payment(order_later.name, half, "Bank transfer", expected_due=half * 2)
		detail = get_order(order_later.name)
		self.assertEqual(len(detail["payments"]), 1)
		self.assertEqual(detail["payments"][0]["method"], "Bank transfer")
		self.assertEqual(flt(detail["paid_amount"]), half)

		record_payment(order_later.name, flt(order_later.grand_total) - half, "Courier remittance")
		detail = get_order(order_later.name)
		self.assertEqual(len(detail["payments"]), 2)
		self.assertEqual(flt(detail["paid_amount"]), flt(order_later.grand_total))

	def test_cod_delivery_rejects_replaying_an_omitted_amount_as_zero(self):
		order = make_multi_item_order(is_cod=True)
		delivery_note = fulfil_items(order.name)["delivery_note"]
		key = frappe.generate_hash()
		result = mark_package_delivered(order.name, delivery_note, collected="cash", request_key=key)

		self.assertEqual(
			mark_package_delivered(order.name, delivery_note, collected="cash", request_key=key), result
		)
		with self.assertRaisesRegex(frappe.ValidationError, "different booking details"):
			mark_package_delivered(order.name, delivery_note, collected="cash", amount=0, request_key=key)
		self.assertEqual(len(read_order_payments_detail(order.name)), 1)

	def test_linked_cod_delivery_preserves_collection_choice(self):
		for collected in (None, "no", "upi"):
			with self.subTest(collected=collected):
				order = make_multi_item_order(is_cod=True)
				dn = fulfil_items(order.name)["delivery_note"]
				insert_shipment_record(order.name, "Ready To Ship", dn)
				amount = flt(order.grand_total) / 2
				kwargs = {} if collected is None else {"collected": collected, "amount": amount}
				mark_package_delivered(order.name, dn, **kwargs)
				self.assertEqual(len(read_order_invoices(order.name)), 1)
				payments = read_order_payments_detail(order.name)
				if collected == "upi":
					self.assertEqual(len(payments), 1)
					self.assertEqual(payments[0]["method"], "UPI on delivery")
					self.assertEqual(payments[0]["amount"], amount)
					self.assertEqual(get_order_due(order), amount)
				else:
					self.assertEqual(payments, [])
					self.assertEqual(get_order_due(order), flt(order.grand_total))

	def test_partial_receipts_report_partly_paid_until_fully_paid(self):
		for is_cod in (True, False):
			with self.subTest(is_cod=is_cod):
				order = make_multi_item_order(is_cod=is_cod)
				half = flt(order.grand_total) / 2
				record_payment(order.name, half)
				self.assertEqual(get_order(order.name)["payment_state"]["key"], "partially_paid")
				record_payment(order.name, half)
				self.assertEqual(get_order(order.name)["payment_state"]["key"], "paid")

	def test_tracking_survives_a_mail_queue_failure(self):
		order = make_multi_item_order()
		dn = fulfil_items(order.name)["delivery_note"]
		with patch(
			"commera.orders.fulfilment_actions.send_tracking_email",
			side_effect=RuntimeError("queue unavailable"),
		):
			result = set_package_tracking(order.name, dn, "Other", "12345", "", notify=True)
		self.assertFalse(result["notified"])
		self.assertEqual(get_order(order.name)["packages"][0]["tracking"]["number"], "12345")

	def test_over_selection_and_invalid_tracking_url_are_refused(self):
		order = make_multi_item_order()
		line1 = order.items[0]

		with self.assertRaises(frappe.ValidationError):
			mark_processing(order.name, [{"so_detail": line1.name, "qty": 99}])

		dn = fulfil_items(order.name)["delivery_note"]
		with self.assertRaises(frappe.ValidationError):
			set_package_tracking(order.name, dn, "Other", "12345", "javascript:alert(1)")

		with self.assertRaises(frappe.ValidationError):
			record_payment(order.name, 0, "Cash")

	def test_warehouse_user_cannot_collect_payments(self):
		order = make_multi_item_order(is_cod=True)
		dn = fulfil_items(order.name)["delivery_note"]
		create_user("package-warehouse@example.com", "Stock User")
		frappe.set_user("package-warehouse@example.com")
		self.addCleanup(frappe.set_user, "Administrator")
		self.assertTrue(frappe.has_permission("Delivery Note", doc=dn, ptype="write"))
		self.assertFalse(get_order(order.name)["can_record_payment"])
		for collected in ("cash", "upi"):
			with self.assertRaises(frappe.PermissionError):
				mark_package_delivered(order.name, dn, collected=collected)
		with self.assertRaises(frappe.PermissionError):
			record_payment(order.name, 1)
		mark_package_delivered(order.name, dn, collected="no")
		self.assertEqual(read_order_payments_detail(order.name), [])

	def test_warehouse_user_does_not_see_recorded_cod_payment_events(self):
		order = make_multi_item_order(is_cod=True)
		fulfil_items(order.name)
		record_payment(order.name, 1, "Courier remittance")

		admin_events = get_order(order.name)["fulfilment_events"]
		payment_events = {event["id"] for event in admin_events if event["icon"] == "lucide-banknote"}
		self.assertTrue(payment_events)

		stock_user = create_user("package-payment-reader@example.com", "Stock User")
		with self.set_user(stock_user.name):
			detail = get_order(order.name)

		self.assertEqual(detail["payments"], [])
		visible_ids = {event["id"] for event in detail["fulfilment_events"]}
		self.assertTrue(visible_ids)
		self.assertTrue(payment_events.isdisjoint(visible_ids))

	def test_commera_admin_package_lifecycle(self):
		order = make_multi_item_order(is_cod=True)
		create_user("package-admin@example.com", COMMERA_ADMIN)
		frappe.set_user("package-admin@example.com")
		self.addCleanup(frappe.set_user, "Administrator")
		line = order.items[0]
		dn = mark_processing(order.name, [{"so_detail": line.name, "qty": 1}])["delivery_note"]
		add_to_package(order.name, dn, [{"so_detail": line.name, "qty": 1}])
		split_dn = split_package(order.name, dn, [{"so_detail": line.name, "qty": 1}])["delivery_note"]
		remove_from_package(order.name, split_dn, [{"so_detail": line.name, "qty": 1}])
		unpack_package(order.name, dn)
		dn = fulfil_items(order.name)["delivery_note"]
		hold_package(order.name, dn, "Other")
		release_package_hold(order.name, dn)
		set_package_tracking(order.name, dn, "Courier", "AWB-ADMIN")
		mark_package_delivered(order.name, dn, collected="no")
		mark_package_not_delivered(order.name, dn)
		cancel_package_fulfilment(order.name, dn)
		record_payment(order.name, order.grand_total)
		self.assertEqual(get_order_due(order), 0)

	def test_invalid_collection_and_omitted_cod_collection(self):
		order = make_multi_item_order(is_cod=True)
		dn = fulfil_items(order.name)["delivery_note"]
		with self.assertRaises(frappe.ValidationError):
			mark_package_delivered(order.name, dn, collected="yes")
		self.assertNotEqual(frappe.db.get_value("Delivery Note", dn, "custom_fulfilment_status"), "Delivered")
		mark_package_delivered(order.name, dn, collected=None)
		self.assertEqual(get_order_due(order), order.grand_total)
		self.assertEqual(read_order_payments_detail(order.name), [])
		self.assertTrue(read_order_invoices(order.name))

	def test_partial_invoice_payment_allocates_across_invoices(self):
		order = make_multi_item_order()
		invoice = make_sales_invoice(order.name)
		invoice.items = [invoice.items[0]]
		invoice.calculate_taxes_and_totals()
		invoice.insert()
		invoice.submit()
		payment = record_payment(order.name, order.grand_total)
		entry = frappe.get_doc("Payment Entry", payment["payment_entry"])
		self.assertEqual(len(entry.references), 2)
		self.assertEqual(entry.unallocated_amount, 0)
		self.assertEqual(get_order_due(order), 0)

	def test_payment_split_across_orders_credits_allocated_share(self):
		first = make_test_sales_order()
		second = make_test_sales_order(submit=False)
		second.customer = first.customer
		second.save()
		second.submit()
		entry = get_payment_entry("Sales Order", first.name, party_amount=100, bank_amount=100)
		entry.references[0].allocated_amount = 40
		entry.append(
			"references",
			{"reference_doctype": "Sales Order", "reference_name": second.name, "allocated_amount": 60},
		)
		entry.reference_no = "SPLIT-TEST"
		entry.reference_date = first.transaction_date
		entry.insert()
		entry.submit()
		self.assertEqual(read_order_payments_detail(first.name)[0]["amount"], 40)
		self.assertEqual(read_order_payments_detail(second.name)[0]["amount"], 60)
		self.assertEqual(get_order(first.name)["paid_amount"], 40)
		self.assertEqual(get_order_due(first), first.grand_total - 40)

	def test_mixed_order_package_and_shared_shipment_are_refused(self):
		first = make_multi_item_order()
		second = make_multi_item_order()
		dn = mark_processing(first.name)["delivery_note"]
		note = frappe.get_doc("Delivery Note", dn)
		note.items[0].db_set("against_sales_order", second.name)
		with self.assertRaises(frappe.ValidationError):
			validate_package_dn(first.name, dn)
		note.items[0].db_set("against_sales_order", first.name)
		other = mark_processing(second.name)["delivery_note"]
		shipment_name = insert_shipment_record(first.name, "Ready To Ship", dn)
		shipment = frappe.get_doc("Shipment", shipment_name)
		shipment.append("shipment_delivery_note", {"delivery_note": other}).db_insert()
		with self.assertRaises(frappe.ValidationError):
			get_linked_shipment_doc(dn)
		with self.assertRaises(frappe.ValidationError):
			hold_package(first.name, dn, "Other")
		self.assertFalse(frappe.db.get_value("Delivery Note", dn, "custom_fulfilment_on_hold"))

	def test_booked_hold_restores_status_and_lifecycle_syncs_tracking(self):
		order = make_multi_item_order()
		dn = fulfil_items(order.name)["delivery_note"]
		name = insert_shipment_record(order.name, "Ready To Ship", dn)
		frappe.db.set_value("Shipment", name, {"custom_order_ref": "BOOKED-1", "awb_number": "AWB-1"})
		hold_package(order.name, dn, "Other")
		shipment = frappe.get_doc("Shipment", name)
		self.assertEqual(shipment.custom_status_before_hold, "Ready To Ship")
		with self.assertRaises(frappe.ValidationError):
			shipment.cancel()
		release_package_hold(order.name, dn)
		shipment.reload()
		self.assertEqual(shipment.custom_shipment_status, "Ready To Ship")
		self.assertFalse(shipment.custom_status_before_hold)
		with self.assertRaises(frappe.ValidationError):
			cancel_package_fulfilment(order.name, dn)
		set_package_tracking(order.name, dn, "Courier", "AWB-2")
		shipment.reload()
		self.assertEqual((shipment.status, shipment.tracking_status), ("Booked", "In Progress"))
		mark_package_delivered(order.name, dn)
		shipment.reload()
		self.assertEqual((shipment.status, shipment.tracking_status), ("Completed", "Delivered"))

	def test_only_the_carrier_reply_sets_a_booked_shipments_cost_and_id(self):
		self.addCleanup(frappe.clear_cache, doctype="Shipment")
		close_shipment_booking_fields_after_submit.execute()
		order = make_multi_item_order()
		dn = fulfil_items(order.name)["delivery_note"]
		shipment = frappe.get_doc("Shipment", insert_shipment_record(order.name, "Draft", dn))
		shipment.flags.ignore_mandatory = True

		apply_booking_result(shipment, {"shipment_ref": "SHP-1", "awb": "AWB-1", "cost_amount": 42})

		booked = frappe.db.get_value(
			"Shipment", shipment.name, ["shipment_id", "shipment_amount", "awb_number"]
		)
		self.assertEqual(booked, ("SHP-1", 42, "AWB-1"))
		shipment.shipment_amount = 1
		with self.assertRaises(frappe.UpdateAfterSubmitError):
			shipment.save()

	def test_tracking_can_update_a_shipment_with_a_legacy_provider_name(self):
		self.addCleanup(frappe.clear_cache, doctype="Shipment")
		order = make_multi_item_order()
		dn = fulfil_items(order.name)["delivery_note"]
		name = insert_shipment_record(order.name, "Ready To Ship", dn)
		profile = frappe.get_doc(
			{
				"doctype": "Shipping Provider Profile",
				"__newname": f"Tracking {frappe.generate_hash(length=8)}",
				"provider_settings": OFFLINE_SETTINGS_DOCTYPE,
			}
		).insert()
		frappe.db.set_value(
			"Shipment", name, {"service_provider": "Old Provider", "custom_shipping_provider": profile.name}
		)

		close_shipment_booking_fields_after_submit.execute()
		set_package_tracking(order.name, dn, "Courier", "AWB-2")

		self.assertEqual(
			frappe.db.get_value("Shipment", name, ["service_provider", "awb_number"]),
			(profile.name, "AWB-2"),
		)

	def test_shared_invoice_receipt_only_credits_each_orders_item_share(self):
		first = make_test_sales_order()
		second = make_test_sales_order(submit=False)
		second.customer = first.customer
		second.save()
		second.submit()
		invoice = make_sales_invoice(first.name)
		other = make_sales_invoice(second.name)
		for row in other.items:
			invoice.append("items", row.as_dict())
		invoice.calculate_taxes_and_totals()
		invoice.insert()
		invoice.submit()
		before = [get_order_due(order) for order in (first, second)]
		with self.assertRaisesRegex(frappe.ValidationError, "shares an invoice"):
			record_payment(first.name, 100)
		self.assertEqual([get_order_due(order) for order in (first, second)], before)
		self.assertEqual(read_order_payments_detail(first.name), [])
		self.assertEqual(read_order_payments_detail(second.name), [])
		invoice.reload()
		self.assertEqual(invoice.outstanding_amount, invoice.grand_total)
		entry = get_payment_entry("Sales Invoice", invoice.name, party_amount=100, bank_amount=100)
		entry.reference_no = "SHARED-INVOICE"
		entry.reference_date = first.transaction_date
		entry.insert()
		entry.submit()
		self.assertEqual(read_order_payments_detail(first.name)[0]["amount"], 50)
		self.assertEqual(read_order_payments_detail(second.name)[0]["amount"], 50)

	def test_legacy_delivered_package_and_timeline_money(self):
		from commera.orders.packages import format_amount

		order = make_multi_item_order()
		dn = fulfil_items(order.name)["delivery_note"]
		# Submitted outside Commera: no fulfilled/delivered stamps, so both fall back to the posting time.
		frappe.db.set_value(
			"Delivery Note",
			dn,
			{
				"custom_fulfilment_status": None,
				"custom_fulfilled_at": None,
				"custom_delivered_at": None,
				"posting_time": "09:05:00",
			},
		)
		frappe.db.set_value("Sales Order", order.name, "custom_ecommerce_status", "Delivered")
		package = get_order(order.name)["packages"][0]
		self.assertEqual(package["status"], "delivered")
		posted_at = f"{frappe.db.get_value('Delivery Note', dn, 'posting_date')} 09:05:00"
		self.assertEqual((package["fulfilled_at"], package["delivered_at"]), (posted_at, posted_at))
		self.assertEqual(format_amount(7098, "INR"), "₹7,098")
		self.assertEqual(format_amount(499.5, "INR"), "₹499.50")

	def test_direct_advance_keeps_order_currency_when_exchange_rate_changes(self):
		from commera.orders.payments import read_orders_payments_batch

		order = make_test_sales_order(submit=False)
		order.currency = "USD"
		order.conversion_rate = 80
		order.items[0].rate = 100
		order.save()
		order.submit()

		entry = get_payment_entry("Sales Order", order.name, party_amount=100, bank_amount=8400)
		entry.paid_from_account_currency = "USD"
		entry.source_exchange_rate = 84
		entry.reference_no = "FX-ADVANCE"
		entry.reference_date = order.transaction_date
		entry.flags.ignore_validate = True
		entry.db_insert()
		for row in entry.references:
			row.parent = entry.name
			row.parenttype = "Payment Entry"
			row.parentfield = "references"
			row.allocated_amount = 100
			row.db_insert()
		frappe.db.set_value(
			"Payment Entry",
			entry.name,
			{
				"docstatus": 1,
				"payment_type": "Receive",
				"paid_from_account_currency": "USD",
				"source_exchange_rate": 84,
			},
		)

		batch = read_orders_payments_batch([order.name])[order.name]
		self.assertEqual(batch.received, 100.0)
		self.assertEqual(batch.base_received, 8400.0)
		self.assertEqual(get_order_due(order), 100.0)

	def test_splitting_and_partial_packing_allocate_fixed_charges_without_duplication(self):
		def make_priced_order_with_fee(item_qtys=(1, 1), rate=100.0, fee=20.0, use_shipping_rule=False):
			rule = make_shipping_rule(fee) if use_shipping_rule else None
			order = make_test_sales_order(
				order_type="Shopping Cart",
				submit=False,
				shipping_rule=rule.name if rule else None,
			)
			order.items[0].qty = item_qtys[0]
			order.items[0].rate = rate
			for qty in item_qtys[1:]:
				extra = frappe.copy_doc(frappe.get_doc("Item", order.items[0].item_code))
				extra.item_code = f"ZZ-FEE-{frappe.generate_hash(length=8)}"
				extra.item_name = "ZZ Fee Test Item"
				extra.insert(ignore_permissions=True)
				order.append("items", {"item_code": extra.name, "qty": qty, "rate": rate})
			if not use_shipping_rule:
				order.append(
					"taxes",
					{
						"charge_type": "Actual",
						"account_head": get_company_account(),
						"description": "Delivery Charges",
						"tax_amount": fee,
					},
				)
			order.save()
			order.submit()
			return order.reload()

		# Case 1: Split a packed package with two $100 items and a $20 Actual delivery fee (and via Shipping Rule).
		for use_rule in (False, True):
			with self.subTest(use_shipping_rule=use_rule):
				order = make_priced_order_with_fee((1, 1), 100.0, 20.0, use_shipping_rule=use_rule)
				self.assertEqual(flt(order.grand_total, 2), 220.0)
				p1 = mark_processing(order.name)["delivery_note"]
				p2 = split_package(order.name, p1, [{"so_detail": order.items[1].name, "qty": 1}])[
					"delivery_note"
				]
				dn1 = frappe.get_doc("Delivery Note", p1)
				dn2 = frappe.get_doc("Delivery Note", p2)
				self.assertEqual(flt(dn1.grand_total, 2), 110.0)
				self.assertEqual(flt(dn2.grand_total, 2), 110.0)
				self.assertEqual(flt(dn1.grand_total + dn2.grand_total, 2), 220.0)

		# Case 2: Remove 1 item from a $220 package, then pack or add it back without duplicating the $20 fee.
		order = make_priced_order_with_fee((1, 1), 100.0, 20.0)
		p1 = mark_processing(order.name)["delivery_note"]
		remove_from_package(order.name, p1, [{"so_detail": order.items[1].name, "qty": 1}])
		self.assertEqual(flt(frappe.get_doc("Delivery Note", p1).grand_total, 2), 110.0)
		p2 = mark_processing(order.name, [{"so_detail": order.items[1].name, "qty": 1}])["delivery_note"]
		self.assertEqual(
			flt(
				frappe.get_doc("Delivery Note", p1).grand_total
				+ frappe.get_doc("Delivery Note", p2).grand_total,
				2,
			),
			220.0,
		)
		unpack_package(order.name, p2)
		add_to_package(order.name, p1, [{"so_detail": order.items[1].name, "qty": 1}])
		self.assertEqual(flt(frappe.get_doc("Delivery Note", p1).grand_total, 2), 220.0)

		# Case 3: Uneven 3-way split ($20 across three $100 items) conserves every cent.
		order3 = make_priced_order_with_fee((1, 1, 1), 100.0, 20.0)
		d1 = mark_processing(order3.name)["delivery_note"]
		d2 = split_package(order3.name, d1, [{"so_detail": order3.items[1].name, "qty": 1}])["delivery_note"]
		d3 = split_package(order3.name, d1, [{"so_detail": order3.items[2].name, "qty": 1}])["delivery_note"]
		combined = sum(flt(frappe.get_doc("Delivery Note", name).grand_total, 2) for name in (d1, d2, d3))
		self.assertEqual(flt(combined, 2), 320.0)

	def test_packing_slip_blocks_invalidating_split_remove_and_unpack(self):
		order = make_multi_item_order()
		line1, line2 = order.items[0], order.items[1]
		p1 = mark_processing(order.name)["delivery_note"]
		dn = frappe.get_doc("Delivery Note", p1)
		row2 = next(row for row in dn.items if row.so_detail == line2.name)

		ps = frappe.get_doc(
			{
				"doctype": "Packing Slip",
				"delivery_note": p1,
				"from_case_no": 1,
				"to_case_no": 1,
				"items": [
					{
						"item_code": row2.item_code,
						"item_name": row2.item_name,
						"qty": 3,
						"dn_detail": row2.name,
					}
				],
			}
		)
		ps.insert()
		ps.submit()

		with self.assertRaisesRegex(frappe.ValidationError, "Packing Slip"):
			split_package(order.name, p1, [{"dn_detail": row2.name, "qty": 1}])
		with self.assertRaisesRegex(frappe.ValidationError, "Packing Slip"):
			remove_from_package(order.name, p1, [{"dn_detail": row2.name, "qty": 1}])
		with self.assertRaisesRegex(frappe.ValidationError, "Packing Slip"):
			unpack_package(order.name, p1)

		# Splitting an unrelated unpacked row still succeeds, and the source package remains shippable.
		split_package(order.name, p1, [{"so_detail": line1.name, "qty": 2}])
		dn.reload()
		self.assertEqual(len(dn.items), 1)
		self.assertEqual((flt(dn.items[0].qty), flt(dn.items[0].packed_qty)), (3.0, 3.0))

		# Cancelling the Packing Slip unblocks splitting the previously packed row.
		ps.reload()
		ps.cancel()
		split_package(order.name, p1, [{"dn_detail": row2.name, "qty": 1}])
		mark_package_fulfilled(order.name, p1)
		self.assertEqual(frappe.db.get_value("Delivery Note", p1, "docstatus"), 1)

	def test_split_and_remove_target_exact_dn_detail_and_preserve_warehouse_and_batch(self):
		warehouses = frappe.get_all(
			"Warehouse",
			filters={"company": COMPANY, "is_group": 0, "disabled": 0, "warehouse_type": ["in", ["", None]]},
			pluck="name",
		)
		while len(warehouses) < 2:
			wh = frappe.get_doc(
				{
					"doctype": "Warehouse",
					"warehouse_name": f"ZZ Split WH {frappe.generate_hash(length=6)}",
					"company": COMPANY,
				}
			).insert(ignore_permissions=True)
			warehouses.append(wh.name)
		wh1, wh2 = warehouses[0], warehouses[1]

		order = make_test_sales_order(order_type="Shopping Cart", submit=False)
		item = frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": f"ZZ-BATCH-{frappe.generate_hash(length=8)}",
				"item_name": "ZZ Batched Item",
				"item_group": ITEM_GROUP,
				"stock_uom": "Nos",
				"is_stock_item": 1,
				"has_batch_no": 1,
				"allow_negative_stock": 1,
			}
		).insert(ignore_permissions=True)
		batch1 = frappe.get_doc(
			{"doctype": "Batch", "batch_id": f"B1-{frappe.generate_hash(length=6)}", "item": item.name}
		).insert(ignore_permissions=True)
		batch2 = frappe.get_doc(
			{"doctype": "Batch", "batch_id": f"B2-{frappe.generate_hash(length=6)}", "item": item.name}
		).insert(ignore_permissions=True)

		order.items = []
		order.append("items", {"item_code": item.name, "qty": 3, "rate": ITEM_RATE, "warehouse": wh1})
		order.save()
		order.submit()
		so_detail = order.items[0].name

		p1 = mark_processing(order.name)["delivery_note"]
		dn = frappe.get_doc("Delivery Note", p1)
		row1 = dn.items[0]
		row1.qty = 1
		row1.warehouse = wh1
		row1.use_serial_batch_fields = 1
		row1.batch_no = batch1.name
		row2_dict = row1.as_dict()
		for meta in ("name", "parent", "parentfield", "parenttype", "idx"):
			row2_dict.pop(meta, None)
		row2_dict.update({"qty": 2, "warehouse": wh2, "use_serial_batch_fields": 1, "batch_no": batch2.name})
		dn.append("items", row2_dict)
		dn.set_warehouse = None
		dn.save()
		dn.reload()
		dni1, dni2 = dn.items[0].name, dn.items[1].name

		pkg = get_order(order.name)["packages"][0]
		self.assertEqual([line["dn_detail"] for line in pkg["lines"]], [dni1, dni2])

		# Splitting 1 unit from row 2 leaves row 1 untouched and preserves row 2's warehouse and batch.
		p2 = split_package(order.name, p1, [{"dn_detail": dni2, "so_detail": so_detail, "qty": 1}])[
			"delivery_note"
		]
		dn.reload()
		dn2 = frappe.get_doc("Delivery Note", p2)
		self.assertEqual(
			[(r.name, r.warehouse, r.batch_no, flt(r.qty)) for r in dn.items],
			[
				(dni1, wh1, batch1.name, 1.0),
				(dni2, wh2, batch2.name, 1.0),
			],
		)
		self.assertEqual(
			[(r.warehouse, r.batch_no, flt(r.qty), r.so_detail) for r in dn2.items],
			[
				(wh2, batch2.name, 1.0, so_detail),
			],
		)

		# Removing the remaining unit of row 2 removes only row 2, keeping row 1 intact.
		remove_from_package(order.name, p1, [{"dn_detail": dni2, "so_detail": so_detail, "qty": 1}])
		dn.reload()
		self.assertEqual(
			[(r.name, r.warehouse, r.batch_no, flt(r.qty)) for r in dn.items],
			[
				(dni1, wh1, batch1.name, 1.0),
			],
		)

	def test_stale_label_revision_is_rejected_after_package_change(self):
		order = make_multi_item_order()
		line2 = order.items[1]
		p1 = mark_processing(order.name)["delivery_note"]
		rev_before = get_order(order.name)["packages"][0]["revision"]

		split_package(order.name, p1, [{"so_detail": line2.name, "qty": 1}])

		with self.assertRaisesRegex(frappe.ValidationError, "changed"):
			record_label_printed(order.name, p1, "4 x 6 in", revision=rev_before)
		pkgs = {pkg["id"]: pkg for pkg in get_order(order.name)["packages"]}
		self.assertIsNone(pkgs[p1]["label_printed_at"])
		self.assertNotEqual(pkgs[p1]["revision"], rev_before)

		record_label_printed(order.name, p1, "4 x 6 in", revision=pkgs[p1]["revision"])
		pkgs = {pkg["id"]: pkg for pkg in get_order(order.name)["packages"]}
		self.assertTrue(pkgs[p1]["label_printed_at"])

	def test_split_preserves_zero_rounded_manual_discount(self):
		order = make_test_sales_order(order_type="Shopping Cart", submit=False)
		order.items[0].qty = 1
		order.items[0].rate = 1.0
		for rate in (1.0, 100.0):
			extra = frappe.copy_doc(frappe.get_doc("Item", order.items[0].item_code))
			extra.item_code = f"ZZ-DISC-{frappe.generate_hash(length=8)}"
			extra.item_name = "ZZ Discount Test Item"
			extra.insert(ignore_permissions=True)
			order.append("items", {"item_code": extra.name, "qty": 1, "rate": rate})
		order.apply_discount_on = "Grand Total"
		order.discount_amount = 0.01
		order.save()
		order.submit()
		order.reload()

		cheap1, cheap2, expensive = order.items[0], order.items[1], order.items[2]
		p1 = mark_processing(
			order.name, [{"so_detail": cheap1.name, "qty": 1}, {"so_detail": cheap2.name, "qty": 1}]
		)["delivery_note"]
		self.assertEqual(flt(frappe.get_doc("Delivery Note", p1).discount_amount, 2), 0.0)

		p2 = split_package(order.name, p1, [{"so_detail": cheap2.name, "qty": 1}])["delivery_note"]
		self.assertEqual(flt(frappe.get_doc("Delivery Note", p1).discount_amount, 2), 0.0)
		self.assertEqual(flt(frappe.get_doc("Delivery Note", p2).discount_amount, 2), 0.0)

		p3 = mark_processing(order.name, [{"so_detail": expensive.name, "qty": 1}])["delivery_note"]
		self.assertEqual(flt(frappe.get_doc("Delivery Note", p3).discount_amount, 2), 0.01)
		combined = sum(flt(frappe.get_doc("Delivery Note", name).grand_total, 2) for name in (p1, p2, p3))
		self.assertEqual(flt(combined, 2), flt(order.grand_total, 2))

	def test_split_preserves_pick_list_references(self):
		from commera.orders.picking import deduct_picks_from_dn

		dn = frappe.new_doc("Delivery Note")
		row1 = dn.append(
			"items",
			{
				"name": "DNI-1",
				"item_code": "ITEM-1",
				"qty": 2,
				"against_pick_list": "PL-001",
				"pick_list_item": "PLI-001",
			},
		)
		dn.append(
			"items",
			{
				"name": "DNI-2",
				"item_code": "ITEM-2",
				"qty": 1,
				"against_pick_list": "PL-002",
				"pick_list_item": "PLI-002",
			},
		)

		moved = deduct_picks_from_dn(dn, {row1.name: 1})
		self.assertEqual(len(moved), 1)
		self.assertEqual(moved[0]["qty"], 1.0)
		self.assertEqual(moved[0]["against_pick_list"], "PL-001")
		self.assertEqual(moved[0]["pick_list_item"], "PLI-001")
		self.assertEqual(dn.items[0].qty, 1.0)
		self.assertEqual(dn.items[0].against_pick_list, "PL-001")
		self.assertEqual(dn.items[1].against_pick_list, "PL-002")

	def test_split_preserves_draft_discount_basis_on_fixed_discount(self):
		order = make_test_sales_order(order_type="Shopping Cart", submit=False)
		order.items[0].qty = 1
		order.items[0].rate = 100.0
		extra = frappe.copy_doc(frappe.get_doc("Item", order.items[0].item_code))
		extra.item_code = f"ZZ-BASIS-{frappe.generate_hash(length=8)}"
		extra.item_name = "ZZ Basis Test Item"
		extra.insert(ignore_permissions=True)
		order.append("items", {"item_code": extra.name, "qty": 1, "rate": 100.0})
		order.append(
			"taxes",
			{
				"charge_type": "On Net Total",
				"account_head": get_company_account(),
				"description": "VAT 10%",
				"rate": 10.0,
			},
		)
		order.apply_discount_on = "Grand Total"
		order.save()
		order.submit()

		p1 = mark_processing(order.name)["delivery_note"]
		dn1 = frappe.get_doc("Delivery Note", p1)
		dn1.apply_discount_on = "Net Total"
		dn1.discount_amount = 20.0
		dn1.save()
		self.assertEqual(flt(dn1.grand_total, 2), 198.0)

		p2 = split_package(order.name, p1, [{"so_detail": order.items[1].name, "qty": 1}])["delivery_note"]
		dn1.reload()
		dn2 = frappe.get_doc("Delivery Note", p2)
		self.assertEqual((dn1.apply_discount_on, dn2.apply_discount_on), ("Net Total", "Net Total"))
		self.assertEqual(flt(dn1.grand_total, 2), 99.0)
		self.assertEqual(flt(dn2.grand_total, 2), 99.0)
		self.assertEqual(flt(dn1.grand_total + dn2.grand_total, 2), 198.0)

	def test_carrier_cod_label_mismatch_is_flagged_and_blocked_after_payment(self):
		order = make_multi_item_order(is_cod=True)
		p1 = mark_processing(order.name)["delivery_note"]
		shipment_name = insert_shipment_record(order.name, "Ready To Ship", p1)
		frappe.db.set_value(
			"Shipment",
			shipment_name,
			{
				"custom_cod": 1,
				"custom_cod_amount": flt(order.grand_total, 2),
				"custom_label_url": "https://carrier.example/cod-label.pdf",
			},
		)

		pkg = get_order(order.name)["packages"][0]
		self.assertIsNone(pkg["carrier_label_mismatch"])
		record_label_printed(order.name, p1, "4 x 6 in", revision=pkg["revision"])

		# Partial payment leaves a smaller COD balance than booked on the carrier label.
		half = flt(order.grand_total / 2, 2)
		record_payment(order.name, half, "Cash")
		refreshed = get_order(order.name)["packages"][0]
		self.assertEqual(
			refreshed["carrier_label_mismatch"],
			{"booked_cod": flt(order.grand_total, 2), "expected_cod": flt(order.grand_total - half, 2)},
		)
		with self.assertRaisesRegex(frappe.ValidationError, "Cancel and rebook shipment"):
			record_label_printed(order.name, p1, "4 x 6 in", revision=refreshed["revision"])

		# Full payment makes the order prepaid while the booked carrier label still demands COD.
		record_payment(order.name, flt(order.grand_total - half, 2), "Cash")
		refreshed = get_order(order.name)["packages"][0]
		self.assertEqual(
			refreshed["carrier_label_mismatch"],
			{"booked_cod": flt(order.grand_total, 2), "expected_cod": 0.0},
		)
		with self.assertRaisesRegex(frappe.ValidationError, "Cancel and rebook shipment"):
			record_label_printed(order.name, p1, "4 x 6 in", revision=refreshed["revision"])

	def test_a_package_shows_only_links_that_are_web_addresses(self):
		order = make_multi_item_order()
		delivery_note = mark_processing(order.name)["delivery_note"]
		shipment = insert_shipment_record(order.name, "Ready To Ship", delivery_note)
		links = ("custom_label_url", "tracking_url")
		for stored, shown in (
			("https://carrier.example/1", "https://carrier.example/1"),
			("javascript:alert(1)", ""),
		):
			with self.subTest(stored):
				frappe.db.set_value(
					"Shipment", shipment, {"awb_number": "AWB-1", **dict.fromkeys(links, stored)}
				)
				package = get_order(order.name)["packages"][0]
				self.assertEqual((package["label_url"] or "", package["tracking"]["url"]), (shown, shown))

		frappe.db.set_value("Shipment", shipment, "tracking_url", None)
		frappe.db.set_value("Delivery Note", delivery_note, "custom_tracking_url", "javascript:alert(1)")
		self.assertEqual(get_order(order.name)["packages"][0]["tracking"]["url"], "")

	def test_split_serial_numbers_uses_stock_uom_conversion_factor(self):
		from commera.orders.picking import split_serial_numbers

		row = frappe._dict(
			item_code="SERIAL-BOX",
			qty=2.0,
			conversion_factor=6.0,
			serial_no=", ".join(f"SN-{i:02d}" for i in range(1, 13)),
		)
		row.precision = lambda field: 2
		moved = split_serial_numbers(row, 1.0, dropping=False)
		self.assertEqual(moved.splitlines(), [f"SN-{i:02d}" for i in range(7, 13)])
		self.assertEqual(row.serial_no.splitlines(), [f"SN-{i:02d}" for i in range(1, 7)])

	def test_stale_label_revision_is_rejected_after_cod_payment(self):
		order = make_multi_item_order(is_cod=True)
		p1 = mark_processing(order.name)["delivery_note"]
		rev_before = get_order(order.name)["packages"][0]["revision"]

		record_payment(order.name, order.grand_total, "Cash")
		with self.assertRaisesRegex(frappe.ValidationError, "changed"):
			record_label_printed(order.name, p1, "4 x 6 in", revision=rev_before)
		self.assertIsNone(get_order(order.name)["packages"][0]["label_printed_at"])

		rev_after = get_order(order.name)["packages"][0]["revision"]
		self.assertNotEqual(rev_after, rev_before)
		record_label_printed(order.name, p1, "4 x 6 in", revision=rev_after)
		self.assertTrue(get_order(order.name)["packages"][0]["label_printed_at"])

	def test_fulfilment_reads_packages_and_payments_as_committed_under_the_order_lock(self):
		"""A plain read keeps the snapshot from before the lock wait: it misses a package or payment
		committed meanwhile, so the waiting request books a second one."""
		order = make_multi_item_order()

		queries = record_queries(lambda: fulfil_items(order.name))
		locks = locking_reads_before_insert(queries, "Delivery Note")
		self.assertTrue(any('from "tabdelivery note item"' in query for query in locks))

		queries = record_queries(lambda: record_payment(order.name, 1))
		locks = locking_reads_before_insert(queries, "Payment Entry")
		self.assertTrue(any('"tabpayment entry reference"' in query for query in locks))

	def test_payments_that_add_up_to_the_total_fire_order_paid(self):
		order = make_order_totalling(31)
		self.assertEqual(flt(order.grand_total), 31)

		with patch("commera.orders.invoicing.fire_event") as fire_event:
			for amount in SPLIT_OF_31:
				record_payment(order.name, amount, "Bank transfer")

		self.assertEqual(get_order_due(order), 0)
		fire_event.assert_called_once_with("order_paid", "Sales Order", order.name)

	def test_balance_and_payment_replay_after_first_invoice_commits(self):
		order = make_order_totalling(31)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		site, sites_path = frappe.local.site, frappe.local.sites_path
		snapshot_open = Event()
		start_lock = Event()

		def read_due_after_lock():
			frappe.init(site, sites_path=sites_path)
			try:
				frappe.connect()
				self.assertEqual(read_order_payments_detail(order.name), [])
				snapshot_open.set()
				self.assertTrue(start_lock.wait(timeout=10))
				from commera.platform.db import retry_on_deadlock

				def read_due():
					return get_order_due(lock_sales_order(order.name))

				if frappe.db.db_type == "postgres":
					read_due = retry_on_deadlock(read_due)
				return read_due()
			finally:
				frappe.destroy()

		key = frappe.generate_hash()
		payment = None
		try:
			with ThreadPoolExecutor(max_workers=1) as executor:
				balance = executor.submit(read_due_after_lock)
				try:
					self.assertTrue(snapshot_open.wait(timeout=10))
					payment = record_payment(order.name, 1, request_key=key)
					start_lock.set()
					with self.assertRaises(TimeoutError):
						balance.result(timeout=0.1)
					frappe.db.commit()  # nosemgrep: frappe-manual-commit
					self.assertEqual(balance.result(timeout=10), 30)
				finally:
					start_lock.set()
					frappe.db.rollback()

			ledger_filter = {"voucher_type": "Payment Entry", "voucher_no": payment["payment_entry"]}
			ledger_rows = frappe.db.get_values("GL Entry", ledger_filter, ["name", "debit", "credit"])
			self.assertTrue(ledger_rows)
			self.assertEqual(record_payment(order.name, "1.0", request_key=key), payment)
			with self.assertRaisesRegex(frappe.ValidationError, "different booking details"):
				record_payment(order.name, 2, request_key=key)
			self.assertEqual(len(read_order_payments_detail(order.name)), 1)
			self.assertCountEqual(
				frappe.db.get_values("GL Entry", ledger_filter, ["name", "debit", "credit"]), ledger_rows
			)
			self.assertEqual(get_order_due(lock_sales_order(order.name)), 30)
		finally:
			frappe.db.rollback()
			for entry in get_order_payments(order.name):
				frappe.get_doc("Payment Entry", entry.name).cancel()
			for invoice in read_order_invoices(order.name):
				frappe.get_doc("Sales Invoice", invoice).cancel()
			order.reload().cancel()
			if payment:
				frappe.db.delete("Commera Booking Request", {"result": json.dumps(payment)})
			frappe.db.commit()  # nosemgrep: frappe-manual-commit

	def test_same_payment_key_waits_for_the_first_claim(self):
		for commit_first in (True, False):
			with self.subTest(commit_first=commit_first):
				self.check_payment_key_race(commit_first)

	def check_payment_key_race(self, commit_first):
		order = make_order_totalling(31)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		site, sites_path, user = frappe.local.site, frappe.local.sites_path, frappe.session.user
		key = frappe.generate_hash()
		waiting = Event()

		def book_on_second_connection():
			frappe.init(site, sites_path=sites_path)
			try:
				frappe.connect()
				frappe.set_user(user)
				sql = frappe.db.sql

				def signal_claim(query, *args, **kwargs):
					if str(query).lower().startswith("insert") and "tabCommera Booking Request" in str(query):
						waiting.set()
					return sql(query, *args, **kwargs)

				with (
					patch.object(frappe.db, "sql", side_effect=signal_claim),
					patch(
						"commera.api.admin.fulfilment.book_order_payment", wraps=book_order_payment
					) as book,
				):
					result = record_payment(order.name, 1, request_key=key)
				frappe.db.commit()  # nosemgrep: frappe-manual-commit
				return result, book.call_count
			finally:
				frappe.destroy()

		first = result = None
		try:
			first = record_payment(order.name, 1, request_key=key)
			with ThreadPoolExecutor(max_workers=1) as executor:
				second = executor.submit(book_on_second_connection)
				try:
					self.assertTrue(waiting.wait(timeout=10))
					with self.assertRaises(TimeoutError):
						second.result(timeout=0.1)
					if commit_first:
						frappe.db.commit()  # nosemgrep: frappe-manual-commit
					else:
						frappe.db.rollback()
				finally:
					frappe.db.rollback()
				result, bookings = second.result(timeout=10)

			self.assertEqual(bookings, 0 if commit_first else 1)
			if commit_first:
				self.assertEqual(result, first)
			self.assertEqual(
				[entry.name for entry in get_order_payments(order.name)], [result["payment_entry"]]
			)
			self.assertEqual(record_payment(order.name, 1, request_key=key), result)
		finally:
			frappe.db.rollback()
			for entry in get_order_payments(order.name):
				frappe.get_doc("Payment Entry", entry.name).cancel()
			for invoice in read_order_invoices(order.name):
				frappe.get_doc("Sales Invoice", invoice).cancel()
			order.reload().cancel()
			if payment := result or first:
				frappe.db.delete("Commera Booking Request", {"result": json.dumps(payment)})
			frappe.db.commit()  # nosemgrep: frappe-manual-commit

	def test_due_keeps_three_decimal_currency_amounts(self):
		order = make_order_totalling(31)
		payment = record_payment(order.name, 1)
		entry = frappe.get_doc("Payment Entry", payment["payment_entry"])
		frappe.db.set_value("Payment Entry Reference", entry.references[0].name, "allocated_amount", 1.001)
		get_precision = frappe.get_precision

		def order_precision(doctype, fieldname, currency=None, doc=None):
			if doctype == "Sales Order" and fieldname == "grand_total" and currency == order.currency:
				return 3
			if doctype == "Payment Entry" and fieldname == "paid_amount" and currency is None:
				return 2
			return get_precision(doctype, fieldname, currency, doc)

		with patch("frappe.get_precision", side_effect=order_precision):
			self.assertEqual(get_order_due(order), 29.999)
			with self.assertRaisesRegex(frappe.ValidationError, "exceed the due balance"):
				record_payment(order.name, 30)
