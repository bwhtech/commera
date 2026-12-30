# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import frappe


def execute():
	"""Rename legacy gift card Select values to match updated DocType options."""
	if frappe.db.table_exists("Commera Gift Card") and frappe.db.has_column("Commera Gift Card", "source"):
		card = frappe.qb.DocType("Commera Gift Card")
		frappe.qb.update(card).set(card.source, "Bulk import").where(card.source == "Bulk Import").run()

	if frappe.db.table_exists("Commera Gift Card Transaction") and frappe.db.has_column(
		"Commera Gift Card Transaction", "transaction_type"
	):
		transaction = frappe.qb.DocType("Commera Gift Card Transaction")
		(
			frappe.qb.update(transaction)
			.set(transaction.transaction_type, "Unredeemed balance")
			.where(transaction.transaction_type == "Breakage")
			.run()
		)
