# Copyright (c) 2026, company@bwhstudios.com and Contributors
# Tests for package-based order fulfilment, tracking, holds, and payment recording.

import frappe
from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry
from frappe.core.doctype.user_permission.test_user_permission import create_user
from frappe.tests import IntegrationTestCase
from frappe.utils.data import flt

from commera.api.admin.fulfilment import (
	add_to_package,
	cancel_package_fulfilment,
	fulfil_items,
	get_linked_shipment_doc,
	get_order_due,
	hold_package,
	mark_package_delivered,
	mark_package_fulfilled,
	mark_package_not_delivered,
	mark_processing,
	read_order_payments_detail,
	record_label_printed,
	record_payment,
	release_package_hold,
	remove_from_package,
	set_package_tracking,
	split_package,
	unpack_package,
	validate_package_dn,
)
from commera.api.admin.orders import confirm_order, get_order, read_order_invoices
from commera.api.orders import get_order_payments
from commera.compat import make_sales_invoice
from commera.core import COD_PAYMENT_MODE
from commera.roles import COMMERA_ADMIN
from commera.shipping.testing import insert_shipment_record
from commera.tests.test_admin_orders import ITEM_RATE, make_test_sales_order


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
		record_payment(order_later.name, half, "Bank transfer")
		detail = get_order(order_later.name)
		self.assertEqual(len(detail["payments"]), 1)
		self.assertEqual(detail["payments"][0]["method"], "Bank transfer")
		self.assertEqual(flt(detail["paid_amount"]), half)

		record_payment(order_later.name, flt(order_later.grand_total) - half, "Courier remittance")
		detail = get_order(order_later.name)
		self.assertEqual(len(detail["payments"]), 2)
		self.assertEqual(flt(detail["paid_amount"]), flt(order_later.grand_total))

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
		from commera.api.admin.fulfilment import format_amount

		order = make_multi_item_order()
		dn = fulfil_items(order.name)["delivery_note"]
		frappe.db.set_value("Delivery Note", dn, "custom_fulfilment_status", None)
		frappe.db.set_value("Sales Order", order.name, "custom_ecommerce_status", "Delivered")
		package = get_order(order.name)["packages"][0]
		self.assertEqual(package["status"], "delivered")
		self.assertTrue(package["delivered_at"])
		self.assertEqual(format_amount(7098, "INR"), "₹7,098")
		self.assertEqual(format_amount(499.5, "INR"), "₹499.50")

	def test_direct_advance_keeps_order_currency_when_exchange_rate_changes(self):
		from commera.api.admin.fulfilment import read_orders_payments_batch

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
