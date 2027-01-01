# Copyright (c) 2026, company@bwhstudios.com and Contributors
# Refunds are the money path: these run the real capture chain (Sales Order -> Sales Invoice ->
# Payment Entry) rather than hand-building a Payment Entry, because the bug under test was that the
# refund lookup never matched what that chain actually writes.

from unittest.mock import Mock, patch

import frappe
from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry
from erpnext.accounts.utils import unlink_ref_doc_from_payment_entries
from frappe.tests import IntegrationTestCase
from frappe.utils.data import flt

from commera.api.admin.analytics import get_revenue_report
from commera.api.admin.customers import get_customers
from commera.api.admin.orders import (
	cancel_order,
	get_customer_summary,
	get_order,
	get_orders,
	read_paid_orders,
)
from commera.api.admin.refunds import create_order_refund, get_sales_order_refund_status
from commera.commera_payment_gateways.doctype.gateway_payment_request.gateway_payment_request import (
	GatewayPaymentRequest,
)
from commera.orders.invoicing import create_payment_entry, create_sales_invoice, read_order_invoices
from commera.orders.packages import log_fulfilment_event
from commera.orders.payments import OriginalPaymentEntry
from commera.orders.refunds import cancel_failed_refund_entries, cancel_shopper_order, get_order_payments
from commera.orders.totals import get_rounded_or_grand_total
from commera.platform.roles import COMMERA_ADMIN
from commera.tests.test_admin_customers import make_customer, make_item, make_webshop_order
from commera.tests.test_admin_fulfilment import (
	SPLIT_OF_31,
	locking_reads_before_insert,
	make_order_totalling,
	record_queries,
)
from commera.tests.test_admin_orders import COMPANY, ITEM_RATE, make_test_sales_order
from commera.tests.test_order_access import make_staff_user
from commera.tests.test_return_credit_notes import (
	COD_CHARGE,
	SHIPPING,
	TAX_RATE,
	get_credit_notes,
	make_delivery_return,
	make_order,
	return_items,
	ship,
)
from commera.tests.test_server_cart import commit_on_other_connection

try:
	from erpnext.selling.doctype.sales_order.mapper import make_delivery_note
except ImportError:
	from erpnext.selling.doctype.sales_order.sales_order import make_delivery_note

GATEWAY = "ZZ Refund Gateway"
CASH_ACCOUNT = "Cash - LSD"


def create_refund_payment_entry(order_id, amount=None, expected_version=None):
	return create_order_refund(order_id, amount=amount, expected_version=expected_version)["payment_entry"]


class TestOrderRefunds(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.ensure_mode_of_payment()

	@classmethod
	def tearDownClass(cls):
		super().tearDownClass()
		# The Mode of Payment is created outside the per-test rollback, so it has to be swept up here.
		frappe.db.rollback()
		frappe.delete_doc("Mode of Payment", GATEWAY, ignore_missing=True, force=True)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit

	@classmethod
	def ensure_mode_of_payment(cls):
		"""refund_on_payment_entry only mirrors a payout when the mode of payment is named after the gateway."""
		if not frappe.db.exists("Mode of Payment", GATEWAY):
			frappe.get_doc(
				{"doctype": "Mode of Payment", "mode_of_payment": GATEWAY, "enabled": 1, "type": "Bank"}
			).insert(ignore_permissions=True)

		# get_default_bank_cash_account refuses to post a Payment Entry without this row.
		mode_of_payment = frappe.get_doc("Mode of Payment", GATEWAY)
		if not any(row.company == COMPANY for row in mode_of_payment.accounts):
			mode_of_payment.append("accounts", {"company": COMPANY, "default_account": CASH_ACCOUNT})
			mode_of_payment.save(ignore_permissions=True)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit

	def make_paid_order(self, sales_order=None):
		"""An order billed and captured the way checkout does it, gateway session and all."""
		sales_order = sales_order or make_test_sales_order()
		sales_order.db_set("custom_ecommerce_payment_mode", GATEWAY, update_modified=False)
		self.gateway_reference = f"zz_session_{frappe.generate_hash(length=10)}"
		create_sales_invoice(sales_order, GATEWAY, flt(sales_order.grand_total), self.gateway_reference)
		return sales_order.reload()

	def make_cod_order(self):
		sales_order = make_test_sales_order()
		sales_order.db_set("custom_ecommerce_payment_mode", "COD", update_modified=False)
		return sales_order.reload()

	def test_a_prepaid_order_is_refundable(self):
		"""The regression: the capture is booked against the Sales Invoice, so a Payment Entry
		Reference lookup keyed on "Sales Order" found nothing and reported every order unrefundable."""
		sales_order = self.make_paid_order()

		self.assertEqual(
			frappe.get_all(
				"Payment Entry Reference",
				filters={"reference_doctype": "Sales Order", "reference_name": sales_order.name},
			),
			[],
			"the old lookup should still match nothing - that is the bug",
		)

		status = get_sales_order_refund_status(sales_order.name)

		self.assertTrue(status["can_refund"])
		self.assertIsNone(status["reason"])
		self.assertAlmostEqual(status["refundable_amount"], flt(sales_order.grand_total))
		self.assertEqual(status["currency"], sales_order.currency)

	def test_an_order_with_rounding_off_shows_and_refunds_its_grand_total(self):
		sales_order = make_test_sales_order(submit=False)
		sales_order.disable_rounded_total = 1
		sales_order.save()
		sales_order.submit()
		sales_order = self.make_paid_order(sales_order)
		order_row = frappe.db.get_value(
			"Sales Order",
			sales_order.name,
			["grand_total", "rounded_total", "disable_rounded_total"],
			as_dict=True,
		)

		status = get_sales_order_refund_status(sales_order.name)

		self.assertEqual(flt(sales_order.rounded_total), 0)
		self.assertTrue(status["can_refund"])
		self.assertAlmostEqual(status["refundable_amount"], flt(sales_order.grand_total))
		self.assertAlmostEqual(get_rounded_or_grand_total(order_row), flt(sales_order.grand_total))

	def test_the_capture_is_found_through_the_sales_invoice(self):
		sales_order = self.make_paid_order()

		payments = get_order_payments(sales_order.name)

		self.assertEqual(len(payments), 1)
		self.assertEqual(payments[0].reference_no, self.gateway_reference)
		self.assertEqual(payments[0].mode_of_payment, GATEWAY)

	def test_a_cod_order_reports_a_reason_instead_of_raising(self):
		sales_order = self.make_cod_order()

		status = get_sales_order_refund_status(sales_order.name)

		self.assertFalse(status["can_refund"])
		self.assertIn("delivery", status["reason"].lower())
		self.assertEqual(status["refundable_amount"], 0.0)

	def test_an_unpaid_order_reports_a_reason_instead_of_raising(self):
		sales_order = make_test_sales_order()
		sales_order.db_set("custom_ecommerce_payment_mode", GATEWAY, update_modified=False)

		status = get_sales_order_refund_status(sales_order.name)

		self.assertFalse(status["can_refund"])
		self.assertIn("no payment", status["reason"].lower())

	def test_receipt_determines_whether_refunding_moves_money(self):
		order = self.make_paid_order()
		offline = get_sales_order_refund_status(order.name)
		self.assertTrue(offline["manual"])
		request = self.make_refund_request(order, refunded=0)
		request.db_set({"status": "Paid", "currency_code": order.currency})
		order.db_set("custom_ecommerce_payment_mode", "COD")
		online = get_sales_order_refund_status(order.name)
		self.assertFalse(online["manual"])
		self.assertNotEqual(offline["version"], online["version"])

	def test_mpesa_requires_manual_payout_and_blocks_shopper_cancellation(self):
		from commera.commera_payment_gateways.doctype.gateway_payment_request.test_gateway_payment_request import (
			TestMpesaPaymentRequest,
		)

		TestMpesaPaymentRequest.configure_mpesa(self)
		self.addCleanup(frappe.clear_document_cache, "Mpesa Gateway Settings", "Mpesa Gateway Settings")
		self.addCleanup(frappe.clear_document_cache, "Payment Gateway Profile", "M-Pesa")
		order = self.make_paid_order()
		order.db_set("custom_ecommerce_payment_mode", "M-Pesa")
		self.assertTrue(get_sales_order_refund_status(order.name)["manual"])
		with self.assertRaisesRegex(frappe.ValidationError, "manual refund"):
			cancel_shopper_order(order.name)
		self.assertEqual(order.reload().docstatus, 1)
		self.assertFalse(self.refunds_for(order))

	def test_a_reviewed_refund_cannot_move_to_a_different_balance(self):
		order = self.make_paid_order()
		review = get_sales_order_refund_status(order.name)
		create_refund_payment_entry(order.name, 10, expected_version=review["version"])
		with self.assertRaisesRegex(frappe.ValidationError, "refund has changed"):
			create_refund_payment_entry(order.name, 10, expected_version=review["version"])
		self.assertEqual(get_sales_order_refund_status(order.name)["amount_refunded"], 10)

	def test_a_full_refund_creates_a_matching_pay_payment_entry(self):
		sales_order = self.make_paid_order()

		refund = frappe.get_doc("Payment Entry", create_refund_payment_entry(sales_order.name))

		self.assertEqual(refund.payment_type, "Pay")
		self.assertEqual(refund.docstatus, 1)
		self.assertAlmostEqual(flt(refund.paid_amount), flt(sales_order.grand_total))
		# Both are load-bearing for refund_on_payment_entry, which will not mirror the
		# payout to the gateway unless the reference_no and the mode of payment both match.
		self.assertEqual(refund.reference_no, self.gateway_reference)
		self.assertEqual(refund.mode_of_payment, GATEWAY)

	def test_refund_totals_keep_three_decimal_order_currency_amounts(self):
		order = self.make_paid_order(make_order_totalling(31))
		refund = create_refund_payment_entry(order.name, 1)
		frappe.db.set_value("Payment Entry", refund, {"paid_amount": 1.001, "base_paid_amount": 1.001})
		get_precision = frappe.get_precision

		def order_precision(doctype, fieldname, currency=None, doc=None):
			if doctype == "Sales Order" and fieldname == "grand_total" and currency == order.currency:
				return 3
			if doctype == "Payment Entry" and fieldname == "paid_amount" and currency is None:
				return 2
			return get_precision(doctype, fieldname, currency, doc)

		with patch("frappe.get_precision", side_effect=order_precision):
			self.assertEqual(get_sales_order_refund_status(order.name)["refundable_amount"], 29.999)
			self.assertEqual(read_paid_orders([order.name])[order.name].refunded, 1.001)

	def test_a_gateway_reservation_limits_the_staff_refund_before_submit(self):
		order = self.make_paid_order(make_order_totalling(31))
		request = self.make_refund_request(order, refunded=3)
		frappe.get_doc(
			{
				"doctype": "Gateway Refund",
				"name": frappe.generate_hash(length=12),
				"payment_request": request.name,
				"status": "Pending",
				"amount": 10,
			}
		).db_insert()

		self.assertEqual(get_sales_order_refund_status(order.name)["refundable_amount"], 18)
		with self.assertRaisesRegex(frappe.ValidationError, "refund is pending"):
			cancel_shopper_order(order.name)
		self.assertEqual(order.reload().docstatus, 1)
		with self.assertRaisesRegex(frappe.ValidationError, "between 0 and 18"):
			create_refund_payment_entry(order.name, 19)
		self.assertEqual(self.refunds_for(order), [])

	def make_refund_request(self, order, refunded, amount=None):
		request = frappe.get_doc(
			{
				"doctype": "Gateway Payment Request",
				"name": frappe.generate_hash(length=12),
				"ref_doctype": "Sales Order",
				"ref_docname": order.name,
				"order_ref": self.gateway_reference,
				"gateway": GATEWAY,
				"amount": order.grand_total if amount is None else amount,
				"refund_amount": refunded,
			}
		)
		request.db_insert()
		return request

	def test_gateway_settlement_allows_cancellation_without_another_refund(self):
		order = self.make_paid_order(make_order_totalling(31))
		self.make_refund_request(order, refunded=31)

		status = get_sales_order_refund_status(order.name)
		self.assertFalse(status["can_refund"])
		self.assertEqual(status["amount_refunded"], 31)
		rows = get_orders(conditions=[["customer", "=", order.customer]])["orders"]
		row = next(row for row in rows if row["name"] == order.name)
		self.assertEqual(
			(row["payment_state"]["key"], get_order(order.name)["payment_state"]["key"]),
			("refunded", "refunded"),
		)
		cancel_shopper_order(order.name)
		self.assertEqual(order.reload().docstatus, 2)
		self.assertEqual(self.refunds_for(order), [])

	def test_mixed_payments_cancel_once_one_receipt_covers_the_balance(self):
		order = make_order_totalling(100)
		order.db_set("custom_ecommerce_payment_mode", GATEWAY, update_modified=False)
		self.gateway_reference = f"zz_session_{frappe.generate_hash(length=10)}"
		invoice = create_sales_invoice(order, GATEWAY, 60, self.gateway_reference)
		create_payment_entry(invoice, "Cash", 40, f"manual-{self.gateway_reference}")
		request = self.make_refund_request(order, refunded=0, amount=60)

		with self.assertRaisesRegex(frappe.ValidationError, "Contact the store to cancel"):
			cancel_shopper_order(order.name)

		self.assertEqual(order.reload().docstatus, 1)
		self.assertEqual(self.refunds_for(order), [])

		# Once the gateway share is settled, the cash receipt alone covers the rest.
		request.db_set("refund_amount", 60)
		cancel_shopper_order(order.name)
		self.assertEqual(order.reload().docstatus, 2)
		self.assertEqual([flt(refund.paid_amount) for refund in self.refunds_for(order)], [40])

	def test_an_offline_refund_of_a_gateway_payment_limits_the_gateway_refund(self):
		order = self.make_paid_order(make_order_totalling(100))
		self.make_refund_request(order, refunded=0)
		refund = create_refund_payment_entry(order.name, 60)
		frappe.db.set_value("Payment Entry", refund, "mode_of_payment", "Wire Transfer")

		self.assertEqual(get_sales_order_refund_status(order.name)["refundable_amount"], 40)

	def test_a_migrated_gateway_refund_is_not_counted_again_as_offline(self):
		order = self.make_paid_order(make_order_totalling(100))
		request = self.make_refund_request(order, refunded=0)
		refund = create_refund_payment_entry(order.name, 60)
		request.db_set({"refund_amount": 60, "refund_payment_entries": refund})
		frappe.get_doc(
			{
				"doctype": "Gateway Refund",
				"name": frappe.generate_hash(length=12),
				"payment_request": request.name,
				"status": "Processed",
				"amount": 60,
			}
		).db_insert()
		self.assertEqual(get_sales_order_refund_status(order.name)["refundable_amount"], 40)

		# An amended payout still resolves to the entry the request recorded.
		original = frappe.get_doc("Payment Entry", refund)
		original.cancel()
		amended = frappe.copy_doc(original)
		amended.update({"amended_from": original.name, "docstatus": 0})
		amended.insert(ignore_permissions=True)
		amended.submit()
		self.assertEqual(get_sales_order_refund_status(order.name)["refundable_amount"], 40)

	def test_a_twice_amended_refund_resolves_to_its_original_and_the_lists_load(self):
		order = self.make_paid_order(make_order_totalling(100))
		self.make_refund_request(order, refunded=0)
		original = create_refund_payment_entry(order.name, 60)
		payout = frappe.get_doc("Payment Entry", original)
		for _attempt in range(2):
			payout.cancel()
			amendment = frappe.copy_doc(payout)
			amendment.update({"amended_from": payout.name, "docstatus": 0})
			amendment.insert(ignore_permissions=True)
			amendment.submit()
			payout = amendment

		payment = frappe.qb.DocType("Payment Entry")
		resolved = (
			frappe.qb.from_(payment)
			.select(OriginalPaymentEntry(payment))
			.where(payment.name == payout.name)
			.run(pluck=True)
		)
		self.assertEqual(resolved, [original])

		orders = {row["name"]: row for row in get_orders(search=order.name)["orders"]}
		self.assertIn(order.name, orders)
		customers = {row["id"]: row for row in get_customers(search=order.customer)["customers"]}
		self.assertIn(order.customer, customers)
		self.assertTrue(get_revenue_report(days=7))
		self.assertEqual(read_paid_orders([order.name])[order.name].refunded, 60)

	def test_the_order_list_leaves_out_a_gateway_refund_the_user_cannot_read(self):
		order = self.make_paid_order(make_order_totalling(100))
		request = self.make_refund_request(order, refunded=0)
		refund = create_refund_payment_entry(order.name, 60)
		request.db_set("refund_amount", 60)
		frappe.get_doc(
			{
				"doctype": "Gateway Refund",
				"name": frappe.generate_hash(length=12),
				"payment_request": request.name,
				"payment_entry": refund,
				"status": "Processed",
				"amount": 60,
			}
		).db_insert()
		receipt = get_order_payments(order.name)[0]
		user = make_staff_user(COMMERA_ADMIN)
		frappe.get_doc(
			{"doctype": "User Permission", "user": user, "allow": "Payment Entry", "for_value": receipt.name}
		).insert(ignore_permissions=True)
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user(user)
		detail = get_order(order.name)
		rows = get_orders(conditions=[["customer", "=", order.customer]])["orders"]
		listed = next(row for row in rows if row["name"] == order.name)
		self.assertEqual(detail["refunded_amount"], 0)
		self.assertEqual(detail["payment_state"]["key"], "paid")
		self.assertEqual(listed["payment_state"]["key"], "paid")
		self.assertEqual(get_sales_order_refund_status(order.name)["amount_refunded"], 0)

	def test_an_unmarked_payout_is_shared_across_receipts_with_the_same_reference(self):
		customer, item = make_customer(), make_item()
		orders = [
			make_webshop_order(customer, item, rate=100, submit=True, payment_mode="Cash") for _ in range(2)
		]
		reference = frappe.generate_hash(length=12)
		for order in orders:
			create_sales_invoice(order, "Cash", 100, reference)
		payout = create_refund_payment_entry(orders[0].name, 100)
		frappe.db.set_value("Payment Entry", payout, "remarks", "Offline payout")
		for order in orders:
			status = get_sales_order_refund_status(order.name)
			self.assertEqual((status["amount_refunded"], status["refundable_amount"]), (50, 50))
			self.assertEqual(get_order(order.name)["refunded_amount"], 50)
		self.assertEqual(get_customer_summary(customer)["spent"], 100)
		self.assertEqual(get_customer_summary(customer)["refunded_orders"], 0)
		frappe.db.set_value("Payment Entry", payout, "remarks", f"Refund for Sales Order {orders[0].name}")
		self.assertEqual(get_order(orders[0].name)["refunded_amount"], 100)
		self.assertEqual(get_order(orders[1].name)["refunded_amount"], 0)
		self.assertEqual(get_customer_summary(customer)["refunded_orders"], 1)
		frappe.db.set_value("Payment Entry", payout, "remarks", "Offline payout")
		frappe.get_doc("Sales Order", orders[0].name).update_status("Draft")
		cancel_shopper_order(orders[0].name)
		self.assertCountEqual([row.paid_amount for row in self.refunds_for(orders[0])], [100, 50])

	def test_cancellation_reverses_the_receipt_currency_amount(self):
		frappe.db.set_single_value(
			"Accounts Settings", "allow_multi_currency_invoices_against_single_party_account", 1
		)
		order = make_test_sales_order(order_type="Shopping Cart", submit=False)
		order.currency = "USD"
		order.conversion_rate = 0.8
		order.items[0].update({"qty": 1, "rate": 100})
		order.save()
		order.submit()
		self.make_paid_order(order)
		request = self.make_refund_request(order, refunded=0)
		request.db_set({"status": "Paid", "currency_code": order.currency})
		self.assertEqual(get_sales_order_refund_status(order.name)["refundable_amount"], 100)
		with patch("bwh_payments_core.engine.payment_request.GatewayPaymentRequestMixin.refund") as mirror:
			cancel_shopper_order(order.name)
		payout = self.refunds_for(order)[0]
		self.assertEqual(payout.paid_amount, 80)
		self.assertEqual(mirror.call_args.args, (100,))

		self.record_failed_payout(request, payout.name)
		status = get_sales_order_refund_status(order.name)
		self.assertTrue(status["can_refund"])
		self.assertEqual(status["refundable_amount"], 100)

	def make_foreign_currency_capture(self):
		order = self.make_paid_order(make_order_totalling(100))
		receipt = frappe.get_doc("Payment Entry", get_order_payments(order.name)[0].name)
		invoice = frappe.get_doc("Sales Invoice", receipt.references[0].reference_name)
		# Keep the fixture's ledger in INR and model a USD order and capture booked at different rates.
		order.db_set({"currency": "USD", "conversion_rate": 1.2})
		invoice.db_set({"currency": "USD", "party_account_currency": "USD", "conversion_rate": 1.2})
		receipt.db_set(
			{
				"paid_from_account_currency": "USD",
				"paid_to_account_currency": "USD",
				"source_exchange_rate": 1.1,
				"target_exchange_rate": 1.1,
				"base_paid_amount": 110,
			}
		)
		request = self.make_refund_request(order, refunded=0)
		request.db_set({"status": "Paid", "currency_code": "USD"})
		return order, receipt, request

	def test_cancel_can_refund_the_full_native_receipt_after_an_exchange_rate_change(self):
		order, receipt, _ = self.make_foreign_currency_capture()
		self.assertEqual(get_sales_order_refund_status(order.name)["refundable_amount"], 100)
		# The synthetic currency metadata sits over an INR ledger, so verify the planned payout.
		with patch("commera.orders.refunds.submit_refund_payment_entry") as submit:
			cancel_shopper_order(order.name)
		name, capture, amount = submit.call_args.args
		self.assertEqual((name, capture.name, amount), (order.name, receipt.name, 100))

	def test_processed_gateway_refund_uses_its_native_amount_to_dedupe_a_payout(self):
		order, receipt, request = self.make_foreign_currency_capture()
		# At capture the gateway USD rate was 1.20. The independently booked payout used 1.10.
		receipt.db_set({"base_paid_amount": 120, "source_exchange_rate": 1.2, "target_exchange_rate": 1.2})
		order.db_set("conversion_rate", 1.3)
		with patch("bwh_payments_core.engine.payment_request.GatewayPaymentRequestMixin.refund"):
			payout = create_refund_payment_entry(order.name, 50)
		frappe.db.set_value(
			"Payment Entry",
			payout,
			{"paid_from_account_currency": "USD", "source_exchange_rate": 1.1, "base_paid_amount": 55},
		)
		request.db_set("refund_amount", 50)
		frappe.get_doc(
			{
				"doctype": "Gateway Refund",
				"payment_request": request.name,
				"payment_entry": payout,
				"amount": 50,
				"status": "Processed",
			}
		).db_insert()
		self.assertEqual(get_sales_order_refund_status(order.name)["amount_refunded"], 50)
		self.assertEqual(get_order(order.name)["refunded_amount"], 50)
		self.assertEqual(get_customer_summary(order.customer)["spent"], 65)

		request.db_set("refund_amount", 60)
		self.assertEqual(get_sales_order_refund_status(order.name)["amount_refunded"], 60)
		self.assertEqual(get_order(order.name)["refunded_amount"], 60)
		self.assertEqual(get_customer_summary(order.customer)["spent"], 53)

	def test_order_detail_uses_the_same_receipt_scope_for_the_timeline_badge_and_balance(self):
		order, receipt, _ = self.make_foreign_currency_capture()
		visible_order = self.make_paid_order(make_order_totalling(100))
		visible_receipt = get_order_payments(visible_order.name)[0]
		user = make_staff_user(COMMERA_ADMIN)
		frappe.get_doc(
			{
				"doctype": "User Permission",
				"user": user,
				"allow": "Payment Entry",
				"for_value": visible_receipt.name,
			}
		).insert(ignore_permissions=True)
		log_fulfilment_event(order.name, "100 received · private method", "lucide-banknote", tone="green")
		self.assertEqual(get_order(order.name)["payments"][0]["id"], receipt.name)
		with self.set_user(user):
			detail = get_order(order.name)
		self.assertEqual(detail["payments"], [])
		self.assertEqual(detail["payment_state"]["key"], "pending")
		self.assertEqual((detail["paid_amount"], detail["amount_due"]), (0, 100))
		self.assertFalse(any(event.get("icon") == "lucide-banknote" for event in detail["fulfilment_events"]))

	def test_gateway_dashboard_refund_uses_the_matching_mode_in_a_shared_reference(self):
		order = make_order_totalling(100)
		self.gateway_reference = frappe.generate_hash(length=12)
		invoice = create_sales_invoice(order, "Cash", 40, self.gateway_reference)
		gateway_receipt = create_payment_entry(invoice, GATEWAY, 60, self.gateway_reference)
		self.make_refund_request(order, refunded=60, amount=60)
		status = get_sales_order_refund_status(order.name)
		self.assertEqual((status["amount_refunded"], status["refundable_amount"]), (60, 40))
		self.assertEqual(get_order(order.name)["refunded_amount"], 60)
		self.assertEqual(get_customer_summary(order.customer)["spent"], 40)
		gateway_receipt.db_set("creation", frappe.utils.add_days(gateway_receipt.posting_date, -1))
		payout = create_refund_payment_entry(order.name)
		self.assertEqual(frappe.db.get_value("Payment Entry", payout, "mode_of_payment"), "Cash")

	def test_refund_retries_if_a_receipt_was_missing_from_gateway_discovery(self):
		order, sibling, receipt = self.make_shared_receipt()
		request = self.make_refund_request(sibling, refunded=0, amount=1000)
		frappe.get_doc(
			{
				"doctype": "Gateway Refund",
				"name": frappe.generate_hash(length=12),
				"payment_request": request.name,
				"status": "Pending",
				"amount": 975,
			}
		).db_insert()
		if frappe.db.db_type == "mariadb":
			setting = frappe.db.sql("SHOW SESSION VARIABLES LIKE 'innodb_snapshot_isolation'")
			if setting and setting[0][1] == "OFF":
				frappe.db.sql("SET SESSION innodb_snapshot_isolation = ON")
				self.addCleanup(frappe.db.sql, "SET SESSION innodb_snapshot_isolation = OFF")
		with (
			patch("commera.orders.refunds.get_order_payments", return_value=[]),
			self.assertRaisesRegex(frappe.ValidationError, "Payments changed"),
		):
			create_refund_payment_entry(order.name, 10)
		self.assertEqual(get_order_payments(order.name)[0].name, receipt.name)
		self.assertEqual(self.refunds_for(order), [])
		self.assertTrue(frappe.db.exists("Gateway Payment Request", request.name))

	def test_customer_figures_ignore_a_failed_gateway_payout(self):
		from commera.api.admin.analytics import get_refund_totals_by_order

		order = self.make_paid_order(make_order_totalling(100))
		request = self.make_refund_request(order, refunded=0)
		before = get_customer_summary(order.customer)
		refund = create_refund_payment_entry(order.name, 100)
		frappe.get_doc(
			{
				"doctype": "Gateway Refund",
				"name": frappe.generate_hash(length=12),
				"payment_request": request.name,
				"payment_entry": refund,
				"status": "Failed",
				"amount": 100,
			}
		).db_insert()

		self.assertEqual(get_customer_summary(order.customer), before)
		self.assertEqual(get_refund_totals_by_order([order.name]).get(order.name, 0), 0)
		self.assertEqual(read_paid_orders([order.name])[order.name].refunded, 0)

	def test_a_failed_payout_re_recorded_as_a_bank_transfer_counts_as_paid(self):
		order = self.make_paid_order(make_order_totalling(100))
		request = self.make_refund_request(order, refunded=0)
		failed = frappe.get_doc("Payment Entry", create_refund_payment_entry(order.name, 60))
		frappe.get_doc(
			{
				"doctype": "Gateway Refund",
				"name": frappe.generate_hash(length=12),
				"payment_request": request.name,
				"payment_entry": failed.name,
				"status": "Failed",
				"amount": 60,
			}
		).db_insert()
		failed.cancel()
		transfer = frappe.copy_doc(failed)
		transfer.update({"amended_from": failed.name, "docstatus": 0, "mode_of_payment": "Wire Transfer"})
		transfer.insert(ignore_permissions=True)
		transfer.submit()

		self.assertEqual(get_sales_order_refund_status(order.name)["refundable_amount"], 40)
		create_refund_payment_entry(order.name, 40)
		self.assertEqual(frappe.db.get_value("Payment Entry", transfer.name, "docstatus"), 1)

	def test_receipts_sharing_a_reference_refund_as_one_balance(self):
		order = make_order_totalling(100)
		reference = f"manual-{frappe.generate_hash(length=10)}"
		invoice = create_sales_invoice(order, "Cash", 60, reference)
		create_payment_entry(invoice, "Cash", 40, reference)
		refund = create_refund_payment_entry(order.name, 60)
		# A refund paid back by another mode still counts against the same receipts.
		frappe.db.set_value("Payment Entry", refund, "mode_of_payment", "Wire Transfer")

		self.assertEqual(get_sales_order_refund_status(order.name)["refundable_amount"], 40)
		cancel_shopper_order(order.name)
		self.assertEqual(order.reload().docstatus, 2)

	def test_cancellation_refuses_a_shared_invoice_before_touching_payments(self):
		order = self.make_paid_order()
		other_order = make_test_sales_order()
		row_name = frappe.db.get_value("Sales Invoice Item", {"sales_order": order.name}, "name")
		row = frappe.get_doc("Sales Invoice Item", row_name)
		other_row = frappe.copy_doc(row)
		other_row.sales_order = other_order.name
		other_row.so_detail = other_order.items[0].name
		other_row.docstatus = 1
		other_row.db_insert()

		# Only a prepaid order plans a refund, so a COD order would pass the assertion below for free.
		self.assertNotEqual(order.custom_ecommerce_payment_mode, "COD")
		with (
			patch("commera.orders.refunds.get_multi_tender_refund_plan") as plan,
			self.assertRaisesRegex(frappe.ValidationError, "shares an invoice"),
		):
			cancel_shopper_order(order.name)
		plan.assert_not_called()
		self.assertEqual(order.reload().docstatus, 1)
		self.assertEqual(frappe.db.get_value("Sales Invoice", row.parent, "docstatus"), 1)

	def test_a_refund_reports_it(self):
		sales_order = self.make_paid_order()
		with patch("commera.orders.refunds.telemetry.capture") as capture:
			create_refund_payment_entry(sales_order.name)

		capture.assert_called_once_with("refund_issued")

	def test_a_refused_refund_reports_nothing(self):
		sales_order = self.make_paid_order()
		with (
			patch("commera.orders.refunds.telemetry.capture") as capture,
			self.assertRaises(frappe.ValidationError),
		):
			create_refund_payment_entry(sales_order.name, amount=flt(sales_order.grand_total) + 0.01)

		capture.assert_not_called()

	def test_refunding_more_than_was_paid_is_refused(self):
		sales_order = self.make_paid_order()

		with self.assertRaises(frappe.ValidationError):
			create_refund_payment_entry(sales_order.name, amount=flt(sales_order.grand_total) + 0.01)

	def test_a_second_refund_after_a_full_refund_is_refused(self):
		sales_order = self.make_paid_order()
		create_refund_payment_entry(sales_order.name)

		status = get_sales_order_refund_status(sales_order.name)
		self.assertFalse(status["can_refund"])
		self.assertIn("already", status["reason"].lower())

		with self.assertRaises(frappe.ValidationError):
			create_refund_payment_entry(sales_order.name)

	def test_a_partial_refund_leaves_the_balance_refundable(self):
		sales_order = self.make_paid_order()
		grand_total = flt(sales_order.grand_total)
		create_refund_payment_entry(sales_order.name, amount=grand_total / 2)

		status = get_sales_order_refund_status(sales_order.name)

		self.assertTrue(status["can_refund"])
		self.assertAlmostEqual(status["refundable_amount"], grand_total / 2)
		self.assertAlmostEqual(status["amount_refunded"], grand_total / 2)

	def test_part_refunds_that_add_up_to_the_total_refund_the_order_in_full(self):
		sales_order = self.make_paid_order(make_order_totalling(31))
		for amount in SPLIT_OF_31:
			create_refund_payment_entry(sales_order.name, amount=amount)

		status = get_sales_order_refund_status(sales_order.name)
		self.assertFalse(status["can_refund"])
		self.assertEqual(get_order(sales_order.name)["payment_state"]["key"], "refunded")

	def test_a_refund_reads_earlier_refunds_as_committed_under_the_order_row_lock(self):
		"""A plain read keeps the snapshot from before the lock wait and misses a refund committed meanwhile."""
		sales_order = self.make_paid_order()
		self.make_refund_request(sales_order, refunded=0)

		queries = record_queries(lambda: create_refund_payment_entry(sales_order.name, amount=1))

		locks = locking_reads_before_insert(queries, "Payment Entry")
		# Gateway locks precede order locks, which in turn precede the accounting reads.
		gateway_lock = next(
			i for i, query in enumerate(locks) if 'from "tabgateway payment request"' in query
		)
		order_lock = next(
			i for i, query in enumerate(locks) if query.startswith('select "name" from "tabsales order"')
		)
		payment_lock = next(i for i, query in enumerate(locks) if 'from "tabpayment entry"' in query)
		self.assertLess(gateway_lock, order_lock)
		self.assertLess(order_lock, payment_lock)

	def test_staff_refunds_and_cancels_run_again_only_while_nothing_is_committed(self):
		def commit_then_fail(*args, **kwargs):
			frappe.db.after_commit.run()
			raise frappe.QueryDeadlockError

		deadlock, timeout = frappe.QueryDeadlockError, frappe.QueryTimeoutError
		for path, action in (
			("commera.api.admin.refunds.refund_order", create_order_refund),
			("commera.api.admin.orders.cancel_order_and_refund", cancel_order),
		):
			order = self.make_paid_order()
			for side_effect, error, calls in (
				([deadlock, {}], None, 2),
				([deadlock] * 3, "still being saved", 3),
				([timeout], "still being saved", 1),
				(commit_then_fail, deadlock, 1),
			):
				with (
					self.subTest(action=action.__name__, error=error, calls=calls),
					patch(path, side_effect=side_effect) as run,
					patch("commera.platform.db.time.sleep"),
					patch.object(frappe.db, "rollback", side_effect=frappe.db.after_commit.reset),
				):
					if error is None:
						action(order.name)
					elif isinstance(error, str):
						self.assertRaisesRegex(frappe.ValidationError, error, action, order.name)
					else:
						self.assertRaises(error, action, order.name)
					self.assertEqual(run.call_count, calls)

	def make_paid_order_with_charges(self):
		return self.make_paid_order(make_order(shipping_and_cod=True, tax=True, discount=20))

	def test_a_returned_item_sets_the_suggested_refund_from_its_credit_note(self):
		order = self.make_paid_order_with_charges()
		order_total = get_rounded_or_grand_total(order)
		self.assertEqual(get_sales_order_refund_status(order.name)["returned_refundable"], 0)

		delivery_note = ship(order)
		return_items(delivery_note, 1)

		invoice_name = read_order_invoices(order.name)[0]
		[credit_note] = get_credit_notes(frappe._dict(name=invoice_name))
		credited = abs(get_rounded_or_grand_total(credit_note))
		status = get_sales_order_refund_status(order.name)
		self.assertEqual(credited, (ITEM_RATE - 10) * (1 + TAX_RATE / 100))
		self.assertEqual(status["returned_refundable"], credited)
		self.assertEqual(status["refundable_amount"], order_total)

		create_refund_payment_entry(order.name, credited)
		status = get_sales_order_refund_status(order.name)
		self.assertEqual(status["returned_refundable"], 0)
		self.assertEqual(status["refundable_amount"], flt(order_total - credited, 2))

		return_items(delivery_note, 1)
		status = get_sales_order_refund_status(order.name)
		self.assertEqual(status["returned_refundable"], credited)
		self.assertEqual(
			flt(status["refundable_amount"] - status["returned_refundable"], 2), SHIPPING + COD_CHARGE
		)

	def test_an_earlier_or_pending_refund_lowers_the_suggested_refund(self):
		order = self.make_paid_order(make_order())
		return_items(ship(order), 1)
		create_refund_payment_entry(order.name, 30)
		self.assertEqual(get_sales_order_refund_status(order.name)["returned_refundable"], ITEM_RATE - 30)

		request = self.make_refund_request(order, refunded=0)
		frappe.get_doc(
			{
				"doctype": "Gateway Refund",
				"name": frappe.generate_hash(length=12),
				"payment_request": request.name,
				"status": "Pending",
				"amount": 10,
			}
		).db_insert()
		self.assertEqual(get_sales_order_refund_status(order.name)["returned_refundable"], ITEM_RATE - 40)

	def test_a_draft_return_does_not_change_the_suggested_refund(self):
		order = self.make_paid_order(make_order())
		make_delivery_return(ship(order).name).insert()
		self.assertEqual(get_sales_order_refund_status(order.name)["returned_refundable"], 0)

	def test_partial_refunds_in_a_row_never_pass_what_was_paid(self):
		order = self.make_paid_order(make_order_totalling(100))
		for amount in (40, 35):
			create_refund_payment_entry(order.name, amount)
		for amount in (25.01, 0, -5, 0.001):
			with self.subTest(amount=amount), self.assertRaises(frappe.ValidationError):
				create_refund_payment_entry(order.name, amount)
		create_refund_payment_entry(order.name, 25)
		with self.assertRaises(frappe.ValidationError):
			create_refund_payment_entry(order.name, 1)
		self.assertEqual(sum(flt(refund.paid_amount) for refund in self.refunds_for(order)), 100)

	def test_a_refund_on_another_order_is_not_counted(self):
		"""Two orders paid through the same gateway carry different sessions; matching on the mode of
		payment alone would let one order's payout make another look refunded."""
		refunded_order = self.make_paid_order()
		create_refund_payment_entry(refunded_order.name)
		other_order = self.make_paid_order()

		status = get_sales_order_refund_status(other_order.name)

		self.assertTrue(status["can_refund"])
		self.assertEqual(status["amount_refunded"], 0.0)

	def make_shared_receipt(self):
		customer, item_code = make_customer(), make_item()
		order = make_webshop_order(customer, item_code, rate=100, submit=True, payment_mode=GATEWAY)
		other_order = make_webshop_order(customer, item_code, rate=960, submit=True)
		invoices = [create_sales_invoice(row, GATEWAY, 0, None) for row in (order, other_order)]
		receipt = get_payment_entry("Sales Invoice", invoices[0].name, bank_account=CASH_ACCOUNT)
		receipt.references[0].allocated_amount = 40
		receipt.append(
			"references",
			{
				"reference_doctype": "Sales Invoice",
				"reference_name": invoices[1].name,
				"allocated_amount": 960,
			},
		)
		receipt.paid_amount = receipt.received_amount = 1000
		self.gateway_reference = f"zz_shared_{frappe.generate_hash(length=10)}"
		receipt.update(
			{
				"reference_no": self.gateway_reference,
				"mode_of_payment": GATEWAY,
				"reference_date": frappe.utils.getdate(),
			}
		)
		receipt.insert().submit()
		return order, other_order, receipt

	def test_a_refund_on_an_order_sharing_the_receipt_is_not_counted(self):
		order, other_order, _receipt = self.make_shared_receipt()
		create_refund_payment_entry(other_order.name, 100)

		status = get_sales_order_refund_status(order.name)
		self.assertEqual((status["amount_refunded"], status["refundable_amount"]), (0, 40))
		with self.assertRaises(frappe.ValidationError):
			create_refund_payment_entry(order.name, 100)

		cancel_shopper_order(order.name)
		self.assertEqual(order.reload().docstatus, 2)
		self.assertCountEqual([flt(row.paid_amount) for row in self.refunds_for(order)], [100, 40])

	def test_sibling_gateway_payout_status_caps_the_shared_receipt(self):
		order, sibling, _receipt = self.make_shared_receipt()
		payout = create_refund_payment_entry(sibling.name, 100)
		frappe.db.set_value("Payment Entry", payout, {"paid_amount": 975, "base_paid_amount": 975})
		request = self.make_refund_request(sibling, refunded=0, amount=1000)
		row = frappe.get_doc(
			{
				"doctype": "Gateway Refund",
				"name": frappe.generate_hash(length=12),
				"payment_request": request.name,
				"payment_entry": payout,
				"status": "Pending",
				"amount": 975,
			}
		)
		row.db_insert()

		for state, amount in (("Pending", 25), ("Failed", 40), ("Processed", 20)):
			with self.subTest(state=state):
				row.db_set("status", state)
				if state == "Processed":
					frappe.db.set_value("Payment Entry", payout, "docstatus", 2)
					row.db_set({"payment_entry": None, "amount": 980})
					request.db_set("refund_amount", 980)
				status = get_sales_order_refund_status(order.name)
				self.assertEqual((status["amount_refunded"], status["refundable_amount"]), (0, amount))

	def test_desk_hides_unreadable_payouts_but_uses_them_for_the_refund_limit(self):
		order, _sibling, receipt = self.make_shared_receipt()
		payout = create_refund_payment_entry(order.name, 20)
		foreign_order = make_webshop_order(make_customer(), make_item())
		user = make_staff_user(COMMERA_ADMIN)
		frappe.get_doc(
			{"doctype": "User Permission", "user": user, "allow": "Payment Entry", "for_value": receipt.name}
		).insert(ignore_permissions=True)
		self.addCleanup(frappe.set_user, "Administrator")
		for remarks in ("Legacy refund", f"Refund for Sales Order {foreign_order.name}"):
			with self.subTest(remarks=remarks):
				frappe.set_user("Administrator")
				frappe.db.set_value("Payment Entry", payout, "remarks", remarks)
				frappe.set_user(user)
				status = get_sales_order_refund_status(order.name)
				self.assertEqual(status["amount_refunded"], 0)
				self.assertEqual(status["refundable_amount"], 39.2)

	def refunds_for(self, sales_order):
		return frappe.get_all(
			"Payment Entry",
			filters={"payment_type": "Pay", "party": sales_order.customer, "docstatus": 1},
			fields=["name", "paid_amount", "reference_no"],
		)

	def test_a_paid_order_can_be_cancelled_and_is_refunded(self):
		sales_order = self.make_paid_order()
		invoice_name = frappe.get_all(
			"Sales Invoice Item", filters={"sales_order": sales_order.name}, pluck="parent", limit=1
		)[0]
		capture_name = get_order_payments(sales_order.name)[0].name

		failed_entry = create_refund_payment_entry(sales_order.name)
		request = self.make_refund_request(sales_order, refunded=0)
		frappe.get_doc(
			{
				"doctype": "Gateway Refund",
				"name": frappe.generate_hash(length=12),
				"payment_request": request.name,
				"payment_entry": failed_entry,
				"status": "Failed",
				"amount": sales_order.grand_total,
			}
		).db_insert()
		self.assertEqual(
			get_sales_order_refund_status(sales_order.name)["refundable_amount"], flt(sales_order.grand_total)
		)

		cancel_shopper_order(sales_order.name)

		self.assertEqual(frappe.db.get_value("Sales Order", sales_order.name, "docstatus"), 2)
		self.assertEqual(frappe.db.get_value("Sales Invoice", invoice_name, "docstatus"), 2)
		self.assertEqual(frappe.db.get_value("Payment Entry", capture_name, "docstatus"), 1)
		self.assertEqual(frappe.db.get_value("Payment Entry", failed_entry, "docstatus"), 2)
		refunds = self.refunds_for(sales_order)
		self.assertEqual(len(refunds), 1)
		self.assertAlmostEqual(flt(refunds[0].paid_amount), flt(sales_order.grand_total))
		self.assertEqual(refunds[0].reference_no, self.gateway_reference)

	def test_booked_capture_is_recovered_by_name_even_with_a_duplicate_reference(self):
		order = make_order_totalling(100)
		self.gateway_reference = f"zz_session_{frappe.generate_hash(length=10)}"
		request = self.make_refund_request(order, refunded=0)
		invoice = create_sales_invoice(order, GATEWAY, 100, self.gateway_reference, gateway_request=request)
		capture = get_order_payments(order.name)[0].name
		self.assertEqual(request.reload().capture_payment_entry, capture)

		unlink_ref_doc_from_payment_entries(invoice)
		duplicate = frappe.copy_doc(frappe.get_doc("Payment Entry", capture))
		duplicate.update({"name": frappe.generate_hash(length=12), "docstatus": 1})
		duplicate.db_insert()
		self.assertEqual([entry.name for entry in get_order_payments(order.name)], [capture])

	def test_legacy_recovery_refuses_a_receipt_allocated_to_another_order(self):
		order = make_order_totalling(100)
		other_order = make_order_totalling(100)
		other_order.db_set("customer", order.customer)
		self.gateway_reference = f"zz_session_{frappe.generate_hash(length=10)}"
		self.make_refund_request(order, refunded=0)
		create_sales_invoice(other_order, GATEWAY, 100, self.gateway_reference)
		order.cancel()

		status = get_sales_order_refund_status(order.name)
		self.assertFalse(status["can_refund"])
		self.assertIn("gateway receipt", status["reason"])

	def test_legacy_recovery_refuses_ambiguous_unallocated_receipts(self):
		order = self.make_paid_order(make_order_totalling(100))
		capture = frappe.get_doc("Payment Entry", get_order_payments(order.name)[0].name)
		cancel_shopper_order(order.name)
		request = self.make_refund_request(order, refunded=0)
		self.record_failed_payout(request, self.refunds_for(order)[0].name)

		duplicate = frappe.copy_doc(capture)
		duplicate.update(
			{"name": frappe.generate_hash(length=12), "docstatus": 1, "creation": capture.creation}
		)
		duplicate.db_insert()
		self.assertEqual(get_order_payments(order.name), [])
		with self.assertRaisesRegex(frappe.ValidationError, "gateway receipt"):
			create_refund_payment_entry(order.name)

	def test_legacy_recovery_refuses_a_replacement_with_the_same_reference(self):
		order = self.make_paid_order(make_order_totalling(100))
		capture = frappe.get_doc("Payment Entry", get_order_payments(order.name)[0].name)
		cancel_shopper_order(order.name)
		request = self.make_refund_request(order, refunded=0)
		self.record_failed_payout(request, self.refunds_for(order)[0].name)
		capture.reload().cancel()

		unrelated = frappe.copy_doc(capture)
		unrelated.update(
			{"name": frappe.generate_hash(length=12), "docstatus": 1, "creation": capture.creation}
		)
		unrelated.db_insert()

		with self.assertRaisesRegex(frappe.ValidationError, "gateway receipt"):
			create_refund_payment_entry(order.name)

	def test_a_cancelled_recorded_capture_can_be_retried_through_its_amendment(self):
		order = self.make_paid_order(make_order_totalling(100))
		capture = frappe.get_doc("Payment Entry", get_order_payments(order.name)[0].name)
		cancel_shopper_order(order.name)
		request = self.make_refund_request(order, refunded=0)
		request.db_set("capture_payment_entry", capture.name)
		self.record_failed_payout(request, self.refunds_for(order)[0].name)
		capture.reload().cancel()

		with self.assertRaisesRegex(frappe.ValidationError, "no verified submitted replacement"):
			create_refund_payment_entry(order.name)

		amendment = frappe.copy_doc(capture)
		amendment.docstatus = 0
		amendment.amended_from = capture.name
		amendment.insert()
		amendment.submit()

		self.assertEqual(
			[row.name for row in get_order_payments(order.name, for_update=True)], [amendment.name]
		)
		self.assertTrue(get_sales_order_refund_status(order.name)["can_refund"])
		self.assertTrue(create_refund_payment_entry(order.name))

	def test_a_recorded_capture_does_not_hide_a_second_legacy_capture(self):
		order = self.make_paid_order(make_order_totalling(100))
		capture = frappe.get_doc("Payment Entry", get_order_payments(order.name)[0].name)
		cancel_shopper_order(order.name)
		legacy_request = self.make_refund_request(order, refunded=0)
		self.record_failed_payout(legacy_request, self.refunds_for(order)[0].name)

		recorded_capture = frappe.copy_doc(capture.reload())
		self.gateway_reference = f"zz_session_{frappe.generate_hash(length=10)}"
		recorded_capture.update(
			{"name": frappe.generate_hash(length=12), "docstatus": 1, "reference_no": self.gateway_reference}
		)
		recorded_capture.db_insert()
		request = self.make_refund_request(order, refunded=0)
		request.db_set("capture_payment_entry", recorded_capture.name)

		self.assertCountEqual(
			[row.name for row in get_order_payments(order.name, for_update=True)],
			[capture.name, recorded_capture.name],
		)

	def record_failed_payout(self, request, payment_entry):
		frappe.get_doc(
			{
				"doctype": "Gateway Refund",
				"name": frappe.generate_hash(length=12),
				"payment_request": request.name,
				"payment_entry": payment_entry,
				"status": "Failed",
				"amount": request.amount,
			}
		).db_insert()

	def test_retry_cleanup_sees_a_failed_payout_committed_after_its_snapshot(self):
		frappe.db.rollback()
		if frappe.db.db_type != "mariadb" or not frappe.db.sql(
			"SHOW SESSION VARIABLES LIKE 'innodb_snapshot_isolation'"
		):
			self.skipTest("MariaDB snapshot isolation is unavailable")
		frappe.db.sql("SET SESSION innodb_snapshot_isolation = ON")
		self.addCleanup(frappe.db.sql, "SET SESSION innodb_snapshot_isolation = DEFAULT")
		entry_name, refund_name = (frappe.generate_hash(length=12) for _ in range(2))
		capture = frappe._dict(
			reference_no=entry_name,
			mode_of_payment=GATEWAY,
			party_type="Customer",
			party=entry_name,
			company=COMPANY,
		)
		request = frappe._dict(name=refund_name, order_ref=entry_name, gateway=GATEWAY)
		frappe.db.get_value("Payment Entry", entry_name)
		try:
			commit_on_other_connection(
				"""insert into `tabPayment Entry`
				(name, docstatus, payment_type, reference_no, mode_of_payment, party_type, party, company)
				values (%s, 1, 'Pay', %s, %s, 'Customer', %s, %s)""",
				entry_name,
				capture.reference_no,
				capture.mode_of_payment,
				capture.party,
				capture.company,
			)
			commit_on_other_connection(
				"""insert into `tabGateway Refund` (name, status, payment_entry, payment_request)
				values (%s, 'Failed', %s, %s)""",
				refund_name,
				entry_name,
				request.name,
			)
			payout = Mock()
			with patch.object(frappe, "get_doc", return_value=payout) as get_doc:
				cancel_failed_refund_entries(capture, [request])
			get_doc.assert_called_once_with("Payment Entry", entry_name, for_update=True)
			payout.cancel.assert_called_once_with()
		finally:
			frappe.db.rollback()
			commit_on_other_connection("delete from `tabGateway Refund` where name = %s", refund_name)
			commit_on_other_connection("delete from `tabPayment Entry` where name = %s", entry_name)

	def test_a_payout_that_fails_during_cancellation_can_be_retried_once(self):
		order = self.make_paid_order(make_order_totalling(100))
		request = self.make_refund_request(order, refunded=0)
		request.db_set({"status": "Paid", "currency_code": order.currency})
		gateway = Mock()
		gateway.refund_payment.side_effect = RuntimeError("gateway down")
		with (
			patch.object(GatewayPaymentRequest, "get_gateway_settings", return_value=gateway),
			# The gateway engine commits around the payout; the test transaction stands in for that.
			patch.object(frappe.db, "commit"),
		):
			with self.assertRaisesRegex(RuntimeError, "gateway down"):
				cancel_shopper_order(order.name)
			self.assertEqual(order.reload().docstatus, 2)
			self.assertEqual(self.gateway_refund_statuses(request), ["Failed"])

			status = get_sales_order_refund_status(order.name)
			self.assertTrue(status["can_refund"])
			self.assertEqual(status["refundable_amount"], 100)

			gateway.refund_payment.side_effect = None
			gateway.refund_payment.return_value = {"refund_id": "re_zz_retry", "status": "pending"}
			create_refund_payment_entry(order.name)
			with self.assertRaisesRegex(frappe.ValidationError, "cannot be refunded"):
				create_refund_payment_entry(order.name)

			self.assertTrue(get_sales_order_refund_status(order.name)["pending"])
			self.assertFalse(
				frappe.db.exists("Commera Event", {"reference_name": order.name, "event": "order_refunded"})
			)
			refund = frappe.get_last_doc("Gateway Refund", filters={"payment_request": request.name})
			refund.db_set("status", "Processed")
			for _ in range(2):
				order.run_method("on_refund_update", refund)
			self.assertEqual(
				frappe.db.count("Commera Event", {"reference_name": order.name, "event": "order_refunded"}), 1
			)
			request.db_set({"refund_amount": 100, "status": "Refunded"})
			with self.assertRaisesRegex(frappe.ValidationError, "cannot be refunded"):
				create_refund_payment_entry(order.name)

		self.assertEqual(gateway.refund_payment.call_count, 2)
		self.assertEqual(sorted(self.gateway_refund_statuses(request)), ["Failed", "Processed"])
		self.assertEqual([flt(refund.paid_amount) for refund in self.refunds_for(order)], [100])

	def gateway_refund_statuses(self, request):
		return frappe.get_all("Gateway Refund", filters={"payment_request": request.name}, pluck="status")

	def test_the_customer_owes_nothing_after_a_cancelled_paid_order(self):
		sales_order = self.make_paid_order()

		cancel_shopper_order(sales_order.name)

		ledger = frappe.get_all(
			"GL Entry",
			filters={"party_type": "Customer", "party": sales_order.customer, "is_cancelled": 0},
			fields=["debit", "credit"],
		)
		self.assertTrue(ledger)
		self.assertAlmostEqual(sum(flt(row.debit) - flt(row.credit) for row in ledger), 0)

	def test_an_order_being_packed_is_refused_before_any_refund(self):
		sales_order = self.make_paid_order()
		delivery_note = make_delivery_note(sales_order.name)
		delivery_note.flags.ignore_permissions = True
		delivery_note.insert()

		with self.assertRaises(frappe.ValidationError):
			cancel_shopper_order(sales_order.name)
		self.assertEqual(self.refunds_for(sales_order), [])
		self.assertEqual(frappe.db.get_value("Sales Order", sales_order.name, "docstatus"), 1)

	def test_a_cod_order_is_cancelled_without_a_refund(self):
		sales_order = self.make_cod_order()

		cancel_shopper_order(sales_order.name)

		self.assertEqual(frappe.db.get_value("Sales Order", sales_order.name, "docstatus"), 2)
		self.assertEqual(self.refunds_for(sales_order), [])

	def test_a_cancelled_order_reads_cancelled_straight_away(self):
		sales_order = self.make_cod_order()

		cancel_shopper_order(sales_order.name)

		self.assertEqual(
			frappe.db.get_value("Sales Order", sales_order.name, "custom_ecommerce_status"), "Cancelled"
		)
