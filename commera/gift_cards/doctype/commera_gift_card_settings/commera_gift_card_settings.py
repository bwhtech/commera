# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils.data import cint, flt

from commera.gift_cards.accounting import ensure_gift_card_accounting
from commera.gift_cards.settings import validate_configured_account
from commera.platform.store_config import get_store_company

EXPIRY_POLICIES = ("Never", "After Duration")
EXPIRY_UNITS = ("Days", "Months", "Years")


class CommeraGiftCardSettings(Document):
	def validate(self):
		self.validate_policies()
		company = get_store_company()
		self.validate_accounting_links(company)
		if cint(self.enabled):
			defaults = ensure_gift_card_accounting(company, liability_account=self.liability_account or None)
			for field in (
				"liability_account",
				"promotional_expense_account",
				"breakage_income_account",
				"tax_exempt_item_tax_template",
			):
				if not self.get(field) and defaults.get(field):
					self.set(field, defaults[field])

	def validate_policies(self):
		if self.default_expiry_policy and self.default_expiry_policy not in EXPIRY_POLICIES:
			frappe.throw(_("Invalid default expiry policy: {0}.").format(self.default_expiry_policy))
		if self.default_expiry_policy == "After Duration":
			if cint(self.default_expiry_value) <= 0:
				frappe.throw(_("Default expiry duration must be greater than zero."))
			if self.default_expiry_unit not in EXPIRY_UNITS:
				frappe.throw(_("Invalid default expiry unit: {0}.").format(self.default_expiry_unit))
		if flt(self.max_issue_amount) < 0:
			frappe.throw(_("Maximum issue amount cannot be negative."))
		if cint(self.max_cards_per_order) < 1:
			frappe.throw(_("Maximum gift cards per order must be at least 1."))

	def validate_accounting_links(self, company: str | None):
		if not company:
			return
		validate_configured_account(self.liability_account, company, "Liability", require_empty_type=True)
		validate_configured_account(self.promotional_expense_account, company, "Expense")
		validate_configured_account(self.breakage_income_account, company, "Income")
		if self.tax_exempt_item_tax_template:
			template_company = frappe.db.get_value(
				"Item Tax Template", self.tax_exempt_item_tax_template, "company"
			)
			if template_company != company:
				frappe.throw(
					_("Tax-exempt item tax template {0} must belong to {1}.").format(
						self.tax_exempt_item_tax_template, company
					)
				)
