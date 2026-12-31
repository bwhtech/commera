# Copyright (c) 2026, company@bwhstudios.com and Contributors
# See license.txt

import frappe
from erpnext.accounts.doctype.account.account import merge_account

from commera.gift_cards.accounting import (
	SETTINGS_DOCTYPE,
	TAX_EXEMPT_TEMPLATE_TITLE,
	ensure_gift_card_accounting_if_enabled,
	ensure_tax_exempt_item_template,
)
from commera.gift_cards.products import create_gift_card_product
from commera.taxes import service
from commera.tests.test_market_taxes import make_tax_account
from commera.tests.test_taxes import StoreRateTestCase

ITEM_TEMPLATE = "Item Tax Template"


class TestGiftCardTaxExemption(StoreRateTestCase):
	def setUp(self):
		super().setUp()
		self.addCleanup(frappe.clear_document_cache, SETTINGS_DOCTYPE, SETTINGS_DOCTYPE)
		self.set_own_template(None)

	def set_own_template(self, template):
		frappe.db.set_single_value(SETTINGS_DOCTYPE, "tax_exempt_item_tax_template", template)
		frappe.clear_document_cache(SETTINGS_DOCTYPE, SETTINGS_DOCTYPE)

	def make_gift_card(self) -> str:
		product = create_gift_card_product(
			title=f"ZZ Tax Card {frappe.generate_hash(length=6)}", denominations=[1000], publish=1
		)
		return product["variants"][0]["item_code"]

	def charge_store_rate(self, account: str, rate: int = 18, price_basis: str = ""):
		self.account = account
		template = self.make_template(rate)
		service.save_tax_settings({"default_tax_template": template, "prices_include_tax": price_basis})

	def get_rates(self, template: str) -> dict:
		rows = frappe.get_all("Item Tax Template Detail", {"parent": template}, ["tax_type", "tax_rate"])
		return {row.tax_type: row.tax_rate for row in rows}

	def make_company(self) -> str:
		company = frappe.get_doc(
			{
				"doctype": "Company",
				"company_name": f"ZZ Tax Company {frappe.generate_hash(length=6)}",
				"abbr": frappe.generate_hash(length=5).upper(),
				"default_currency": self.store_currency,
				"country": frappe.get_cached_value("Company", self.company, "country"),
				"chart_of_accounts": "Standard",
			}
		)
		return company.insert(ignore_permissions=True).name

	def test_a_later_tax_account_taxes_the_product_and_not_the_gift_card(self):
		gift_card = self.make_gift_card()
		self.charge_store_rate(make_tax_account(self.company))

		quotation = self.quote_in_primary_market(gift_card, self.primary_item)

		self.assertEqual((quotation.net_total, quotation.total_taxes_and_charges), (1080, 14.4))

	def test_the_same_holds_when_prices_include_tax(self):
		gift_card = self.make_gift_card()
		self.charge_store_rate(make_tax_account(self.company), price_basis="Yes")

		quotation = self.quote_in_primary_market(gift_card, self.primary_item)

		self.assertEqual((quotation.grand_total, quotation.total_taxes_and_charges), (1080, 12.2))

	def test_only_a_usable_tax_account_is_covered(self):
		template = ensure_tax_exempt_item_template(self.company)
		account = frappe.get_doc("Account", make_tax_account(self.company))
		self.assertEqual(self.get_rates(template)[account.name], 0)

		for field, value in (("disabled", 1), ("is_group", 1), ("account_type", "Chargeable")):
			with self.subTest(field=field):
				other = frappe.copy_doc(account)
				other.account_name = f"ZZ {field} {frappe.generate_hash(length=6)}"
				other.set(field, value)
				other.insert(ignore_permissions=True)
				self.assertNotIn(other.name, self.get_rates(template))

				frappe.get_cached_doc("Account", other.name)
				other.set(field, account.get(field))
				other.save(ignore_permissions=True)
				self.assertEqual(self.get_rates(template)[other.name], 0)

	def test_migrate_covers_an_account_made_before_this_update(self):
		template = ensure_tax_exempt_item_template(self.company)
		account = make_tax_account(self.company)
		frappe.db.delete("Item Tax Template Detail", {"parent": template, "tax_type": account})
		frappe.clear_document_cache(ITEM_TEMPLATE, template)
		self.set_single(SETTINGS_DOCTYPE, "enabled", 1)

		for _run in range(2):
			ensure_gift_card_accounting_if_enabled()
			filters = {"parent": template, "tax_type": account, "tax_rate": 0}
			self.assertEqual(frappe.db.count("Item Tax Template Detail", filters), 1)

	def test_saving_the_account_again_adds_no_second_row(self):
		template = ensure_tax_exempt_item_template(self.company)
		account = frappe.get_doc("Account", make_tax_account(self.company))
		rows = frappe.db.count("Item Tax Template Detail", {"parent": template})

		account.save(ignore_permissions=True)

		self.assertEqual(frappe.db.count("Item Tax Template Detail", {"parent": template}), rows)

	def test_merged_tax_accounts_do_not_block_the_next_one(self):
		template = ensure_tax_exempt_item_template(self.company)
		old, new = make_tax_account(self.company), make_tax_account(self.company)
		merge_account(old, new)

		self.assertIn(new, self.get_rates(template))
		self.assertNotIn(old, self.get_rates(template))
		self.assertIn(make_tax_account(self.company), self.get_rates(template))

	def test_the_owners_own_template_is_left_alone(self):
		own = self.make_item_tax_template(0)
		self.set_own_template(own)
		rates = self.get_rates(own)
		commera_template = ensure_tax_exempt_item_template(self.company)
		self.set_item_rate(self.primary_item, own)
		account = make_tax_account(self.company)

		self.assertEqual(self.get_rates(own), rates)
		self.assertIn(account, self.get_rates(commera_template))
		# A product sharing that template still pays the new tax.
		self.charge_store_rate(account)
		self.assertEqual(self.quote_in_primary_market().total_taxes_and_charges, 14.4)

	def test_each_company_covers_its_own_accounts(self):
		other_company = self.make_company()
		templates = {
			company: ensure_tax_exempt_item_template(company) for company in (self.company, other_company)
		}
		store_rates = self.get_rates(templates[self.company])
		account = make_tax_account(other_company)

		self.assertIn(account, self.get_rates(templates[other_company]))
		self.assertEqual(self.get_rates(templates[self.company]), store_rates)

	def test_a_store_without_gift_cards_gets_no_template(self):
		company = self.make_company()
		make_tax_account(company)

		self.assertFalse(
			frappe.db.exists(ITEM_TEMPLATE, {"company": company, "title": TAX_EXEMPT_TEMPLATE_TITLE})
		)
