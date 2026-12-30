# Copyright (c) 2026, company@bwhstudios.com and Contributors
# See license.txt

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from commera.gift_cards import ledger
from commera.patches import rename_gift_card_select_values


class TestRenameGiftCardSelectValues(IntegrationTestCase):
	def setUp(self):
		self.addCleanup(frappe.db.rollback)

	def test_renames_legacy_bulk_import_and_breakage_values_idempotently(self):
		legacy = ledger.issue(100.0, post_gl=0)["gift_card"]
		untouched = ledger.issue(50.0, post_gl=0)["gift_card"]
		breakage_tx = ledger._append_transaction(
			legacy["name"],
			legacy["currency"],
			transaction_type="Unredeemed balance",
			amount=-100.0,
			balance_after=0.0,
		)
		issue_tx_name = legacy["transactions"][0]["name"]

		card_table = frappe.qb.DocType("Commera Gift Card")
		tx_table = frappe.qb.DocType("Commera Gift Card Transaction")
		frappe.qb.update(card_table).set(card_table.source, "Bulk Import").where(
			card_table.name == legacy["name"]
		).run()
		frappe.qb.update(tx_table).set(tx_table.transaction_type, "Breakage").where(
			tx_table.name == breakage_tx.name
		).run()

		rename_gift_card_select_values.execute()

		self.assertEqual(frappe.db.get_value("Commera Gift Card", legacy["name"], "source"), "Bulk import")
		self.assertEqual(frappe.db.get_value("Commera Gift Card", untouched["name"], "source"), "Manual")
		self.assertEqual(
			frappe.db.get_value("Commera Gift Card Transaction", breakage_tx.name, "transaction_type"),
			"Unredeemed balance",
		)
		self.assertEqual(
			frappe.db.get_value("Commera Gift Card Transaction", issue_tx_name, "transaction_type"),
			"Issue",
		)

		# Running the patch a second time leaves already-migrated rows unchanged.
		rename_gift_card_select_values.execute()

		self.assertEqual(frappe.db.get_value("Commera Gift Card", legacy["name"], "source"), "Bulk import")
		self.assertEqual(
			frappe.db.get_value("Commera Gift Card Transaction", breakage_tx.name, "transaction_type"),
			"Unredeemed balance",
		)

	def test_skips_missing_gift_card_tables(self):
		with patch.object(frappe.db, "table_exists", return_value=False):
			rename_gift_card_select_values.execute()
