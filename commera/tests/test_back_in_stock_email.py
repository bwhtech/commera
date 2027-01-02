# Copyright (c) 2026, hussain@buildwithhussain.com and Contributors
# See license.txt

from unittest.mock import MagicMock, patch

import frappe
from frappe.tests import IntegrationTestCase

from commera.emails import back_in_stock
from commera.tests import test_payment_hooks as payment_hooks

STORE_WAREHOUSE = "Stores - LSD"


def enqueue_inline(method, enqueue_after_commit=False, **kwargs):
	"""Run the job in this process, and hold it for the commit when the caller asks for that."""
	if enqueue_after_commit:
		frappe.db.after_commit.add(lambda: method(**kwargs))
	else:
		method(**kwargs)


class TestBackInStockEmail(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		payment_hooks.TestPaymentHookIdempotency.ensure_fiscal_year()

	def setUp(self):
		frappe.db.set_single_value("Commera Settings", "ecommerce_warehouse", STORE_WAREHOUSE)
		frappe.clear_document_cache("Commera Settings", "Commera Settings")
		self.addCleanup(frappe.clear_document_cache, "Commera Settings", "Commera Settings")

		self.addCleanup(frappe.db.rollback)
		self.reset_after_commit()
		self.notified_items = []
		for job_patch in (
			patch("commera.emails.back_in_stock.frappe.enqueue", side_effect=enqueue_inline),
			patch(
				"commera.emails.back_in_stock.notify_users_if_item_in_stock",
				side_effect=self.notified_items.append,
			),
		):
			job_patch.start()
			self.addCleanup(job_patch.stop)

	def reset_after_commit(self):
		# Nothing commits inside a test, so earlier tests' after-commit callbacks are still queued.
		frappe.db.after_commit.reset()
		frappe.local.flags.pop(back_in_stock.RESTOCKED_ITEMS_FLAG, None)

	def commit_and_get_notified(self) -> list[str]:
		frappe.db.after_commit.run()
		frappe.db.after_commit.reset()
		notified, self.notified_items[:] = list(self.notified_items), []
		return notified

	def make_stock_entry(self, item_code, purpose, rows):
		warehouse_field = "s_warehouse" if purpose == "Material Issue" else "t_warehouse"
		stock_entry = frappe.new_doc("Stock Entry")
		stock_entry.update(
			{
				"stock_entry_type": purpose,
				"company": payment_hooks.COMPANY,
				"items": [
					{"item_code": item_code, "qty": qty, warehouse_field: STORE_WAREHOUSE, "basic_rate": 10}
					for qty in rows
				],
			}
		)
		stock_entry.flags.ignore_permissions = True
		stock_entry.insert()
		stock_entry.submit()

	def reconcile(self, item_code, qty):
		reconciliation = frappe.new_doc("Stock Reconciliation")
		reconciliation.update(
			{
				"company": payment_hooks.COMPANY,
				"purpose": "Stock Reconciliation",
				"items": [
					{"item_code": item_code, "warehouse": STORE_WAREHOUSE, "qty": qty, "valuation_rate": 10}
				],
			}
		)
		reconciliation.flags.ignore_permissions = True
		reconciliation.insert()
		reconciliation.submit()

	def create_stock_item(self):
		item_code = f"ZZ-RESTOCK-{frappe.generate_hash(length=8)}"
		frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": item_code,
				"item_name": "ZZ Restock Item",
				"item_group": payment_hooks.ITEM_GROUP,
				"stock_uom": "Nos",
				"is_stock_item": 1,
			}
		).insert(ignore_permissions=True)
		return item_code

	def test_stock_entry_job_runs_after_the_stock_entry_commits(self):
		item_code = self.create_stock_item()

		stock_entry = frappe.new_doc("Stock Entry")
		stock_entry.update(
			{
				"stock_entry_type": "Material Receipt",
				"company": payment_hooks.COMPANY,
				"items": [
					{"item_code": item_code, "qty": 2, "t_warehouse": STORE_WAREHOUSE, "basic_rate": 10}
				],
			}
		)
		stock_entry.flags.ignore_permissions = True
		stock_entry.insert()
		stock_entry.submit()

		self.assertEqual(self.notified_items, [], "a worker cannot read the stock entry before commit")
		frappe.db.after_commit.run()
		self.assertEqual(self.notified_items, [item_code])

	def test_a_voucher_queues_one_check_for_each_restocked_item(self):
		item_code = self.create_stock_item()

		with patch("commera.emails.back_in_stock.frappe.enqueue", side_effect=enqueue_inline) as enqueue:
			self.make_stock_entry(item_code, "Material Receipt", (1, 2, 3))
			self.commit_and_get_notified()

		enqueue.assert_called_once_with(back_in_stock.notify_restocked_items, item_codes=[item_code])

	def test_only_entries_that_add_stock_to_the_store_queue_a_check(self):
		item_code = self.create_stock_item()
		self.make_stock_entry(item_code, "Material Receipt", (5,))
		self.assertEqual(self.commit_and_get_notified(), [item_code])

		self.make_stock_entry(item_code, "Material Issue", (1,))
		self.assertEqual(self.commit_and_get_notified(), [], "an issue takes stock out")

		self.reconcile(item_code, 0)
		self.assertEqual(self.commit_and_get_notified(), [], "a count of zero is not a restock")

		self.reconcile(item_code, 3)
		self.assertEqual(self.commit_and_get_notified(), [item_code])

	def test_a_ledger_entry_with_no_added_stock_queues_nothing(self):
		for actual_qty in (0, -2):
			with self.subTest(actual_qty=actual_qty):
				entry = frappe._dict(
					voucher_type="Stock Entry",
					warehouse=STORE_WAREHOUSE,
					item_code="ZZ-ANY",
					actual_qty=actual_qty,
					is_cancelled=0,
				)
				back_in_stock.send_product_back_in_stock_email(entry, "after_insert")
				self.assertIsNone(frappe.local.flags.get(back_in_stock.RESTOCKED_ITEMS_FLAG))


class TestBackInStockStockCheck(IntegrationTestCase):
	def test_subscribers_are_not_emailed_while_the_item_is_still_out_of_stock(self):
		variant = frappe._dict(is_published=1, route="zz", display_name="Zz")
		with (
			patch("commera.emails.back_in_stock.is_customer_email_enabled", return_value=True),
			patch("commera.emails.back_in_stock.frappe.get_all", return_value=["ZZ-VARIANT"]) as get_all,
			patch("commera.emails.back_in_stock.frappe.get_cached_doc", return_value=variant),
			patch(
				"commera.emails.back_in_stock.get_available_stocks", return_value={"ZZ-ITEM": {"in_stock": 0}}
			),
			patch("commera.emails.back_in_stock.claim_oos_subscription", MagicMock()) as claim,
		):
			back_in_stock.notify_users_if_item_in_stock("ZZ-ITEM")

		get_all.assert_called_once()
		claim.assert_not_called()


class TestBackInStockClaim(IntegrationTestCase):
	def test_only_one_job_claims_a_subscription_and_a_failed_send_releases_it(self):
		item_code = f"ZZ-CLAIM-{frappe.generate_hash(length=8)}"
		user = "Administrator"
		frappe.get_doc(
			{
				"doctype": "OOS Notify Subscription",
				"name": frappe.generate_hash(length=10),
				"item": item_code,
				"user": user,
				"notified": 0,
			}
		).db_insert()

		self.assertTrue(back_in_stock.claim_oos_subscription(item_code, user))
		self.assertFalse(
			back_in_stock.claim_oos_subscription(item_code, user), "the second job must not send again"
		)
		self.assertTrue(back_in_stock.set_oos_notified(item_code, user, notified=False))
		self.assertTrue(back_in_stock.claim_oos_subscription(item_code, user))
