# Copyright (c) 2026, company@bwhstudios.com and Contributors
# Real-DB integration tests for gift card bulk issuance, CSV migration import, and breakage recognition.

from __future__ import annotations

import csv
import io
import json
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils.data import add_days, flt, getdate, today

from commera.gift_cards.accounting import (
	ensure_gift_card_accounting,
	get_gift_card_liability_gl_balance,
)
from commera.gift_cards.codes import get_gift_card_secret_code, normalize_gift_card_code
from commera.platform.roles import COMMERA_ADMIN
from commera.platform.store_config import get_store_company, get_store_currency
from commera.tests.test_admin_orders import ensure_fiscal_year
from commera.tests.test_order_access import make_staff_user


class GiftCardBulkBreakageBase(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		ensure_fiscal_year()
		cls.company = get_store_company()
		cls.currency = get_store_currency(cls.company)

	def setUp(self):
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(
			frappe.clear_document_cache, "Commera Gift Card Settings", "Commera Gift Card Settings"
		)
		frappe.set_user("Administrator")
		self.accounts = self.enable_gift_cards()
		self.admin_user = make_staff_user(COMMERA_ADMIN)

	def enable_gift_cards(self, **overrides) -> dict:
		accounts = ensure_gift_card_accounting(self.company)
		settings = frappe.get_doc("Commera Gift Card Settings")
		settings.enabled = 1
		settings.liability_account = accounts["liability_account"]
		settings.promotional_expense_account = accounts["promotional_expense_account"]
		settings.breakage_income_account = accounts["breakage_income_account"]
		settings.tax_exempt_item_tax_template = accounts["tax_exempt_item_tax_template"]
		settings.default_expiry_policy = "Never"
		settings.max_issue_amount = 0
		settings.post_gl_on_manual_issue = 1
		for field, value in overrides.items():
			settings.set(field, value)
		settings.save(ignore_permissions=True)
		frappe.clear_document_cache("Commera Gift Card Settings", "Commera Gift Card Settings")
		return accounts


class TestBulkGiftCardGeneration(GiftCardBulkBreakageBase):
	def test_bulk_generate_posts_single_gl_entry_and_serves_csv_until_confirmed(self):
		from commera.api.admin.gift_cards import (
			bulk_issue_gift_cards,
			confirm_bulk_gift_card_csv_download,
			download_bulk_gift_card_csv,
			get_bulk_gift_card_job,
			get_gift_card,
			get_gift_cards,
		)

		baseline_gl = get_gift_card_liability_gl_balance(self.company, self.accounts["liability_account"])
		baseline_files = frappe.db.count("File")
		expiry = str(add_days(getdate(today()), 180))

		with self.set_user(self.admin_user):
			result = bulk_issue_gift_cards(
				mode="generate",
				count=5,
				initial_value=200.0,
				currency=self.currency,
				code_prefix="CORP-",
				expires_on=expiry,
				note="Q4 corporate rewards",
				post_gl=1,
			)

			self.assertEqual(result["status"], "completed")
			self.assertEqual(result["mode"], "generate")
			self.assertEqual(result["created_count"], 5)
			self.assertEqual(flt(result["total_amount"], 2), 1000.0)
			self.assertEqual(result["currency"], self.currency)
			self.assertTrue(result["journal_entry"])
			self.assertTrue(result["job_token"])
			self.assertTrue(result["download_token"])
			self.assertEqual(len(result["gift_cards"]), 5)

			# Job status endpoint never leaks plaintext codes.
			job_state = get_bulk_gift_card_job(result["job_token"])
			self.assertEqual(job_state["status"], "completed")
			self.assertEqual(job_state["created_count"], 5)
			self.assertNotIn("csv", job_state)

			# The download contains all 5 unique generated plaintext codes.
			download = download_bulk_gift_card_csv(result["download_token"])
			self.assertTrue(download["filename"].endswith(".csv"))
			parsed_rows = list(csv.DictReader(io.StringIO(download["csv"])))
			self.assertEqual(len(parsed_rows), 5)

			# A download that never reached the merchant can be repeated.
			self.assertEqual(download_bulk_gift_card_csv(result["download_token"]), download)

		# Another admin can neither read nor clear the codes.
		with self.set_user(make_staff_user(COMMERA_ADMIN)):
			for call in (download_bulk_gift_card_csv, confirm_bulk_gift_card_csv_download):
				with self.assertRaises(frappe.PermissionError):
					call(result["download_token"])

		with self.set_user(self.admin_user):
			self.assertEqual(download_bulk_gift_card_csv(result["download_token"]), download)
			for _attempt in range(2):
				self.assertEqual(
					confirm_bulk_gift_card_csv_download(result["download_token"]), {"cleared": True}
				)
			with self.assertRaisesRegex(frappe.ValidationError, "already cleared"):
				download_bulk_gift_card_csv(result["download_token"])

			# Verify every generated card, prefix, masking, GL link, and zero secret leaks in reads.
			seen_codes = set()
			listing = get_gift_cards(page_length=20)
			listed_by_name = {row["name"]: row for row in listing["gift_cards"]}

			for csv_row in parsed_rows:
				card_name = csv_row["card_id"]
				plaintext_code = csv_row["code"]
				normalized = normalize_gift_card_code(plaintext_code)
				self.assertTrue(normalized.startswith("CORP"))
				self.assertEqual(len(normalized), 16)
				seen_codes.add(normalized)
				self.assertEqual(get_gift_card_secret_code(card_name), plaintext_code)

				detail = get_gift_card(card_name)
				self.assertEqual(detail["balance"], 200.0)
				self.assertEqual(detail["initial_value"], 200.0)
				self.assertEqual(str(detail["expires_on"]), expiry)
				self.assertEqual(detail["issue_journal_entry"], result["journal_entry"])
				self.assertEqual(detail["transactions"][0]["journal_entry"], result["journal_entry"])
				self.assertEqual(detail["note"], "Q4 corporate rewards")

				for secret_key in ("code", "code_secret", "code_hash", "public_token"):
					self.assertNotIn(secret_key, detail)
					self.assertNotIn(secret_key, listed_by_name[card_name])
				self.assertNotIn(plaintext_code, str(detail))
				self.assertNotIn(plaintext_code, str(listed_by_name[card_name]))

			self.assertEqual(len(seen_codes), 5)

		# Plaintext CSV must never persist as a File record.
		self.assertEqual(frappe.db.count("File"), baseline_files)

		# Exactly one batched Journal Entry reconciles Gift Card Liability to +1000.00.
		gl_delta = flt(
			get_gift_card_liability_gl_balance(self.company, self.accounts["liability_account"])
			- baseline_gl,
			2,
		)
		self.assertEqual(gl_delta, 1000.0)
		journal_entry = frappe.get_doc("Journal Entry", result["journal_entry"])
		self.assertEqual(journal_entry.docstatus, 1)
		self.assertEqual(flt(journal_entry.total_debit, 2), 1000.0)
		self.assertEqual(flt(journal_entry.total_credit, 2), 1000.0)

	def test_a_repeated_request_key_returns_the_first_batch(self):
		from commera.api.admin.gift_cards import bulk_issue_gift_cards

		def count_records() -> tuple[int, int]:
			return frappe.db.count("Commera Gift Card"), frappe.db.count("Journal Entry")

		csv_content = f"code,balance\r\nREPLAY-{frappe.generate_hash(length=8).upper()},25.00\r\n"
		batches = (
			{"mode": "generate", "count": 3, "initial_value": 40.0, "post_gl": 1},
			{"mode": "import", "csv_content": csv_content, "post_gl": 1},
		)
		changes = ({"count": 4}, {"csv_content": csv_content.replace("25.00", "26.00")})
		for batch, change in zip(batches, changes, strict=True):
			with self.subTest(mode=batch["mode"]), self.set_user(self.admin_user):
				key = frappe.generate_hash(length=20)
				first = bulk_issue_gift_cards(**batch, request_key=key)
				self.assertGreater(first["created_count"], 0)
				records = count_records()

				self.assertEqual(bulk_issue_gift_cards(**batch, request_key=key), first)
				with self.assertRaisesRegex(frappe.ValidationError, "request key was already used"):
					bulk_issue_gift_cards(**{**batch, **change}, request_key=key)
				self.assertEqual(count_records(), records)

		with self.set_user(self.admin_user):
			fresh = bulk_issue_gift_cards(**batches[0], request_key=frappe.generate_hash(length=20))
		self.assertEqual(fresh["created_count"], 3)
		self.assertGreater(count_records()[0], records[0])

	def test_a_failed_batch_can_be_retried_with_the_same_request_key(self):
		from commera.api.admin.gift_cards import bulk_issue_gift_cards

		batch = {"mode": "generate", "count": 3, "initial_value": 40.0, "post_gl": 0}
		key = frappe.generate_hash(length=20)
		cards = frappe.db.count("Commera Gift Card")
		with self.set_user(self.admin_user):
			with (
				patch("commera.gift_cards.bulk.issue_batch", side_effect=frappe.ValidationError("No stock")),
				self.assertRaisesRegex(frappe.ValidationError, "No stock"),
			):
				bulk_issue_gift_cards(**batch, request_key=key)
			self.assertEqual(bulk_issue_gift_cards(**batch, request_key=key)["created_count"], 3)
		self.assertEqual(frappe.db.count("Commera Gift Card"), cards + 3)

	def test_a_repeated_request_key_queues_one_background_batch(self):
		from commera.api.admin.gift_cards import bulk_issue_gift_cards

		batch = {"mode": "generate", "count": 3, "initial_value": 40.0, "run_in_background": 1}
		key = frappe.generate_hash(length=20)
		with self.set_user(self.admin_user), patch.object(frappe, "enqueue") as enqueue:
			first = bulk_issue_gift_cards(**batch, request_key=key)
			second = bulk_issue_gift_cards(**batch, request_key=key)
		self.assertEqual(second["job_token"], first["job_token"])
		self.assertEqual(enqueue.call_count, 1)

	def test_a_three_decimal_currency_keeps_its_last_digit(self):
		from commera.api.admin.gift_cards import bulk_issue_gift_cards, download_bulk_gift_card_csv

		if not frappe.db.exists("Currency", "KWD"):
			frappe.get_doc(
				{"doctype": "Currency", "currency_name": "KWD", "smallest_currency_fraction_value": 0.001}
			).insert(ignore_permissions=True)
		code = f"FILS-{frappe.generate_hash(length=8).upper()}"
		with self.set_user(self.admin_user):
			generated = bulk_issue_gift_cards(
				mode="generate", count=1, initial_value=10.125, currency="KWD", post_gl=0
			)
			imported = bulk_issue_gift_cards(
				mode="import", csv_content=f"code,balance,currency\r\n{code},7.375,KWD\r\n", post_gl=0
			)
			rows = csv.DictReader(
				io.StringIO(download_bulk_gift_card_csv(generated["download_token"])["csv"])
			)
			self.assertEqual([row["initial_value"] for row in rows], ["10.125"])
		self.assertEqual(generated["total_amount"], 10.125)
		self.assertEqual(imported["total_amount"], 7.375)
		for batch, balance in ((generated, 10.125), (imported, 7.375)):
			card = batch["gift_cards"][0]["name"]
			self.assertEqual(flt(frappe.db.get_value("Commera Gift Card", card, "balance"), 3), balance)

	def test_a_mixed_batch_reports_the_currency_it_cannot_convert(self):
		from commera.api.admin.gift_cards import bulk_issue_gift_cards

		foreign = "JPY" if self.currency != "JPY" else "EUR"
		codes = [f"MIXED-{frappe.generate_hash(length=8).upper()}" for _index in range(2)]
		csv_content = (
			f"code,balance,currency\r\n{codes[0]},50.00,{self.currency}\r\n{codes[1]},900,{foreign}\r\n"
		)
		with (
			self.set_user(self.admin_user),
			patch("commera.gift_cards.gl.get_reporting_exchange_rate", return_value=0.0),
		):
			result = bulk_issue_gift_cards(mode="import", csv_content=csv_content, post_gl=0)
		self.assertEqual((result["currency"], result["total_amount"]), (self.currency, 50.0))
		self.assertEqual(result["unconverted_currencies"], [foreign])

	def test_bulk_generate_validates_bounds_prefix_and_max_issue_amount(self):
		from commera.api.admin.gift_cards import bulk_issue_gift_cards

		self.enable_gift_cards(max_issue_amount=500)

		with self.set_user(self.admin_user):
			with self.assertRaises(frappe.ValidationError):
				bulk_issue_gift_cards(mode="generate", count=0, initial_value=100)
			with self.assertRaises(frappe.ValidationError):
				bulk_issue_gift_cards(mode="generate", count=1001, initial_value=100)
			with self.assertRaises(frappe.ValidationError):
				bulk_issue_gift_cards(mode="generate", count=2, initial_value=0)
			with self.assertRaises(frappe.ValidationError):
				bulk_issue_gift_cards(mode="generate", count=2, initial_value=600)
			with self.assertRaises(frappe.ValidationError):
				bulk_issue_gift_cards(mode="generate", count=2, initial_value=100, code_prefix="BAD$!")
			with self.assertRaises(frappe.ValidationError):
				bulk_issue_gift_cards(
					mode="generate", count=2, initial_value=100, code_prefix="TOOLONGPREFIX"
				)
			with self.assertRaises(frappe.ValidationError):
				bulk_issue_gift_cards(
					mode="generate",
					count=2,
					initial_value=100,
					expires_on=str(add_days(getdate(today()), -1)),
				)

	def test_bulk_generate_background_mode_enqueues_after_commit_and_updates_job_status(self):
		from commera.api.admin.gift_cards import (
			bulk_issue_gift_cards,
			download_bulk_gift_card_csv,
			get_bulk_gift_card_job,
		)
		from commera.gift_cards import bulk as bulk_module

		enqueued_calls = []

		def capture_enqueue(method, **kwargs):
			enqueued_calls.append((method, kwargs))
			return None

		with self.set_user(self.admin_user):
			with patch.object(frappe, "enqueue", side_effect=capture_enqueue):
				queued = bulk_issue_gift_cards(
					mode="generate",
					count=3,
					initial_value=100.0,
					post_gl=0,
					run_in_background=1,
				)

			self.assertEqual(queued["status"], "queued")
			self.assertEqual(len(enqueued_calls), 1)
			enqueued_method, enqueued_kwargs = enqueued_calls[0]
			self.assertEqual(enqueued_method, "commera.gift_cards.bulk.run_bulk_gift_card_job")
			self.assertEqual(enqueued_kwargs["mode"], "generate")
			self.assertTrue(enqueued_kwargs["enqueue_after_commit"])

			# Simulate worker executing the enqueued payload.
			bulk_module.run_bulk_gift_card_job(
				job_token=enqueued_kwargs["job_token"],
				mode=enqueued_kwargs["mode"],
				payload=enqueued_kwargs["payload"],
			)

			finished = get_bulk_gift_card_job(queued["job_token"])
			self.assertEqual(finished["status"], "completed")
			self.assertEqual(finished["created_count"], 3)
			self.assertTrue(finished["download_token"])

			csv_payload = download_bulk_gift_card_csv(finished["download_token"])
			rows = list(csv.DictReader(io.StringIO(csv_payload["csv"])))
			self.assertEqual(len(rows), 3)


class TestGiftCardCsvMigrationImport(GiftCardBulkBreakageBase):
	def test_csv_migration_import_preserves_codes_balances_metadata_and_reconciles_gl(self):
		from commera.api.admin.gift_cards import bulk_issue_gift_cards, get_gift_card
		from commera.tests.test_admin_customers import make_customer

		customer = make_customer()
		expiry = str(add_days(getdate(today()), 365))
		baseline_gl = get_gift_card_liability_gl_balance(self.company, self.accounts["liability_account"])

		csv_content = (
			"\ufeffGift Card Code,Remaining Balance,Currency,Original Value,Customer,"
			"Recipient Email,Recipient Name,Expiry Date,Note\r\n"
			f"SHOP-MIGR-1001-AAAA,60.50,{self.currency},100.00,{customer},"
			f"alice@example.com,Alice,{expiry},Shopify migration\r\n"
			"WOO-9988-7766,125.00,,,,,,,Legacy store balance\r\n"
		)

		with self.set_user(self.admin_user):
			result = bulk_issue_gift_cards(mode="import", csv_content=csv_content, post_gl=1)

			self.assertEqual(result["status"], "completed")
			self.assertEqual(result["mode"], "import")
			self.assertEqual(result["created_count"], 2)
			self.assertEqual(result["skipped_count"], 0)
			self.assertEqual(result["errors"], [])
			self.assertEqual(flt(result["total_amount"], 2), 185.50)
			self.assertTrue(result["journal_entry"])
			self.assertIsNone(result.get("download_token"))
			self.assertEqual(len(result["gift_cards"]), 2)

			first_card = get_gift_card(result["gift_cards"][0]["name"])
			second_card = get_gift_card(result["gift_cards"][1]["name"])

		self.assertEqual(first_card["source"], "Bulk import")
		self.assertEqual(first_card["status"], "Active")
		self.assertEqual(first_card["initial_value"], 100.0)
		self.assertEqual(first_card["balance"], 60.50)
		self.assertEqual(first_card["currency"], self.currency)
		self.assertEqual(first_card["customer"], customer)
		self.assertEqual(first_card["recipient_email"], "alice@example.com")
		self.assertEqual(first_card["recipient_name"], "Alice")
		self.assertEqual(str(first_card["expires_on"]), expiry)
		self.assertEqual(first_card["note"], "Shopify migration")
		self.assertEqual(first_card["issue_journal_entry"], result["journal_entry"])
		self.assertEqual(first_card["transactions"][0]["amount"], 60.50)
		self.assertEqual(first_card["transactions"][0]["balance_after"], 60.50)
		self.assertEqual(get_gift_card_secret_code(first_card["name"]), "SHOP-MIGR-1001-AAAA")

		self.assertEqual(second_card["source"], "Bulk import")
		self.assertEqual(second_card["initial_value"], 125.0)
		self.assertEqual(second_card["balance"], 125.0)
		self.assertEqual(second_card["currency"], self.currency)
		self.assertEqual(
			normalize_gift_card_code(get_gift_card_secret_code(second_card["name"])),
			"WOO99887766",
		)

		for card_row in result["gift_cards"]:
			for secret_key in ("code", "code_secret", "code_hash", "public_token"):
				self.assertNotIn(secret_key, card_row)

		# GL Journal Entry reconciles the exact migrated remaining balance (60.50 + 125.00 = 185.50).
		gl_delta = flt(
			get_gift_card_liability_gl_balance(self.company, self.accounts["liability_account"])
			- baseline_gl,
			2,
		)
		self.assertEqual(gl_delta, 185.50)

	def test_csv_migration_import_reports_row_level_errors_for_duplicates_and_invalid_fields(self):
		from commera.api.admin.gift_cards import bulk_issue_gift_cards, issue_gift_card

		yesterday = str(add_days(getdate(today()), -1))
		with self.set_user(self.admin_user):
			issue_gift_card(initial_value=75.0, code="EXIST-1111-2222", post_gl=0)
			baseline_gl = get_gift_card_liability_gl_balance(self.company, self.accounts["liability_account"])

			csv_content = "\n".join(
				[
					"code,balance,currency,initial_value,customer,expires_on,note",
					f"MIGR-GOOD-0001,50.00,{self.currency},50.00,,,Valid row",
					f"migr good 0001,50.00,{self.currency},50.00,,,Duplicate in CSV",
					f"EXIST-1111-2222,75.00,{self.currency},75.00,,,Exists in DB",
					f"MIGR-ZERO-0002,0,{self.currency},,,,Zero balance",
					f"MIGR-NEGA-0003,-20,{self.currency},,,,Negative balance",
					f"MIGR-OVER-0004,120,{self.currency},100,,,Balance exceeds initial",
					"MIGR-CURR-0005,50,ZZZ,,,,Invalid currency",
					f"MIGR-DATE-0006,50,{self.currency},,,not-a-date,Invalid date",
					f"MIGR-PAST-0007,50,{self.currency},,,{yesterday},Past date",
					f"MIGR-CUST-0008,50,{self.currency},,No Such Customer 9999,,Unknown customer",
					f"SHORT,50,{self.currency},,,,Too short",
				]
			)
			result = bulk_issue_gift_cards(mode="import", csv_content=csv_content, post_gl=1)

		self.assertEqual(result["created_count"], 1)
		self.assertEqual(result["skipped_count"], 10)
		self.assertEqual(flt(result["total_amount"], 2), 50.0)
		self.assertEqual([err["row"] for err in result["errors"]], [3, 4, 5, 6, 7, 8, 9, 10, 11, 12])
		self.assertTrue(all(err.get("message") for err in result["errors"]))

		gl_delta = flt(
			get_gift_card_liability_gl_balance(self.company, self.accounts["liability_account"])
			- baseline_gl,
			2,
		)
		self.assertEqual(gl_delta, 50.0)

	def test_imported_csv_gift_card_redeems_through_checkout_and_reconciles_gl(self):
		from commera.api.admin.gift_cards import bulk_issue_gift_cards, get_gift_card
		from commera.sdk import cart as cart_sdk
		from commera.sdk import checkout as checkout_sdk
		from commera.tests import test_cart_checkout, test_plugin_events
		from commera.tests.test_sdk_checkout import BILLING_ADDRESS

		settings = frappe.get_cached_doc("Commera Settings")
		self.default_price_list = settings.get_default_price_list()
		self.sale_price_list = settings.get_sale_price_list()
		self.warehouse = settings.ecommerce_warehouse
		frappe.db.set_single_value("Commera Settings", "shipping_rule", None)
		frappe.clear_document_cache("Commera Settings", "Commera Settings")

		shopper = test_cart_checkout.TestCartCheckout.create_shopper(self)
		item = test_cart_checkout.TestCartCheckout.create_item(self, sale_rate=100.0)
		test_plugin_events.TestPluginEvents.list_item(self, item)

		baseline_gl = get_gift_card_liability_gl_balance(self.company, self.accounts["liability_account"])

		with self.set_user(self.admin_user):
			imported = bulk_issue_gift_cards(
				mode="import",
				csv_content=f"code,balance,currency\nSHOPIFY-2026-VIP9,150.00,{self.currency}\n",
				post_gl=1,
			)
		self.assertEqual(imported["created_count"], 1)
		card_name = imported["gift_cards"][0]["name"]

		with self.set_user(shopper):
			cart_sdk.add_lines([{"item_code": item, "qty": 1}])
			priced = cart_sdk.apply_code("shopify 2026 vip9", kind="gift_card")
			self.assertEqual(flt(priced["gift_card_total"], 2), 100.0)
			self.assertEqual(flt(priced["amount_due"], 2), 0.0)

			checkout_sdk.set_addresses(BILLING_ADDRESS)
			state = checkout_sdk.get()
			session = checkout_sdk.start_payment("", expected_total=0.0, expected_version=state["version"])
			completed = checkout_sdk.complete(session["reference_id"])
			self.assertTrue(completed["order"]["name"])

		with self.set_user(self.admin_user):
			detail = get_gift_card(card_name)
		self.assertEqual(detail["balance"], 50.0)
		self.assertEqual(detail["status"], "Active")
		self.assertEqual([tx["transaction_type"] for tx in detail["transactions"]], ["Issue", "Redeem"])

		# Liability GL: +150.00 migration import JE - 100.00 checkout redemption PE = +50.00.
		gl_delta = flt(
			get_gift_card_liability_gl_balance(self.company, self.accounts["liability_account"])
			- baseline_gl,
			2,
		)
		self.assertEqual(gl_delta, 50.0)

	def test_csv_import_rejects_ambiguous_customer_email(self):
		from commera.api.admin.gift_cards import bulk_issue_gift_cards

		shared_email = f"shared-gc-{frappe.generate_hash(length=6)}@example.com"
		customer_one = frappe.get_doc(
			{
				"doctype": "Customer",
				"customer_name": f"ZZ Shared First {frappe.generate_hash(length=6)}",
				"customer_type": "Individual",
				"email_id": shared_email,
			}
		).insert(ignore_permissions=True)
		customer_two = frappe.get_doc(
			{
				"doctype": "Customer",
				"customer_name": f"ZZ Shared Second {frappe.generate_hash(length=6)}",
				"customer_type": "Individual",
				"email_id": shared_email,
			}
		).insert(ignore_permissions=True)

		csv_content = (
			"code,balance,customer\n"
			f"AMBIG-1001-AAAA,50.00,{shared_email}\n"
			f"EXACT-1002-BBBB,75.00,{customer_one.name}\n"
		)
		with self.set_user(self.admin_user):
			result = bulk_issue_gift_cards(mode="import", csv_content=csv_content, post_gl=0)

		self.assertEqual(result["created_count"], 1)
		self.assertEqual(result["skipped_count"], 1)
		self.assertEqual(result["errors"][0]["row"], 2)
		self.assertIn("Multiple customers", result["errors"][0]["message"])
		self.assertEqual(result["gift_cards"][0]["customer"], customer_one.name)
		self.assertNotEqual(result["gift_cards"][0]["customer"], customer_two.name)


class TestGiftCardBreakageRecognition(GiftCardBulkBreakageBase):
	def get_account_net_credit(self, account: str) -> float:
		return get_gift_card_liability_gl_balance(self.company, account)

	def expire_card(self, card_name: str, expires_on) -> None:
		frappe.db.set_value(
			"Commera Gift Card",
			card_name,
			{"status": "Expired", "expires_on": expires_on},
		)

	def test_preview_and_batch_recognize_breakage_reconciles_gl_and_is_idempotent(self):
		from commera.api.admin.gift_cards import (
			disable_gift_card,
			get_gift_card,
			get_gift_cards,
			issue_gift_card,
			preview_breakage,
			recognize_breakage,
		)

		liability_account = self.accounts["liability_account"]
		income_account = self.accounts["breakage_income_account"]
		baseline_liability = self.get_account_net_credit(liability_account)
		baseline_income = self.get_account_net_credit(income_account)
		baseline_summary = flt(get_gift_cards()["summary"]["outstanding_liability"], 2)

		yesterday = add_days(getdate(today()), -1)
		ten_days_ago = add_days(getdate(today()), -10)

		with self.set_user(self.admin_user):
			active_card = issue_gift_card(initial_value=400.0, post_gl=1)["gift_card"]["name"]
			expired_one = issue_gift_card(initial_value=200.50, post_gl=1)["gift_card"]["name"]
			expired_two = issue_gift_card(initial_value=149.50, post_gl=1)["gift_card"]["name"]
			disabled_open = issue_gift_card(initial_value=100.0, post_gl=1)["gift_card"]["name"]
			disabled_closed = issue_gift_card(initial_value=80.0, post_gl=1)["gift_card"]["name"]
			expired_held = issue_gift_card(initial_value=75.0, post_gl=1)["gift_card"]["name"]

			self.expire_card(expired_one, yesterday)
			self.expire_card(expired_two, ten_days_ago)
			self.expire_card(expired_held, yesterday)
			frappe.db.set_value("Commera Gift Card", expired_held, "reserved_amount", 25.0)
			disable_gift_card(disabled_open, reason="Lost card", recognize_breakage=0)
			disable_gift_card(disabled_closed, reason="Closed immediately", recognize_breakage=1)

			# Scope to this test's cards so cards already on the site do not join the batch.
			scope = json.dumps(
				[active_card, expired_one, expired_two, disabled_open, disabled_closed, expired_held]
			)
			preview = preview_breakage(gift_cards=scope)
			self.assertEqual(preview["eligible_count"], 3)
			self.assertEqual(flt(preview["total_breakage"], 2), 450.0)
			self.assertEqual(
				[row["name"] for row in preview["gift_cards"]],
				sorted([expired_one, expired_two, disabled_open]),
			)
			for row in preview["gift_cards"]:
				for secret_key in ("code", "code_secret", "code_hash", "public_token"):
					self.assertNotIn(secret_key, row)

			cutoff_preview = preview_breakage(
				as_of_date=str(add_days(getdate(today()), -5)), gift_cards=scope
			)
			self.assertEqual(cutoff_preview["eligible_count"], 1)
			self.assertEqual(flt(cutoff_preview["total_breakage"], 2), 149.50)
			self.assertEqual(cutoff_preview["gift_cards"][0]["name"], expired_two)

			recognized = recognize_breakage(gift_cards=scope, note="Year-end breakage recognition")
			self.assertEqual(recognized["recognized_count"], 3)
			self.assertEqual(flt(recognized["total_breakage"], 2), 450.0)
			je_name = recognized["journal_entry"]
			self.assertTrue(je_name)

			# Verify state transitions, zeroed balances, and immutable Unredeemed balance transactions.
			for card_name, expected_amount in (
				(expired_one, -200.50),
				(expired_two, -149.50),
				(disabled_open, -100.0),
			):
				detail = get_gift_card(card_name)
				self.assertEqual(detail["status"], "Disabled")
				self.assertEqual(detail["balance"], 0.0)
				self.assertEqual(detail["breakage_journal_entry"], je_name)
				last_tx = detail["transactions"][-1]
				self.assertEqual(last_tx["transaction_type"], "Unredeemed balance")
				self.assertEqual(last_tx["amount"], expected_amount)
				self.assertEqual(last_tx["balance_after"], 0.0)
				self.assertEqual(last_tx["journal_entry"], je_name)

			# Active and held cards remain untouched.
			self.assertEqual(get_gift_card(active_card)["status"], "Active")
			self.assertEqual(get_gift_card(active_card)["balance"], 400.0)
			self.assertEqual(get_gift_card(expired_held)["status"], "Expired")
			self.assertEqual(get_gift_card(expired_held)["balance"], 75.0)

			# GL reconciliation: Liability == SUM(remaining card balances) == 400 + 75 = 475.
			liability_delta = flt(self.get_account_net_credit(liability_account) - baseline_liability, 2)
			income_delta = flt(self.get_account_net_credit(income_account) - baseline_income, 2)
			listing = get_gift_cards()
			self.assertEqual(liability_delta, 475.0)
			self.assertEqual(flt(listing["summary"]["outstanding_liability"] - baseline_summary, 2), 475.0)
			self.assertEqual(income_delta, 530.0)  # 80.0 from disabled_closed + 450.0 batch breakage

			# Strict idempotency: running recognize_breakage again closes 0 cards and posts no JE.
			replay = recognize_breakage(gift_cards=scope, note="Second run")
			self.assertEqual(replay["recognized_count"], 0)
			self.assertEqual(replay["total_breakage"], 0.0)
			self.assertIsNone(replay["journal_entry"])
			self.assertEqual(replay["gift_cards"], [])
			self.assertEqual(
				flt(self.get_account_net_credit(liability_account) - baseline_liability, 2),
				475.0,
			)

	def test_single_card_recognize_breakage_closes_only_selected_card(self):
		from commera.api.admin.gift_cards import (
			get_gift_card,
			issue_gift_card,
			preview_breakage,
			recognize_breakage,
		)

		yesterday = add_days(getdate(today()), -1)
		with self.set_user(self.admin_user):
			card_one = issue_gift_card(initial_value=250.0, post_gl=1)["gift_card"]["name"]
			card_two = issue_gift_card(initial_value=300.0, post_gl=1)["gift_card"]["name"]
			self.expire_card(card_one, yesterday)
			self.expire_card(card_two, yesterday)

			preview = preview_breakage(gift_cards=f'["{card_one}"]')
			self.assertEqual(preview["eligible_count"], 1)
			self.assertEqual(flt(preview["total_breakage"], 2), 250.0)

			result = recognize_breakage(gift_cards=[card_one], note="Single card close")
			self.assertEqual(result["recognized_count"], 1)
			self.assertEqual(flt(result["total_breakage"], 2), 250.0)
			self.assertTrue(result["journal_entry"])

			detail_one = get_gift_card(card_one)
			detail_two = get_gift_card(card_two)
			self.assertEqual(detail_one["status"], "Disabled")
			self.assertEqual(detail_one["balance"], 0.0)
			self.assertEqual(detail_one["breakage_journal_entry"], result["journal_entry"])
			self.assertEqual(detail_two["status"], "Expired")
			self.assertEqual(detail_two["balance"], 300.0)
			self.assertFalse(detail_two["breakage_journal_entry"])

			replay = recognize_breakage(gift_cards=[card_one])
			self.assertEqual(replay["recognized_count"], 0)
			self.assertIsNone(replay["journal_entry"])

	def test_bulk_and_breakage_admin_apis_enforce_permissions_and_read_only(self):
		from commera.api.admin import gift_cards as api
		from commera.platform.roles import COMMERA_USER
		from commera.tests.test_order_access import make_website_user

		for read_endpoint in (api.get_bulk_gift_card_job, api.preview_breakage):
			self.assertTrue(getattr(read_endpoint, "read_only", False))

		basic_staff = make_staff_user(COMMERA_USER)
		shopper = make_website_user()
		calls = (
			lambda: api.bulk_issue_gift_cards(mode="generate", count=1, initial_value=50),
			lambda: api.get_bulk_gift_card_job("missing-token"),
			lambda: api.download_bulk_gift_card_csv("missing-token"),
			lambda: api.confirm_bulk_gift_card_csv_download("missing-token"),
			lambda: api.preview_breakage(),
			lambda: api.recognize_breakage(),
		)
		for unauthorized in (basic_staff, shopper):
			with self.set_user(unauthorized):
				for call in calls:
					with self.assertRaises(frappe.PermissionError):
						call()

	def test_csv_import_defaults_post_gl_from_settings_and_supports_background_queue(self):
		from commera.api.admin.gift_cards import bulk_issue_gift_cards, get_bulk_gift_card_job
		from commera.gift_cards import bulk as bulk_module

		self.enable_gift_cards(post_gl_on_manual_issue=1)
		baseline_gl = get_gift_card_liability_gl_balance(self.company, self.accounts["liability_account"])
		csv_one = "code,balance\r\nIMPDEF-1001-AAAA,120.00\r\n"

		with self.set_user(self.admin_user):
			result_gl = bulk_issue_gift_cards(mode="import", csv_content=csv_one)
		self.assertTrue(result_gl["journal_entry"])
		self.assertEqual(
			flt(
				get_gift_card_liability_gl_balance(self.company, self.accounts["liability_account"])
				- baseline_gl,
				2,
			),
			120.0,
		)

		self.enable_gift_cards(post_gl_on_manual_issue=0)
		csv_two = "code,balance\r\nIMPDEF-1002-BBBB,80.00\r\n"
		with self.set_user(self.admin_user):
			result_no_gl = bulk_issue_gift_cards(mode="import", csv_content=csv_two)
		self.assertIsNone(result_no_gl["journal_entry"])
		self.assertEqual(
			flt(
				get_gift_card_liability_gl_balance(self.company, self.accounts["liability_account"])
				- baseline_gl,
				2,
			),
			120.0,
		)

		# Background execution enqueues to queue="long" with enqueue_after_commit=True.
		enqueued_calls = []

		def capture_enqueue(method, **kwargs):
			enqueued_calls.append((method, kwargs))
			return None

		csv_bg = "code,balance\r\nIMPBG-2001-CCCC,65.00\r\nIMPBG-2002-DDDD,35.00\r\n"
		with self.set_user(self.admin_user):
			with patch.object(frappe, "enqueue", side_effect=capture_enqueue):
				queued = bulk_issue_gift_cards(mode="import", csv_content=csv_bg, run_in_background=1)

			self.assertEqual(queued["status"], "queued")
			self.assertEqual(queued["mode"], "import")
			self.assertEqual(len(enqueued_calls), 1)
			method_name, enqueue_kwargs = enqueued_calls[0]
			self.assertEqual(method_name, "commera.gift_cards.bulk.run_bulk_gift_card_job")
			self.assertEqual(enqueue_kwargs["mode"], "import")
			self.assertEqual(enqueue_kwargs["queue"], "long")
			self.assertTrue(enqueue_kwargs["enqueue_after_commit"])

			bulk_module.run_bulk_gift_card_job(
				job_token=enqueue_kwargs["job_token"],
				mode=enqueue_kwargs["mode"],
				payload=enqueue_kwargs["payload"],
			)
			finished = get_bulk_gift_card_job(queued["job_token"])
			self.assertEqual(finished["status"], "completed")
			self.assertEqual(finished["created_count"], 2)

	def test_foreign_currency_gl_converts_via_exchange_rate_and_groups_imports_and_breakage(self):
		from commera.analytics.queries import get_gift_card_window_summary
		from commera.api.admin.gift_cards import (
			bulk_issue_gift_cards,
			issue_gift_card,
			recognize_breakage,
		)
		from commera.gift_cards.queries import get_liability_summary

		foreign_a = "EUR" if self.currency != "EUR" else "USD"
		foreign_b = "GBP" if self.currency != "GBP" else "CAD"
		for curr, rate in ((foreign_a, 85.0), (foreign_b, 105.0)):
			frappe.get_doc(
				{
					"doctype": "Currency Exchange",
					"date": today(),
					"from_currency": curr,
					"to_currency": self.currency,
					"exchange_rate": rate,
					"for_buying": 1,
					"for_selling": 1,
				}
			).insert(ignore_permissions=True)

		baseline_gl = get_gift_card_liability_gl_balance(self.company, self.accounts["liability_account"])
		baseline_summary = flt(get_liability_summary()["outstanding_liability"], 2)

		with self.set_user(self.admin_user):
			# 1. Manual foreign-currency issue converts 100 foreign_a -> 8500 base currency.
			manual_fx = issue_gift_card(initial_value=100.0, currency=foreign_a, post_gl=1)
			self.assertEqual(
				flt(
					get_gift_card_liability_gl_balance(self.company, self.accounts["liability_account"])
					- baseline_gl,
					2,
				),
				8500.0,
			)

			# 2. Mixed-currency CSV import groups GL postings by currency and converts each cleanly.
			csv_mixed = (
				"code,balance,currency\r\n"
				f"FXIMP-1001-AAAA,50.00,{foreign_a}\r\n"
				f"FXIMP-1002-BBBB,20.00,{foreign_b}\r\n"
			)
			imported = bulk_issue_gift_cards(mode="import", csv_content=csv_mixed, post_gl=1)
			self.assertEqual(len(imported["journal_entries"]), 2)
			# 8500 + (50*85=4250) + (20*105=2100) = 14850.00
			self.assertEqual(
				flt(
					get_gift_card_liability_gl_balance(self.company, self.accounts["liability_account"])
					- baseline_gl,
					2,
				),
				14850.0,
			)

			# 3. Liability and analytics window summaries convert to base currency and expose per-currency buckets.
			summary = get_liability_summary()
			self.assertEqual(flt(summary["outstanding_liability"] - baseline_summary, 2), 14850.0)
			by_curr = {row["currency"]: row["amount"] for row in summary["outstanding_by_currency"]}
			self.assertGreaterEqual(by_curr.get(foreign_a, 0.0), 150.0)
			self.assertGreaterEqual(by_curr.get(foreign_b, 0.0), 20.0)

			window = get_gift_card_window_summary(
				add_days(getdate(today()), -1), add_days(getdate(today()), 2)
			)
			self.assertEqual(flt(window["outstanding_liability"] - baseline_summary, 2), 14850.0)

			# 4. Breakage across mixed currencies groups by currency and reverses exact converted GL.
			yesterday = add_days(getdate(today()), -1)
			fx_names = [manual_fx["gift_card"]["name"], *(c["name"] for c in imported["gift_cards"])]
			for card_name in fx_names:
				frappe.db.set_value(
					"Commera Gift Card",
					card_name,
					{"status": "Expired", "expires_on": yesterday},
				)
			broken = recognize_breakage(gift_cards=fx_names, note="FX breakage")
			self.assertEqual(len(broken["journal_entries"]), 2)
			self.assertEqual(
				flt(
					get_gift_card_liability_gl_balance(self.company, self.accounts["liability_account"])
					- baseline_gl,
					2,
				),
				0.0,
			)

			# 5. Missing exchange rate raises clear validation error instead of booking unconverted units.
			with patch("erpnext.setup.utils.get_exchange_rate", return_value=0.0):
				with self.assertRaisesRegex(frappe.ValidationError, "No valid exchange rate"):
					issue_gift_card(initial_value=100.0, currency="JPY", post_gl=1)
