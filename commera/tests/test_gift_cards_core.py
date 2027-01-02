# Copyright (c) 2026, company@bwhstudios.com and Contributors
# Integration tests for the core Gift Card ledger, settings, ERPNext accounting, and Admin APIs.

import frappe
from frappe.tests import IntegrationTestCase

from commera.platform.roles import COMMERA_ADMIN, COMMERA_USER
from commera.tests.test_order_access import make_staff_user, make_website_user


class TestGiftCardSchemaAndPermissions(IntegrationTestCase):
	def test_gift_card_doctypes_and_custom_fields_exist(self):
		for doctype in (
			"Commera Gift Card",
			"Commera Gift Card Transaction",
			"Commera Gift Card Hold",
			"Commera Gift Card Settings",
		):
			self.assertTrue(frappe.db.exists("DocType", doctype), f"Missing DocType {doctype}")

		expected_fields = {
			"Item": (
				"commera_is_gift_card",
				"commera_gift_card_expiry_days",
				"commera_gift_card_template_suffix",
			),
			"Commera Cart": ("gift_cards",),
			"Quotation": (
				"commera_gift_card_allocations",
				"commera_gift_card_amount",
				"commera_contains_gift_card",
				"commera_digital_only",
			),
			"Sales Order": (
				"commera_gift_card_allocations",
				"commera_gift_card_amount",
				"commera_contains_gift_card",
				"commera_digital_only",
			),
			"Quotation Item": ("commera_is_gift_card",),
			"Sales Order Item": ("commera_is_gift_card",),
		}
		for doctype, fieldnames in expected_fields.items():
			meta = frappe.get_meta(doctype)
			for fieldname in fieldnames:
				self.assertIsNotNone(meta.get_field(fieldname), f"Missing {doctype}.{fieldname}")

	def test_commera_admin_has_expected_doctype_permissions(self):
		admin_user = make_staff_user(COMMERA_ADMIN)
		basic_staff = make_staff_user(COMMERA_USER)
		shopper = make_website_user()

		for doctype in ("Commera Gift Card", "Commera Gift Card Hold", "Commera Gift Card Settings"):
			for permission in ("read", "write", "create"):
				self.assertTrue(
					frappe.has_permission(doctype, permission, user=admin_user),
					f"Commera Admin missing {permission} on {doctype}",
				)

		self.assertTrue(frappe.has_permission("Commera Gift Card Transaction", "read", user=admin_user))
		self.assertFalse(frappe.has_permission("Commera Gift Card Transaction", "write", user=admin_user))
		self.assertFalse(frappe.has_permission("Commera Gift Card Transaction", "delete", user=admin_user))

		for user in (basic_staff, shopper):
			for doctype in (
				"Commera Gift Card",
				"Commera Gift Card Transaction",
				"Commera Gift Card Hold",
				"Commera Gift Card Settings",
			):
				self.assertFalse(
					frappe.has_permission(doctype, "read", user=user),
					f"{user} should not read {doctype}",
				)

	def test_direct_gift_card_and_hold_saves_outside_ledger_are_rejected(self):
		from frappe.utils.data import add_to_date, now_datetime

		from commera.api.admin.gift_cards import freeze_gift_card, issue_gift_card

		admin_user = make_staff_user(COMMERA_ADMIN)
		self.addCleanup(frappe.set_user, "Administrator")

		with self.set_user(admin_user):
			issued = issue_gift_card(initial_value=100.0, post_gl=0)
			card_name = issued["gift_card"]["name"]
			company = issued["gift_card"]["company"]
			currency = issued["gift_card"]["currency"]

			direct_card = frappe.get_doc(
				{
					"doctype": "Commera Gift Card",
					"status": "Active",
					"source": "Manual",
					"company": company,
					"currency": currency,
					"initial_value": 500.0,
					"balance": 500.0,
					"code_hash": frappe.generate_hash(length=32),
					"code_secret": "ABCD-EFGH-JKLM-NPQR",
					"last_characters": "NPQR",
					"public_token": frappe.generate_hash(length=24),
				}
			)
			with self.assertRaises(frappe.ValidationError):
				direct_card.insert()

			freeze_gift_card(card_name, reason="Hold check")
			for fieldname, value in (
				("balance", 999.0),
				("initial_value", 999.0),
				("status", "Active"),
				("code_secret", "WXYZ-2345-6789-ABCD"),
				("reserved_amount", 50.0),
			):
				with self.subTest(field=fieldname):
					card_doc = frappe.get_doc("Commera Gift Card", card_name)
					card_doc.set(fieldname, value)
					with self.assertRaises(frappe.ValidationError):
						card_doc.save()

			saved = frappe.db.get_value(
				"Commera Gift Card",
				card_name,
				["balance", "initial_value", "status", "reserved_amount"],
				as_dict=True,
			)
			self.assertEqual(
				(saved.balance, saved.initial_value, saved.status, saved.reserved_amount),
				(100.0, 100.0, "Frozen", 0.0),
			)

			direct_hold = frappe.get_doc(
				{
					"doctype": "Commera Gift Card Hold",
					"gift_card": card_name,
					"status": "Active",
					"amount": 25.0,
					"currency": currency,
					"expires_at": add_to_date(now_datetime(), minutes=30),
				}
			)
			with self.assertRaises(frappe.ValidationError):
				direct_hold.insert()


class TestGiftCardCodes(IntegrationTestCase):
	def test_generated_code_uses_unambiguous_alphabet_and_group_formatting(self):
		from commera.gift_cards.codes import (
			CODE_ALPHABET,
			generate_gift_card_code,
			get_last_characters,
			mask_gift_card_code,
			normalize_gift_card_code,
		)

		forbidden = set("0O1IL")
		seen = set()
		for _ in range(30):
			code = generate_gift_card_code()
			self.assertEqual(len(code), 19)
			self.assertEqual([len(part) for part in code.split("-")], [4, 4, 4, 4])
			normalized = normalize_gift_card_code(code)
			self.assertEqual(len(normalized), 16)
			self.assertTrue(set(normalized).issubset(set(CODE_ALPHABET)))
			self.assertFalse(set(normalized) & forbidden)
			seen.add(normalized)
			self.assertEqual(get_last_characters(code), normalized[-4:])
			self.assertEqual(
				mask_gift_card_code(get_last_characters(code)), f"•••• •••• •••• {normalized[-4:]}"
			)

		self.assertEqual(len(seen), 30)

	def test_hash_is_case_and_separator_insensitive(self):
		from commera.gift_cards.codes import hash_gift_card_code

		first = hash_gift_card_code("7K9P-M4XQ-R8WT-3V2N")
		second = hash_gift_card_code("  7k9p m4xq-r8wt 3v2n ")
		other = hash_gift_card_code("7K9P-M4XQ-R8WT-3V2M")

		self.assertEqual(len(first), 64)
		self.assertEqual(first, second)
		self.assertNotEqual(first, other)


class TestGiftCardSettingsAndAccounting(IntegrationTestCase):
	def test_enabling_gift_cards_as_commera_admin_auto_provisions_erpnext_accounting(self):
		from commera.api.admin.gift_cards import get_gift_card_settings, save_gift_card_settings
		from commera.gift_cards.accounting import (
			GIFT_CARD_PAYMENT_MODE,
			ensure_gift_card_accounting,
		)
		from commera.tests.test_admin_orders import COMPANY

		admin_user = make_staff_user(COMMERA_ADMIN)
		with self.set_user(admin_user):
			saved = save_gift_card_settings(enabled=1)
			fetched = get_gift_card_settings()

		self.assertEqual(saved["enabled"], 1)
		self.assertEqual(fetched["enabled"], 1)
		self.assertEqual(fetched["company"], COMPANY)

		liability = frappe.db.get_value(
			"Account",
			saved["liability_account"],
			["company", "root_type", "account_type", "is_group"],
			as_dict=True,
		)
		self.assertEqual(liability.company, COMPANY)
		self.assertEqual(liability.root_type, "Liability")
		self.assertEqual(liability.account_type or "", "")
		self.assertEqual(liability.is_group, 0)

		expense = frappe.db.get_value(
			"Account",
			saved["promotional_expense_account"],
			["company", "root_type", "is_group"],
			as_dict=True,
		)
		self.assertEqual(expense.company, COMPANY)
		self.assertEqual(expense.root_type, "Expense")
		self.assertEqual(expense.is_group, 0)

		income = frappe.db.get_value(
			"Account",
			saved["breakage_income_account"],
			["company", "root_type", "is_group"],
			as_dict=True,
		)
		self.assertEqual(income.company, COMPANY)
		self.assertEqual(income.root_type, "Income")
		self.assertEqual(income.is_group, 0)

		mode = frappe.get_doc("Mode of Payment", GIFT_CARD_PAYMENT_MODE)
		self.assertEqual(mode.enabled, 1)
		self.assertEqual(mode.type, "General")
		mapped = next((row.default_account for row in mode.accounts if row.company == COMPANY), None)
		self.assertEqual(mapped, saved["liability_account"])

		template = frappe.get_doc("Item Tax Template", saved["tax_exempt_item_tax_template"])
		self.assertEqual(template.company, COMPANY)
		self.assertTrue(template.taxes)
		self.assertTrue(all(row.tax_rate == 0 for row in template.taxes))

		second = ensure_gift_card_accounting(COMPANY)
		self.assertEqual(second["liability_account"], saved["liability_account"])
		self.assertEqual(second["promotional_expense_account"], saved["promotional_expense_account"])
		self.assertEqual(second["breakage_income_account"], saved["breakage_income_account"])
		self.assertEqual(second["tax_exempt_item_tax_template"], saved["tax_exempt_item_tax_template"])

	def test_settings_validation_rejects_invalid_expiry_and_order_limits(self):
		from commera.api.admin.gift_cards import save_gift_card_settings

		with self.assertRaises(frappe.ValidationError):
			save_gift_card_settings(default_expiry_policy="After Duration", default_expiry_value=0)
		with self.assertRaises(frappe.ValidationError):
			save_gift_card_settings(max_cards_per_order=0)

	def test_get_gift_card_settings_exposes_read_only_email_enabled_flags(self):
		from commera.api.admin.gift_cards import get_gift_card_settings
		from commera.emails.notifications import get_customer_email_setting, seed_customer_emails
		from commera.gift_cards.emails import EMAIL_ISSUED, EMAIL_RECEIVED
		from commera.gift_cards.settings import save_gift_card_settings_values

		self.addCleanup(frappe.clear_document_cache, "Commera Settings", "Commera Settings")
		seed_customer_emails()
		received_row = get_customer_email_setting(EMAIL_RECEIVED)
		issued_row = get_customer_email_setting(EMAIL_ISSUED)
		self.addCleanup(frappe.db.set_value, "Commera Email", received_row.name, "enabled", 1)
		self.addCleanup(frappe.db.set_value, "Commera Email", issued_row.name, "enabled", 1)

		frappe.db.set_value("Commera Email", received_row.name, "enabled", 1)
		frappe.db.set_value("Commera Email", issued_row.name, "enabled", 1)
		frappe.clear_document_cache("Commera Settings", "Commera Settings")

		enabled_settings = get_gift_card_settings()
		self.assertIs(enabled_settings["recipient_email_enabled"], True)
		self.assertIs(enabled_settings["issued_email_enabled"], True)

		frappe.db.set_value("Commera Email", received_row.name, "enabled", 0)
		frappe.db.set_value("Commera Email", issued_row.name, "enabled", 0)
		frappe.clear_document_cache("Commera Settings", "Commera Settings")

		disabled_settings = get_gift_card_settings()
		self.assertIs(disabled_settings["recipient_email_enabled"], False)
		self.assertIs(disabled_settings["issued_email_enabled"], False)

		# Echoing read-only email flags back to save_gift_card_settings_values is ignored cleanly.
		saved = save_gift_card_settings_values(
			{"enabled": 1, "recipient_email_enabled": True, "issued_email_enabled": True}
		)
		self.assertIs(saved["recipient_email_enabled"], False)
		self.assertIs(saved["issued_email_enabled"], False)


class TestGiftCardIssuanceAndReads(IntegrationTestCase):
	def setUp(self):
		from commera.api.admin.gift_cards import save_gift_card_settings

		save_gift_card_settings(
			enabled=1,
			post_gl_on_manual_issue=1,
			default_expiry_policy="Never",
			max_issue_amount=0,
		)

	def test_manual_issue_reveals_code_once_posts_gl_and_masks_reads(self):
		from commera.api.admin.gift_cards import get_gift_card, get_gift_cards, issue_gift_card
		from commera.gift_cards.codes import get_gift_card_secret_code, hash_gift_card_code

		admin_user = make_staff_user(COMMERA_ADMIN)
		with self.set_user(admin_user):
			issued = issue_gift_card(initial_value=500, note="VIP reward")
			card_name = issued["gift_card"]["name"]
			plaintext_code = issued["code"]

			detail = get_gift_card(card_name)
			listing = get_gift_cards(search=issued["gift_card"]["last_characters"])

		self.assertEqual(len(plaintext_code), 19)
		self.assertEqual(get_gift_card_secret_code(card_name), plaintext_code)
		stored = frappe.db.get_value(
			"Commera Gift Card",
			card_name,
			["code_hash", "public_token", "issue_journal_entry", "balance", "initial_value", "status"],
			as_dict=True,
		)
		self.assertEqual(stored.code_hash, hash_gift_card_code(plaintext_code))
		self.assertTrue(stored.public_token)
		self.assertTrue(stored.issue_journal_entry)
		self.assertEqual(stored.balance, 500.0)
		self.assertEqual(stored.status, "Active")

		for secret_key in ("code", "code_secret", "code_hash", "public_token"):
			self.assertNotIn(secret_key, detail)
			self.assertNotIn(secret_key, listing["gift_cards"][0])

		self.assertEqual(detail["masked_code"], f"•••• •••• •••• {detail['last_characters']}")
		self.assertEqual(len(detail["transactions"]), 1)
		self.assertEqual(detail["transactions"][0]["transaction_type"], "Issue")
		self.assertEqual(detail["transactions"][0]["amount"], 500.0)
		self.assertEqual(detail["transactions"][0]["journal_entry"], stored.issue_journal_entry)

		self.assertEqual(listing["total"], 1)
		self.assertEqual(listing["gift_cards"][0]["name"], card_name)
		self.assertGreaterEqual(listing["summary"]["outstanding_liability"], 500.0)
		self.assertGreaterEqual(listing["summary"]["active_count"], 1)

	def test_custom_code_duplicate_guard_max_issue_and_default_expiry(self):
		from frappe.utils.data import add_days, getdate, today

		from commera.api.admin.gift_cards import issue_gift_card, save_gift_card_settings

		save_gift_card_settings(
			default_expiry_policy="After Duration",
			default_expiry_value=90,
			default_expiry_unit="Days",
			max_issue_amount=1000,
			post_gl_on_manual_issue=0,
		)

		with self.assertRaises(frappe.ValidationError):
			issue_gift_card(initial_value=1500)

		issued = issue_gift_card(initial_value=250, code="holiday-2026-vip")
		self.assertEqual(issued["code"], "HOLIDAY2026VIP")
		self.assertEqual(getdate(issued["gift_card"]["expires_on"]), add_days(getdate(today()), 90))
		self.assertFalse(issued["gift_card"]["issue_journal_entry"])

		with self.assertRaises(frappe.ValidationError):
			issue_gift_card(initial_value=100, code="HOLIDAY2026VIP")

	def test_default_expiry_of_a_scheduled_card_counts_from_its_send_date(self):
		from frappe.utils.data import add_days, getdate, today

		from commera.api.admin.gift_cards import save_gift_card_settings
		from commera.gift_cards import ledger

		save_gift_card_settings(
			default_expiry_policy="After Duration", default_expiry_value=30, default_expiry_unit="Days"
		)
		send_on = add_days(getdate(today()), 60)
		scheduled = {
			"send_to_recipient": 1,
			"recipient_email": "later@example.com",
			"send_on": str(send_on),
			"post_gl": 0,
		}

		card = ledger.issue(100, **scheduled)["gift_card"]
		self.assertEqual(card["status"], "Scheduled")
		self.assertEqual(getdate(card["expires_on"]), add_days(getdate(today()), 90))

		immediate = ledger.issue(100, post_gl=0)["gift_card"]
		self.assertEqual(getdate(immediate["expires_on"]), add_days(getdate(today()), 30))

		with self.assertRaisesRegex(frappe.ValidationError, "before the scheduled send date"):
			ledger.issue(100, expires_on=str(add_days(send_on, -1)), **scheduled)
		same_day = ledger.issue(100, expires_on=str(send_on), **scheduled)["gift_card"]
		self.assertEqual(getdate(same_day["expires_on"]), send_on)

		for values in ({"send_on": str(add_days(send_on, 1))}, {"expires_on": str(add_days(send_on, -1))}):
			with (
				self.subTest(**values),
				self.assertRaisesRegex(frappe.ValidationError, "before the scheduled send date"),
			):
				ledger.update(same_day["name"], values)
		moved = ledger.update(
			same_day["name"],
			{"send_on": str(add_days(send_on, 1)), "expires_on": str(add_days(send_on, 1))},
		)
		self.assertEqual(getdate(moved["expires_on"]), add_days(send_on, 1))

	def test_three_decimal_currency_amounts_survive_the_whole_ledger(self):
		from commera.gift_cards import ledger
		from commera.gift_cards.events import build_gift_card_event_payload, resolve_card_row
		from commera.tests.test_admin_orders import make_test_sales_order

		self.assertEqual(ledger.get_currency_precision("KWD"), 3)
		card_name = ledger.issue(10.125, currency="KWD", post_gl=0)["gift_card"]["name"]

		def read_balance():
			return float(frappe.db.get_value("Commera Gift Card", card_name, "balance"))

		self.assertEqual(read_balance(), 10.125)
		payload = build_gift_card_event_payload(resolve_card_row(card_name))
		self.assertEqual((payload["initial_value"], payload["balance"]), (10.125, 10.125))
		self.assertEqual(ledger.inspect(card_name)[card_name].available_balance, 10.125)

		self.assertEqual(ledger.credit(card_name, 1.005, post_gl=0)["transaction"]["amount"], 1.005)
		self.assertEqual(read_balance(), 11.13)
		self.assertEqual(ledger.debit(card_name, 0.755, post_gl=0)["transaction"]["amount"], -0.755)
		self.assertEqual(read_balance(), 10.375)

		sales_order = make_test_sales_order()
		sales_order.currency = "KWD"
		(redeemed,) = ledger.redeem([{"gift_card": card_name, "amount": 0.25}], sales_order=sales_order)
		self.assertEqual(redeemed["amount"], 0.25)

		detail = ledger.get_gift_card_detail(card_name)
		self.assertEqual((detail["initial_value"], detail["balance"]), (10.125, 10.125))
		self.assertEqual(detail["available_balance"], 10.125)
		self.assertCountEqual(
			[row["amount"] for row in detail["transactions"]], [10.125, 1.005, -0.755, -0.25]
		)
		self.assertEqual(frappe.get_doc("Commera Gift Card", card_name).available_balance, 10.125)

	def test_card_deletion_and_transaction_mutation_are_blocked(self):
		from commera.api.admin.gift_cards import issue_gift_card

		issued = issue_gift_card(initial_value=200, post_gl=0)
		card_name = issued["gift_card"]["name"]
		tx_name = issued["gift_card"]["transactions"][0]["name"]

		with self.assertRaises(frappe.ValidationError):
			frappe.delete_doc("Commera Gift Card", card_name, ignore_permissions=True)

		tx_doc = frappe.get_doc("Commera Gift Card Transaction", tx_name)
		tx_doc.note = "Tampered"
		with self.assertRaises(frappe.ValidationError):
			tx_doc.save(ignore_permissions=True)

		with self.assertRaises(frappe.ValidationError):
			frappe.delete_doc("Commera Gift Card Transaction", tx_name, ignore_permissions=True)


class TestGiftCardLifecycleAndAdjustments(IntegrationTestCase):
	def setUp(self):
		from commera.api.admin.gift_cards import save_gift_card_settings

		save_gift_card_settings(enabled=1, post_gl_on_manual_issue=1, default_expiry_policy="Never")

	def test_idempotent_credit_and_debit_and_exhaustion_transitions(self):
		from commera.api.admin.gift_cards import credit_gift_card, debit_gift_card, issue_gift_card

		card_name = issue_gift_card(initial_value=300)["gift_card"]["name"]

		first_credit = credit_gift_card(card_name, amount=100, note="Bonus", idempotency_key="cred-1")
		replay_credit = credit_gift_card(card_name, amount=100, note="Bonus", idempotency_key="cred-1")
		self.assertEqual(first_credit["gift_card"]["balance"], 400.0)
		self.assertEqual(replay_credit["gift_card"]["balance"], 400.0)
		self.assertEqual(first_credit["transaction"]["name"], replay_credit["transaction"]["name"])

		with self.assertRaises(frappe.ValidationError):
			credit_gift_card(card_name, amount=50, idempotency_key="cred-1")

		frappe.db.set_value("Commera Gift Card", card_name, "reserved_amount", 150.0)
		with self.assertRaises(frappe.ValidationError):
			debit_gift_card(card_name, amount=300, note="Exceeds available")
		frappe.db.set_value("Commera Gift Card", card_name, "reserved_amount", 0.0)

		first_debit = debit_gift_card(card_name, amount=400, note="Full spend", idempotency_key="deb-1")
		replay_debit = debit_gift_card(card_name, amount=400, note="Full spend", idempotency_key="deb-1")
		self.assertEqual(first_debit["gift_card"]["balance"], 0.0)
		self.assertEqual(first_debit["gift_card"]["status"], "Exhausted")
		self.assertEqual(first_debit["transaction"]["amount"], -400.0)
		self.assertEqual(first_debit["transaction"]["name"], replay_debit["transaction"]["name"])

		with self.assertRaises(frappe.ValidationError):
			debit_gift_card(card_name, amount=1)

		reloaded = credit_gift_card(card_name, amount=75, note="Top-up")
		self.assertEqual(reloaded["gift_card"]["status"], "Active")
		self.assertEqual(reloaded["gift_card"]["balance"], 75.0)

	def test_update_allows_unsent_recipient_edits_and_blocks_sent_or_disabled(self):
		from frappe.utils.data import add_days, getdate, now_datetime, today

		from commera.api.admin.gift_cards import disable_gift_card, issue_gift_card, update_gift_card
		from commera.tests.test_admin_customers import make_customer

		customer = make_customer()
		future_send = add_days(getdate(today()), 5)
		future_expiry = add_days(getdate(today()), 180)
		issued = issue_gift_card(
			initial_value=500,
			send_to_recipient=1,
			recipient_name="Amina",
			recipient_email="amina@example.com",
			send_on=str(future_send),
		)
		card_name = issued["gift_card"]["name"]
		self.assertEqual(issued["gift_card"]["status"], "Scheduled")

		updated = update_gift_card(
			card_name,
			customer=customer,
			expires_on=str(future_expiry),
			note="Corrected recipient email",
			recipient_email="amina.updated@example.com",
			recipient_message="Happy birthday!",
		)
		self.assertEqual(updated["customer"], customer)
		self.assertEqual(getdate(updated["expires_on"]), future_expiry)
		self.assertEqual(updated["recipient_email"], "amina.updated@example.com")
		self.assertEqual(updated["recipient_message"], "Happy birthday!")
		self.assertEqual(updated["note"], "Corrected recipient email")

		frappe.db.set_value("Commera Gift Card", card_name, "notification_sent_at", now_datetime())
		with self.assertRaises(frappe.ValidationError):
			update_gift_card(card_name, recipient_email="too-late@example.com")

		disable_gift_card(card_name, reason="Voided")
		with self.assertRaises(frappe.ValidationError):
			update_gift_card(card_name, note="Should fail")

	def test_freeze_unfreeze_and_permanent_disable_with_breakage(self):
		from commera.api.admin.gift_cards import (
			credit_gift_card,
			debit_gift_card,
			disable_gift_card,
			freeze_gift_card,
			issue_gift_card,
			unfreeze_gift_card,
		)

		card_name = issue_gift_card(initial_value=600)["gift_card"]["name"]

		frozen = freeze_gift_card(card_name, reason="Fraud check")
		self.assertEqual(frozen["status"], "Frozen")
		self.assertTrue(frozen["frozen_at"])
		self.assertEqual(frozen["status_reason"], "Fraud check")

		with self.assertRaises(frappe.ValidationError):
			debit_gift_card(card_name, amount=50)

		active = unfreeze_gift_card(card_name)
		self.assertEqual(active["status"], "Active")
		self.assertIsNone(active["frozen_at"])

		disabled = disable_gift_card(card_name, reason="Chargeback", recognize_breakage=1)
		self.assertEqual(disabled["status"], "Disabled")
		self.assertTrue(disabled["disabled_at"])
		self.assertEqual(disabled["balance"], 0.0)
		self.assertTrue(disabled["breakage_journal_entry"])
		tx_types = [tx["transaction_type"] for tx in disabled["transactions"]]
		self.assertEqual(tx_types, ["Issue", "Disable", "Unredeemed balance"])

		with self.assertRaises(frappe.ValidationError):
			unfreeze_gift_card(card_name)
		with self.assertRaises(frappe.ValidationError):
			credit_gift_card(card_name, amount=10)
		with self.assertRaises(frappe.ValidationError):
			debit_gift_card(card_name, amount=10)

	def test_daily_expiry_job_expires_overdue_active_and_frozen_cards(self):
		from frappe.utils.data import add_days, getdate, today

		from commera import hooks
		from commera.api.admin.gift_cards import freeze_gift_card, get_gift_card, issue_gift_card
		from commera.gift_cards.ledger import expire_overdue_gift_cards

		self.assertIn(
			"commera.gift_cards.ledger.expire_overdue_gift_cards",
			hooks.scheduler_events["daily"],
		)

		overdue_active = issue_gift_card(initial_value=100, post_gl=0)["gift_card"]["name"]
		overdue_frozen = issue_gift_card(initial_value=150, post_gl=0)["gift_card"]["name"]
		freeze_gift_card(overdue_frozen, reason="Hold")
		future_active = issue_gift_card(
			initial_value=200, expires_on=str(add_days(getdate(today()), 30)), post_gl=0
		)["gift_card"]["name"]

		yesterday = add_days(getdate(today()), -1)
		frappe.db.set_value("Commera Gift Card", overdue_active, "expires_on", yesterday)
		frappe.db.set_value("Commera Gift Card", overdue_frozen, "expires_on", yesterday)

		expired_names = expire_overdue_gift_cards()

		self.assertIn(overdue_active, expired_names)
		self.assertIn(overdue_frozen, expired_names)
		self.assertNotIn(future_active, expired_names)

		active_detail = get_gift_card(overdue_active)
		self.assertEqual(active_detail["status"], "Expired")
		self.assertEqual(active_detail["transactions"][-1]["transaction_type"], "Expire")
		self.assertEqual(get_gift_card(overdue_frozen)["status"], "Expired")
		self.assertEqual(get_gift_card(future_active)["status"], "Active")


class TestGiftCardRowLocks(IntegrationTestCase):
	"""Commits its cards, because another connection has to change them under this transaction."""

	def make_committed_card(self, value: float) -> str:
		from commera.gift_cards import ledger

		card_name = ledger.issue(value, post_gl=0)["gift_card"]["name"]
		self.addCleanup(self.delete_committed_card, card_name)
		return card_name

	def delete_committed_card(self, card_name: str):
		frappe.db.rollback()
		events = frappe.get_all("Commera Event", {"reference_name": card_name}, pluck="name")
		if events:
			frappe.db.delete("Commera Event Delivery", {"parent": ("in", events)})
			frappe.db.delete("Commera Event", {"name": ("in", events)})
		frappe.db.delete("Commera Gift Card Transaction", {"gift_card": card_name})
		frappe.db.delete("Commera Gift Card", {"name": card_name})
		frappe.db.commit()  # nosemgrep: frappe-manual-commit

	def test_a_locked_card_shows_the_balance_committed_while_this_request_ran(self):
		from frappe.utils.data import now

		from commera.api.admin.gift_cards import debit_gift_card
		from commera.gift_cards import ledger
		from commera.tests.test_server_cart import commit_on_other_connection

		debited = self.make_committed_card(100)
		reserved = self.make_committed_card(100)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		if frappe.db.db_type == "mariadb":
			setting = frappe.db.sql("SHOW SESSION VARIABLES LIKE 'innodb_snapshot_isolation'")
			if setting and setting[0][1] == "OFF":
				frappe.db.sql("SET SESSION innodb_snapshot_isolation = ON")
				self.addCleanup(frappe.db.sql, "SET SESSION innodb_snapshot_isolation = OFF")

		# This read fixes the snapshot that a plain read would keep returning.
		self.assertEqual(frappe.db.get_value("Commera Gift Card", debited, "balance"), 100)
		for card_name in (debited, reserved):
			commit_on_other_connection(
				"UPDATE `tabCommera Gift Card` SET balance = 60, modified = %s WHERE name = %s",
				now(),
				card_name,
			)

		# PostgreSQL refuses to lock a row changed after the snapshot, so this passes only with a retry.
		self.assertEqual(debit_gift_card(debited, 10, post_gl=0)["gift_card"]["balance"], 50)
		with self.assertRaisesRegex(frappe.ValidationError, "exceeds the available balance"):
			ledger.debit(debited, 55, post_gl=0)

		with self.assertRaisesRegex(frappe.ValidationError, "sufficient available balance"):
			ledger.adjust_reservations({reserved: 80})
		states = ledger.adjust_reservations({reserved: 25})
		self.assertEqual((states[reserved].balance, states[reserved].reserved_amount), (60, 25))

	def test_cards_without_an_expiry_sort_as_the_earliest(self):
		from frappe.utils.data import add_days, today

		from commera.gift_cards import ledger
		from commera.gift_cards.queries import list_gift_cards

		email = f"zz-{frappe.generate_hash(length=8)}@example.com"
		later, never, sooner = (
			ledger.issue(10, expires_on=expires_on, purchaser_email=email, post_gl=0)["gift_card"]["name"]
			for expires_on in (add_days(today(), 20), None, add_days(today(), 10))
		)
		for sort_order, expected in (("asc", [never, sooner, later]), ("desc", [later, sooner, never])):
			with self.subTest(sort_order=sort_order):
				listing = list_gift_cards(search=email, sort_by="expires_on", sort_order=sort_order)
				self.assertEqual([card["name"] for card in listing["gift_cards"]], expected)

	def test_locking_a_missing_card_keeps_its_clear_error(self):
		from commera.gift_cards import ledger

		for missing in ("ZZ-NO-SUCH-CARD", ""):
			with (
				self.subTest(missing=missing),
				self.assertRaisesRegex(frappe.DoesNotExistError, "Gift card .* not found"),
			):
				ledger.lock_card(missing)


class TestGiftCardAccountingReconciliationAndAccess(IntegrationTestCase):
	def setUp(self):
		from commera.api.admin.gift_cards import save_gift_card_settings

		save_gift_card_settings(enabled=1, post_gl_on_manual_issue=1, default_expiry_policy="Never")

	def test_erpnext_gl_reconciles_with_active_balances_across_full_lifecycle(self):
		from frappe.utils.data import flt

		from commera.api.admin.gift_cards import (
			credit_gift_card,
			debit_gift_card,
			disable_gift_card,
			get_gift_cards,
			issue_gift_card,
		)
		from commera.gift_cards import ledger
		from commera.gift_cards.accounting import (
			GIFT_CARD_PAYMENT_MODE,
			get_gift_card_liability_gl_balance,
			post_gift_card_payment_entry,
		)
		from commera.orders.refunds import submit_refund_payment_entry
		from commera.platform.compat import make_sales_invoice
		from commera.tests.test_admin_orders import COMPANY, make_test_sales_order

		settings = frappe.get_doc("Commera Gift Card Settings")
		baseline_gl = get_gift_card_liability_gl_balance(COMPANY, settings.liability_account)
		baseline_summary = get_gift_cards()["summary"]

		# 1. Manual issue +1000.25 -> Cr Gift Card Liability 1000.25
		card_one = issue_gift_card(initial_value=1000.25, note="Manual GL issue")["gift_card"]["name"]
		# 2. Manual credit +199.75 -> Cr Gift Card Liability 199.75 (balance 1200.00)
		credit_gift_card(card_one, amount=199.75, note="Goodwill credit")
		# 3. Manual debit -50.00 -> Dr Gift Card Liability 50.00 (balance 1150.00)
		debit_gift_card(card_one, amount=50.00, note="Manual correction")

		# 4. Redemption -200.50 via Payment Entry (Receive) against real Sales Invoice (total 300.00)
		sales_order = make_test_sales_order()
		sales_invoice = make_sales_invoice(sales_order.name, ignore_permissions=True)
		sales_invoice.flags.ignore_permissions = True
		sales_invoice.insert()
		sales_invoice.submit()

		receive_pe = post_gift_card_payment_entry(
			sales_invoice,
			200.50,
			payment_type="Receive",
			reference_no=f"GC-REDEEM-{card_one}",
		)
		self.assertEqual(receive_pe.docstatus, 1)
		self.assertEqual(receive_pe.mode_of_payment, GIFT_CARD_PAYMENT_MODE)
		self.assertEqual(receive_pe.paid_to, settings.liability_account)
		self.assertAlmostEqual(
			flt(frappe.db.get_value("Sales Invoice", sales_invoice.name, "outstanding_amount"), 2),
			99.50,
		)
		ledger.debit(
			card_one,
			200.50,
			transaction_type="Redeem",
			reference_doctype="Sales Invoice",
			reference_name=sales_invoice.name,
			payment_entry=receive_pe.name,
			post_gl=0,
			note="Order redemption",
		)

		# 5. Refund +75.25 via unified Pay Payment Entry back to Gift Card Liability (balance 1024.75)
		with self.assertRaises(frappe.ValidationError):
			post_gift_card_payment_entry(sales_invoice, 75.25, payment_type="Pay")
		pay_pe_name = submit_refund_payment_entry(
			sales_order.name,
			receive_pe,
			75.25,
			mode_of_payment=GIFT_CARD_PAYMENT_MODE,
			paid_from=settings.liability_account,
			emit_telemetry=False,
		)
		pay_pe = frappe.get_doc("Payment Entry", pay_pe_name)
		self.assertEqual(pay_pe.docstatus, 1)
		self.assertEqual(pay_pe.mode_of_payment, GIFT_CARD_PAYMENT_MODE)
		self.assertEqual(pay_pe.paid_from, settings.liability_account)
		ledger.credit(
			card_one,
			75.25,
			transaction_type="Refund",
			reference_doctype="Sales Invoice",
			reference_name=sales_invoice.name,
			payment_entry=pay_pe.name,
			post_gl=0,
			note="Partial order refund",
		)

		# 6. Second card issued +400.00 then permanently disabled with breakage recognition (balance 0.00)
		card_two = issue_gift_card(initial_value=400.00, note="Will break")["gift_card"]["name"]
		disable_gift_card(card_two, reason="Breakage closed", recognize_breakage=1)

		gl_delta = flt(
			get_gift_card_liability_gl_balance(COMPANY, settings.liability_account) - baseline_gl, 2
		)
		listing = get_gift_cards()
		self.assertEqual(gl_delta, 1024.75)
		summary = listing["summary"]
		self.assertEqual(
			flt(summary["outstanding_liability"] - baseline_summary["outstanding_liability"], 2), 1024.75
		)
		self.assertEqual(flt(summary["redeemed_30d"] - baseline_summary["redeemed_30d"], 2), 200.50)

	def test_issue_gift_card_is_idempotent_by_key(self):
		from commera.api.admin.gift_cards import issue_gift_card

		first = issue_gift_card(initial_value=150, idempotency_key="issue-idem-1", post_gl=0)
		replay = issue_gift_card(initial_value=150, idempotency_key="issue-idem-1", post_gl=0)

		self.assertEqual(first["gift_card"]["name"], replay["gift_card"]["name"])
		self.assertIsNone(replay["code"])

		with self.assertRaises(frappe.ValidationError):
			issue_gift_card(initial_value=200, idempotency_key="issue-idem-1", post_gl=0)

	def test_admin_api_enforces_commera_admin_permissions_and_read_only_decorators(self):
		from commera.api.admin import gift_cards as api

		for read_endpoint in (api.get_gift_card_settings, api.get_gift_cards, api.get_gift_card):
			self.assertTrue(getattr(read_endpoint, "read_only", False))

		admin_user = make_staff_user(COMMERA_ADMIN)
		basic_staff = make_staff_user(COMMERA_USER)
		shopper = make_website_user()

		with self.set_user(admin_user):
			issued = api.issue_gift_card(initial_value=300, post_gl=0)
			card_name = issued["gift_card"]["name"]
			self.assertEqual(api.get_gift_card(card_name)["name"], card_name)
			self.assertGreaterEqual(api.get_gift_cards()["total"], 1)
			self.assertEqual(
				api.update_gift_card(card_name, note="Updated by admin")["note"], "Updated by admin"
			)
			self.assertEqual(
				api.credit_gift_card(card_name, amount=50, post_gl=0)["gift_card"]["balance"], 350.0
			)
			self.assertEqual(
				api.debit_gift_card(card_name, amount=25, post_gl=0)["gift_card"]["balance"], 325.0
			)
			self.assertEqual(api.freeze_gift_card(card_name, reason="Review")["status"], "Frozen")
			self.assertEqual(api.unfreeze_gift_card(card_name)["status"], "Active")
			self.assertEqual(api.disable_gift_card(card_name, reason="Done")["status"], "Disabled")

		calls = (
			lambda: api.get_gift_card_settings(),
			lambda: api.save_gift_card_settings(enabled=1),
			lambda: api.get_gift_cards(),
			lambda: api.get_gift_card(card_name),
			lambda: api.issue_gift_card(initial_value=100),
			lambda: api.update_gift_card(card_name, note="Denied"),
			lambda: api.credit_gift_card(card_name, amount=10),
			lambda: api.debit_gift_card(card_name, amount=10),
			lambda: api.freeze_gift_card(card_name),
			lambda: api.unfreeze_gift_card(card_name),
			lambda: api.disable_gift_card(card_name),
		)
		for unauthorized_user in (basic_staff, shopper):
			with self.set_user(unauthorized_user):
				for call in calls:
					with self.assertRaises(frappe.PermissionError):
						call()

	def test_switching_expiry_policy_from_never_to_after_duration_seeds_default_value(self):
		from commera.api.admin.gift_cards import save_gift_card_settings

		save_gift_card_settings(default_expiry_policy="Never", default_expiry_value=0, default_expiry_unit="")
		saved = save_gift_card_settings(default_expiry_policy="After Duration")
		self.assertEqual(saved["default_expiry_policy"], "After Duration")
		self.assertEqual(saved["default_expiry_value"], 1)
		self.assertEqual(saved["default_expiry_unit"], "Years")

		with self.assertRaises(frappe.ValidationError):
			save_gift_card_settings(default_expiry_policy="After Duration", default_expiry_value=0)

	def test_manual_scheduled_issue_and_send_on_edits_recompute_scheduled_send_at_and_cron_delivery(self):
		from datetime import timedelta
		from unittest.mock import patch

		from frappe.utils.data import add_days, get_datetime, getdate, today

		from commera.api.admin.gift_cards import get_gift_card, issue_gift_card, update_gift_card
		from commera.emails.notifications import seed_customer_emails
		from commera.gift_cards.ledger import activate_scheduled_gift_cards
		from commera.gift_cards.recipient import compute_scheduled_send_at_utc

		first_date = add_days(getdate(today()), 4)
		second_date = add_days(getdate(today()), 8)

		issued = issue_gift_card(
			initial_value=250,
			post_gl=0,
			send_to_recipient=1,
			recipient_name="Nadia",
			recipient_email="nadia@example.com",
			send_on=str(first_date),
			recipient_timezone_offset=-330,
		)
		card_name = issued["gift_card"]["name"]
		self.assertEqual(issued["gift_card"]["status"], "Scheduled")
		self.assertEqual(
			get_datetime(issued["gift_card"]["scheduled_send_at"]),
			compute_scheduled_send_at_utc(first_date, -330),
		)

		# Editing send_on recomputes scheduled_send_at cleanly.
		updated = update_gift_card(card_name, send_on=str(second_date), recipient_timezone_offset=-180)
		self.assertEqual(updated["status"], "Scheduled")
		self.assertEqual(
			get_datetime(updated["scheduled_send_at"]),
			compute_scheduled_send_at_utc(second_date, -180),
		)

		# Clearing send_on transitions Scheduled -> Active and clears scheduled_send_at.
		cleared = update_gift_card(card_name, send_on="")
		self.assertEqual(cleared["status"], "Active")
		self.assertIsNone(cleared["scheduled_send_at"])

		# Cron activates due manually-scheduled card; failed email does NOT lock notification_sent_at.
		cron_card = issue_gift_card(
			initial_value=150,
			post_gl=0,
			send_to_recipient=1,
			recipient_email="cron-fail@example.com",
			send_on=str(first_date),
			recipient_timezone_offset=0,
		)["gift_card"]["name"]
		due_at = compute_scheduled_send_at_utc(first_date, 0) + timedelta(minutes=5)
		with patch("commera.gift_cards.emails.deliver_card_code", return_value=False):
			activated = activate_scheduled_gift_cards(as_of=due_at)
		self.assertIn(cron_card, activated)
		after_fail = get_gift_card(cron_card)
		self.assertEqual(after_fail["status"], "Active")
		self.assertIsNone(after_fail["notification_sent_at"])

		# When email succeeds, notification_sent_at is stamped.
		self.addCleanup(setattr, frappe.flags, "mute_emails", frappe.flags.mute_emails)
		frappe.flags.mute_emails = True
		seed_customer_emails()
		cron_ok_card = issue_gift_card(
			initial_value=150,
			post_gl=0,
			send_to_recipient=1,
			recipient_email="cron-ok@example.com",
			send_on=str(first_date),
			recipient_timezone_offset=0,
		)["gift_card"]["name"]
		activated_ok = activate_scheduled_gift_cards(as_of=due_at)
		self.assertIn(cron_ok_card, activated_ok)
		self.assertTrue(get_gift_card(cron_ok_card)["notification_sent_at"])

	def test_overdue_active_card_blocks_credit_and_debit_before_expiry_cron_runs(self):
		from frappe.utils.data import add_days, getdate, today

		from commera.api.admin.gift_cards import credit_gift_card, debit_gift_card, issue_gift_card
		from commera.gift_cards import ledger

		card_name = issue_gift_card(initial_value=200, post_gl=0)["gift_card"]["name"]
		frappe.db.set_value("Commera Gift Card", card_name, "expires_on", add_days(getdate(today()), -1))

		with self.assertRaisesRegex(frappe.ValidationError, "Expired gift cards cannot be credited."):
			credit_gift_card(card_name, amount=50, post_gl=0)
		# A refund is no exception: the shopper could never spend it.
		with self.assertRaisesRegex(frappe.ValidationError, "Expired gift cards cannot be credited."):
			ledger.credit(card_name, 50, transaction_type="Refund", post_gl=0)
		with self.assertRaisesRegex(frappe.ValidationError, "Expired gift cards cannot be debited."):
			debit_gift_card(card_name, amount=50, post_gl=0)

	def test_search_matches_customer_email_id_and_customer_filter_returns_full_active_balance(self):
		from commera.api.admin.gift_cards import get_gift_cards, issue_gift_card
		from commera.tests.test_admin_customers import make_customer

		unique_email = f"lookup-{frappe.generate_hash(length=6)}@example.com"
		customer = make_customer()
		frappe.db.set_value("Customer", customer, "email_id", unique_email)

		for _index in range(12):
			issue_gift_card(initial_value=25.0, customer=customer, post_gl=0)

		search_result = get_gift_cards(search=unique_email)
		self.assertEqual(search_result["total"], 12)

		paged_customer = get_gift_cards(customer=customer, page_length=10)
		self.assertEqual(len(paged_customer["gift_cards"]), 10)
		self.assertEqual(paged_customer["total"], 12)
		self.assertEqual(len(paged_customer["customer_active_balances"]), 1)
		self.assertEqual(paged_customer["customer_active_balances"][0]["amount"], 300.0)

	def test_gift_card_performance_indexes_exist(self):
		expected = {
			"Commera Gift Card Transaction": (
				"idx_cgct_ref_type",
				"idx_cgct_payment_entry",
				"idx_cgct_type_processed",
			),
			"Commera Gift Card": ("idx_cgc_purchaser_email",),
		}
		for doctype, index_names in expected.items():
			for index_name in index_names:
				self.assertTrue(
					frappe.db.has_index(f"tab{doctype}", index_name),
					f"Missing index {index_name} on {doctype}",
				)

	def test_single_writer_seams_for_gift_card_ledger_emails_and_refunds(self):
		"""Only ledger.py mutates card financial/status state; only emails.py mutates delivery state."""
		import ast
		from pathlib import Path

		app_root = Path(__file__).resolve().parents[1]
		ledger_fields = {
			"balance",
			"reserved_amount",
			"status",
			"frozen_at",
			"disabled_at",
			"breakage_journal_entry",
		}
		email_fields = {
			"notification_sent_at",
			"notification_delivered_at",
			"notification_delivery_state",
		}

		for path in sorted(app_root.rglob("*.py")):
			rel = path.relative_to(app_root).as_posix()
			if rel.startswith(("tests/", "patches/")) or "/tests/" in rel:
				continue
			tree = ast.parse(path.read_text(encoding="utf-8"), filename=rel)

			if rel == "gift_cards/refunds.py":
				for node in ast.walk(tree):
					if isinstance(node, ast.ImportFrom) and node.module:
						self.assertFalse(
							node.module.startswith(
								("commera.orders", "commera.api", "commera.www", "commera.platform.telemetry")
							),
							f"gift_cards/refunds.py must not import upward module {node.module}",
						)

			for node in ast.walk(tree):
				if not isinstance(node, ast.Call):
					continue
				fn = ast.unparse(node.func)
				if fn == "frappe.get_doc" and node.args and isinstance(node.args[0], ast.Dict):
					keys = {
						k.value: v.value
						for k, v in zip(node.args[0].keys, node.args[0].values, strict=True)
						if isinstance(k, ast.Constant) and isinstance(v, ast.Constant)
					}
					if keys.get("doctype") in ("Commera Gift Card", "Commera Gift Card Transaction"):
						self.assertEqual(
							rel,
							"gift_cards/ledger.py",
							f"{rel}:{node.lineno} inserts {keys['doctype']} outside gift_cards/ledger.py",
						)

				if fn == "frappe.db.set_value" and len(node.args) >= 3:
					dt = node.args[0]
					if isinstance(dt, ast.Constant) and dt.value == "Commera Gift Card":
						written = set()
						third = node.args[2]
						if isinstance(third, ast.Constant) and isinstance(third.value, str):
							written.add(third.value)
						elif isinstance(third, ast.Dict):
							for k in third.keys:
								if isinstance(k, ast.Constant) and isinstance(k.value, str):
									written.add(k.value)
						if written & ledger_fields:
							self.assertEqual(
								rel,
								"gift_cards/ledger.py",
								f"{rel}:{node.lineno} writes ledger fields {written & ledger_fields}",
							)
						if written & email_fields:
							self.assertEqual(
								rel,
								"gift_cards/emails.py",
								f"{rel}:{node.lineno} writes email fields {written & email_fields}",
							)
