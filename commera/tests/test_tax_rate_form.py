# Copyright (c) 2027, company@bwhstudios.com and Contributors
# See license.txt

import frappe
from erpnext.setup.setup_wizard.operations.taxes_setup import get_or_create_account
from frappe.utils import flt

from commera.api.admin.settings import save_tab_settings
from commera.api.admin.taxes import add_tax_rate, get_tax_settings, save_tax_settings
from commera.gift_cards.accounting import ensure_tax_exempt_item_template
from commera.gift_cards.products import create_gift_card_product
from commera.sdk import cart as cart_sdk
from commera.taxes.rates import TAX_ACCOUNT_NAME
from commera.taxes.service import ITEM_TEMPLATE, SALES_TEMPLATE
from commera.tests.test_gift_cards_checkout_refunds import GiftCardCheckoutBase
from commera.tests.test_order_access import make_staff_user, make_website_user

SETTINGS = "Commera Settings"
COUNTRY = "United Arab Emirates"


class TaxRateTestCase(GiftCardCheckoutBase):
	def setUp(self):
		self.addCleanup(frappe.db.rollback)
		super().setUp()
		self.set_country(self.company, COUNTRY)
		self.abbr = frappe.get_cached_value("Company", self.company, "abbr")
		for doctype in ("Tax Rule", "Commera Market"):
			frappe.db.delete(doctype)
		self.set_settings(
			tax_account=None,
			taxes_enabled=0,
			default_tax_template=None,
			default_item_tax_template=None,
			prices_include_tax="",
			cod_charge=0,
		)

	def set_country(self, company: str, country: str):
		self.addCleanup(frappe.clear_document_cache, "Company", company)
		frappe.db.set_value("Company", company, "country", country)
		frappe.clear_document_cache("Company", company)

	def set_settings(self, **values):
		frappe.db.set_single_value(SETTINGS, values)
		frappe.clear_document_cache(SETTINGS, SETTINGS)

	def add_rate(self, rate, title: str | None = None) -> str:
		title = title or f"ZZ VAT {rate} {frappe.generate_hash(length=5)}"
		add_tax_rate(title, rate)
		return f"{title} - {self.abbr}"

	def make_product(self, price: float, tax_template: str | None = None) -> str:
		item = self.list_item(self.create_item(sale_rate=price))
		if tax_template:
			item_doc = frappe.get_doc("Item", item)
			item_doc.append("taxes", {"item_tax_template": tax_template})
			item_doc.save(ignore_permissions=True)
		return item

	def order(self, *items: str, discount: float = 0):
		code = self.make_order_discount(discount) if discount else None
		shopper = self.create_shopper()
		frappe.set_user(shopper)
		for item in items[1:]:
			cart_sdk.add_lines([{"item_code": item, "qty": 1}])
		if code:
			cart_sdk.apply_code(code)
		frappe.set_user("Administrator")
		order, request = self.place_split_order(shopper=shopper, item_code=items[0])
		self.assertEqual(order.docstatus, 1)
		self.assertEqual(flt(request.amount, 2), flt(order.rounded_total or order.grand_total, 2))
		return order

	def get_tax(self, document) -> float:
		return flt(sum(row.tax_amount for row in document.taxes if row.charge_type == "On Net Total"), 2)

	def get_account(self, template: str, doctype: str = SALES_TEMPLATE) -> str:
		child, field = {
			SALES_TEMPLATE: ("Sales Taxes and Charges", "account_head"),
			ITEM_TEMPLATE: ("Item Tax Template Detail", "tax_type"),
		}[doctype]
		return frappe.db.get_value(child, {"parent": template, "parenttype": doctype}, field)


class TestTaxOnOrders(TaxRateTestCase):
	def test_tax_is_added_on_top_and_a_product_rate_wins(self):
		standard, reduced, zero = self.add_rate(18), self.add_rate(5), self.add_rate(0)
		save_tax_settings(default_tax_template=standard)
		items = [
			self.make_product(100),
			self.make_product(200, reduced),
			self.make_product(300, zero),
		]

		order = self.order(*items)

		self.assertEqual((order.net_total, self.get_tax(order), order.grand_total), (600, 28, 628))
		invoice = frappe.get_doc(
			"Sales Invoice", frappe.db.get_value("Sales Invoice Item", {"sales_order": order.name}, "parent")
		)
		self.assertEqual((self.get_tax(invoice), invoice.grand_total), (28, 628))
		booked = frappe.db.get_value(
			"GL Entry", {"voucher_no": invoice.name, "account": self.get_account(standard)}, "credit"
		)
		self.assertEqual(booked, 28)

	def test_tax_inside_the_price_keeps_the_price(self):
		standard, reduced, zero = self.add_rate(18), self.add_rate(5), self.add_rate(0)
		save_tax_settings(default_tax_template=standard, prices_include_tax="Yes")
		items = [
			self.make_product(118),
			self.make_product(105, reduced),
			self.make_product(300, zero),
		]

		order = self.order(*items)

		self.assertEqual((order.net_total, self.get_tax(order), order.grand_total), (500, 23, 523))

	def test_a_zero_store_rate_charges_nothing_and_a_product_rate_still_applies(self):
		zero, reduced = self.add_rate(0), self.add_rate(5)
		save_tax_settings(default_tax_template=zero)

		order = self.order(self.make_product(100), self.make_product(200, reduced))

		self.assertEqual((self.get_tax(order), order.grand_total), (10, 310))

	def test_a_rate_with_decimals_rounds_to_the_currency(self):
		save_tax_settings(default_tax_template=self.add_rate("8.875"))

		order = self.order(self.make_product(33.33), self.make_product(19.99))

		self.assertEqual((self.get_tax(order), flt(order.grand_total, 2)), (4.73, 58.05))

	def test_tax_follows_the_discounted_price(self):
		save_tax_settings(default_tax_template=self.add_rate(10))

		order = self.order(self.make_product(60), self.make_product(40), discount=20)

		self.assertEqual((order.net_total, self.get_tax(order), order.grand_total), (80, 8, 88))

	def test_shipping_is_charged_without_tax(self):
		save_tax_settings(default_tax_template=self.add_rate(10))
		rule = frappe.get_doc(
			{
				"doctype": "Shipping Rule",
				"label": f"ZZ Tax Shipping {frappe.generate_hash(length=6)}",
				"shipping_rule_type": "Selling",
				"calculate_based_on": "Fixed",
				"shipping_amount": 50,
				"company": self.company,
				"account": frappe.db.get_value(
					"Account", {"company": self.company, "root_type": "Expense", "is_group": 0}
				),
				"cost_center": frappe.get_cached_value("Company", self.company, "cost_center"),
			}
		).insert(ignore_permissions=True)
		self.set_settings(shipping_rule=rule.name)

		order = self.order(self.make_product(100))

		self.assertEqual((self.get_tax(order), order.grand_total), (10, 160))

	def test_a_gift_card_stays_untaxed(self):
		for basis, tax, total in (("No", 18, 1118), ("Yes", 15.25, 1100)):
			with self.subTest(prices_include_tax=basis):
				frappe.set_user("Administrator")
				ensure_tax_exempt_item_template(self.company)
				self.set_settings(tax_account=None)
				save_tax_settings(default_tax_template=self.add_rate(18), prices_include_tax=basis)
				product = create_gift_card_product(
					title=f"ZZ Rate Card {frappe.generate_hash(length=6)}", denominations=[1000], publish=1
				)

				order = self.order(self.make_product(100), product["variants"][0]["item_code"])

				self.assertEqual((self.get_tax(order), flt(order.grand_total, 2)), (tax, total))


class TestAddTaxRate(TaxRateTestCase):
	def get_tax_accounts(self, company: str) -> list[str]:
		return frappe.get_all(
			"Account", {"company": company, "account_type": "Tax", "is_group": 0}, pluck="name"
		)

	def make_company(self) -> str:
		company = frappe.get_doc(
			{
				"doctype": "Company",
				"company_name": f"ZZ Rate Company {frappe.generate_hash(length=6)}",
				"abbr": frappe.generate_hash(length=5).upper(),
				"default_currency": self.currency,
				"country": "India",
				"chart_of_accounts": "Standard",
			}
		).insert(ignore_permissions=True)
		self.set_country(company.name, COUNTRY)
		return company.name

	def make_old_rate(self, rate: float, account_name: str, company: str | None = None) -> str:
		company = company or self.company
		account = get_or_create_account(company, {"account_name": account_name, "tax_rate": rate}).name
		title = f"ZZ Old {rate} {frappe.generate_hash(length=5)}"
		for doctype, row in (
			(
				SALES_TEMPLATE,
				{
					"charge_type": "On Net Total",
					"account_head": account,
					"rate": rate,
					"description": title,
					"cost_center": frappe.get_cached_value("Company", company, "cost_center"),
				},
			),
			(ITEM_TEMPLATE, {"tax_type": account, "tax_rate": rate}),
		):
			template = frappe.get_doc(
				{"doctype": doctype, "title": title, "company": company, "taxes": [row]}
			).insert(ignore_permissions=True)
		return template.name

	def test_all_rates_share_one_new_account_and_nothing_is_turned_on(self):
		before = set(self.get_tax_accounts(self.company))

		first, second = self.add_rate(18), self.add_rate(5)

		account = f"{TAX_ACCOUNT_NAME} - {self.abbr}"
		self.assertEqual(set(self.get_tax_accounts(self.company)) - before, {account})
		for template in (first, second):
			self.assertEqual(self.get_account(template), account)
			self.assertEqual(self.get_account(template, ITEM_TEMPLATE), account)
		settings = get_tax_settings()
		self.assertLessEqual({first, second}, {row["value"] for row in settings["tax_rate_options"]})
		self.assertLessEqual({first, second}, {row["value"] for row in settings["item_tax_template_options"]})
		self.assertEqual((settings["default_tax_template"], settings["taxes_enabled"]), ("", False))

	def test_several_old_accounts_and_rates_are_left_as_they_are(self):
		old = [self.make_old_rate(20, "ZZ VAT 20"), self.make_old_rate(7, "ZZ VAT 7")]
		accounts = [self.get_account(template) for template in old]
		documents = [("Account", account) for account in accounts]
		documents += [(doctype, template) for doctype in (SALES_TEMPLATE, ITEM_TEMPLATE) for template in old]
		before = [frappe.get_doc(*document).as_dict() for document in documents]
		save_tax_settings(default_tax_template=old[0])
		product = self.make_product(100)
		charged = self.get_tax(self.order(product))

		self.add_rate(5)

		self.assertEqual([frappe.get_doc(*document).as_dict() for document in documents], before)
		self.assertEqual((charged, self.get_tax(self.order(product))), (20, 20))

	def test_a_new_product_rate_wins_over_an_old_store_rate(self):
		old = self.make_old_rate(20, "ZZ VAT 20")
		self.make_old_rate(7, "ZZ VAT 7")
		save_tax_settings(default_tax_template=old)
		reduced, zero = self.add_rate(5), self.add_rate(0)

		order = self.order(self.make_product(100, reduced), self.make_product(100, zero))

		self.assertEqual(self.get_account(reduced), self.get_account(old))
		self.assertEqual(self.get_tax(order), 5)

	def test_a_later_tax_account_does_not_move_new_rates(self):
		first = self.add_rate(18)
		self.make_old_rate(7, "ZZ VAT 7")

		self.assertEqual(self.get_account(self.add_rate(5)), self.get_account(first))

	def test_a_new_rate_keeps_prices_tax_inclusive_when_the_store_rate_is(self):
		old = self.make_old_rate(20, "ZZ VAT 20")
		frappe.db.set_value("Sales Taxes and Charges", {"parent": old}, "included_in_print_rate", 1)
		save_tax_settings(default_tax_template=old)
		save_tax_settings(default_tax_template=self.add_rate(10))

		order = self.order(self.make_product(110))

		self.assertEqual((self.get_tax(order), order.grand_total), (10, 110))

	def test_rates_use_the_store_company(self):
		other = self.make_company()
		self.add_rate(18)
		self.set_settings(company=other)
		self.company, self.abbr = other, frappe.get_cached_value("Company", other, "abbr")

		template = self.add_rate(18)

		self.assertEqual(frappe.db.get_value(SALES_TEMPLATE, template, "company"), other)
		self.assertEqual(self.get_account(template), f"{TAX_ACCOUNT_NAME} - {self.abbr}")

	def test_bad_rates_and_names_are_refused(self):
		for rate in (-1, 100.01, "abc", "", "nan", "inf"):
			with self.subTest(rate=rate), self.assertRaisesRegex(frappe.ValidationError, "from 0 to 100"):
				add_tax_rate("ZZ Bad Rate", rate)
		with self.assertRaisesRegex(frappe.ValidationError, "Enter a name"):
			add_tax_rate("  ", 5)
		self.add_rate(5, "ZZ Same Name")
		for title in ("ZZ Same Name", " zz same  name "):
			with self.subTest(title=title), self.assertRaisesRegex(frappe.ValidationError, "already exists"):
				add_tax_rate(title, 7)
		for doctype in (SALES_TEMPLATE, ITEM_TEMPLATE):
			self.assertEqual(frappe.db.count(doctype, {"title": "ZZ Same Name"}), 1)
			self.assertFalse(frappe.db.exists(doctype, {"title": "ZZ Bad Rate"}))

	def test_a_disabled_tax_account_is_refused_not_replaced(self):
		account = self.get_account(self.add_rate(18))
		frappe.db.set_value("Account", account, "disabled", 1)

		with self.assertRaisesRegex(frappe.ValidationError, "active Tax account"):
			self.add_rate(5)

	def test_an_indian_store_is_sent_to_india_compliance(self):
		self.assertFalse(get_tax_settings()["needs_india_compliance"])
		self.set_country(self.company, "India")
		before = self.get_tax_accounts(self.company)

		self.assertTrue(get_tax_settings()["needs_india_compliance"])
		with self.assertRaisesRegex(frappe.ValidationError, "India Compliance"):
			self.add_rate(18)
		self.assertEqual(self.get_tax_accounts(self.company), before)

	def test_only_people_who_edit_tax_settings_can_add_a_rate(self):
		owner = make_staff_user("Website Manager")
		frappe.set_user(owner)
		save_tab_settings("payments", cod_enabled=1)
		self.assertTrue(frappe.db.exists(SALES_TEMPLATE, self.add_rate(18)))

		frappe.set_user(make_website_user())
		with self.assertRaises(frappe.PermissionError):
			self.add_rate(5)
