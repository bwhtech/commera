# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

"""Allow ERPNext Mode of Payment 'Gift Card' to map to a Current Liabilities account."""

import frappe
from frappe import _

from commera.gift_cards.accounting import GIFT_CARD_PAYMENT_MODE


class GiftCardModeOfPayment:
	def validate_accounts(self):
		# ERPNext restricts Mode of Payment accounts to Bank/Cash/Receivable; gift card redemption
		# settles against a Current Liabilities account with empty account_type.
		if self.mode_of_payment != GIFT_CARD_PAYMENT_MODE or self.type != "General":
			return super().validate_accounts()

		for entry in self.accounts:
			account = frappe.get_cached_value(
				"Account",
				entry.default_account,
				["company", "is_group", "root_type", "account_type", "disabled"],
				as_dict=True,
			)
			if not account or account.company != entry.company:
				frappe.throw(
					_("Account {0} does not match with Company {1} in Mode of Account: {2}").format(
						entry.default_account, entry.company, self.name
					)
				)
			is_liability = account.root_type == "Liability" and not (account.account_type or "").strip()
			if account.is_group or (
				not is_liability and account.account_type not in ("Bank", "Cash", "Receivable")
			):
				frappe.throw(
					_(
						"Row {0}: Account {1} must be an active ledger Liability account with an empty "
						"account type, or of type Bank, Cash, or Receivable."
					).format(entry.idx, frappe.bold(entry.default_account))
				)
			if account.disabled:
				frappe.throw(
					_("Row {0}: Account {1} is disabled.").format(
						entry.idx, frappe.bold(entry.default_account)
					)
				)
