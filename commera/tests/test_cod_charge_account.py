# Copyright (c) 2026, company@bwhstudios.com and Contributors
# See license.txt

import frappe
from frappe.tests import IntegrationTestCase

from commera.api.admin.settings import save_tab_settings
from commera.b2b.quotes import get_quote_shipping_account
from commera.checkout.cod import COD_CHARGE_ACCOUNT, COD_PAYMENT_MODE, ensure_cod_charge_account
from commera.patches.add_missing_cod_charge_account import execute as run_patch
from commera.sdk import cart as cart_sdk
from commera.sdk import checkout
from commera.setup.onboarding import seed_commera_settings
from commera.tests import test_cart_checkout, test_plugin_events, test_sdk_checkout
from commera.tests.test_admin_orders import ensure_fiscal_year

SETTINGS = "Commera Settings"
COD_CHARGE = 49


class CodChargeAccountTestCase(IntegrationTestCase):
	def setUp(self):
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(frappe.clear_document_cache, SETTINGS, SETTINGS)
		self.company = frappe.db.get_single_value(SETTINGS, "company")
		self.set_settings(charge_account_head="", cod_charge=0, shipping_rule="")
		# The test site's own setup makes the account, as a new store's does.
		frappe.db.delete("Account", {"name": ["in", self.get_cod_accounts(self.company)]})

	def set_settings(self, **values):
		frappe.db.set_single_value(SETTINGS, values)
		frappe.clear_document_cache(SETTINGS, SETTINGS)

	def get_cod_accounts(self, company: str) -> list[str]:
		return frappe.get_all(
			"Account",
			{"company": company, "account_name": ["like", f"{COD_CHARGE_ACCOUNT}%"]},
			pluck="name",
			order_by="creation asc, name asc",
		)

	def get_charge_account(self) -> str | None:
		return frappe.db.get_single_value(SETTINGS, "charge_account_head")

	def make_company(self, abbr: str, **fields) -> str:
		company = frappe.get_doc(
			{
				"doctype": "Company",
				"company_name": f"ZZ {abbr} Company",
				"abbr": abbr,
				"default_currency": frappe.get_cached_value("Company", self.company, "default_currency"),
				"country": frappe.get_cached_value("Company", self.company, "country"),
				"chart_of_accounts": "Standard",
				**fields,
			}
		).insert(ignore_permissions=True)
		return company.name


class TestGuestCodOrder(CodChargeAccountTestCase):
	create_item = test_cart_checkout.TestCartCheckout.create_item
	list_item = test_plugin_events.TestPluginEvents.list_item
	send_cart_token = test_sdk_checkout.TestSdkCheckout.send_cart_token

	def test_a_guest_pays_the_cod_charge_with_no_charge_account_chosen(self):
		settings = frappe.get_doc(SETTINGS)
		self.default_price_list = settings.default_price_list
		self.sale_price_list = settings.sale_price_list
		self.warehouse = settings.ecommerce_warehouse
		ensure_fiscal_year()
		frappe.cache.delete_keys("rl:*127.0.0.1*")
		item = self.create_item(sale_rate=test_cart_checkout.SALE_RATE)
		self.list_item(item)
		self.set_settings(allow_guest_checkout=1)
		owner = frappe.get_doc(
			{
				"doctype": "User",
				"email": f"zz-owner-{frappe.generate_hash(length=8)}@example.com",
				"first_name": "ZZ Owner",
				"send_welcome_email": 0,
				"roles": [{"role": "Website Manager"}],
			}
		).insert(ignore_permissions=True)

		# This role saves the settings but cannot create an account. The dashboard saves one field at a time.
		frappe.set_user(owner.name)
		save_tab_settings("payments", cod_enabled=1)
		save_tab_settings("payments", cod_charge=COD_CHARGE)
		save_tab_settings("payments", cod_charge_applicable_below=100000)

		self.send_cart_token(frappe.generate_hash(length=32))
		cart_sdk.add_lines([{"item_code": item, "qty": 1}])
		state = checkout.set_addresses(test_sdk_checkout.BILLING_ADDRESS, email="zz-guest@example.com")
		total = state["summary"]["cash_on_delivery"]["total"]
		session = checkout.start_payment(COD_PAYMENT_MODE, total)
		placed = checkout.complete(session["reference_id"])["order"]

		frappe.set_user("Administrator")
		order = frappe.get_doc("Sales Order", placed["name"])
		self.assertEqual(
			[(row.account_head, row.tax_amount) for row in order.taxes if row.commera_cart_charge == "cod"],
			[(self.get_cod_accounts(self.company)[0], COD_CHARGE)],
		)
		self.assertEqual(order.rounded_total or order.grand_total, total)
		self.assertEqual(total, test_cart_checkout.SALE_RATE + COD_CHARGE)


class TestChargeAccountInSettings(CodChargeAccountTestCase):
	def test_saving_without_a_cod_charge_adds_no_account(self):
		save_tab_settings("payments", cod_enabled=1)

		self.assertFalse(self.get_charge_account())
		self.assertFalse(self.get_cod_accounts(self.company))

	def test_quote_shipping_is_not_booked_as_a_cod_charge(self):
		cod_account = ensure_cod_charge_account(self.company)
		self.set_settings(charge_account_head=cod_account)
		self.assertNotEqual(get_quote_shipping_account(self.company), cod_account)

		chosen_account = frappe.db.get_value(
			"Account", {"company": self.company, "is_group": 0, "name": ["!=", cod_account]}
		)
		self.set_settings(charge_account_head=chosen_account)
		self.assertEqual(get_quote_shipping_account(self.company), chosen_account)

	def test_the_owners_account_is_kept(self):
		chosen = frappe.db.get_value(
			"Account", {"company": self.company, "root_type": "Income", "is_group": 0}
		)
		save_tab_settings("payments", charge_account_head=chosen, cod_charge=COD_CHARGE)
		seed_commera_settings(self.company)

		self.assertEqual(self.get_charge_account(), chosen)
		self.assertFalse(self.get_cod_accounts(self.company))

	def test_a_new_store_starts_with_the_account(self):
		seed_commera_settings(self.company)

		self.assertEqual([self.get_charge_account()], self.get_cod_accounts(self.company))

	def test_the_account_follows_the_store_to_another_company(self):
		save_tab_settings("payments", cod_charge=COD_CHARGE)
		other_company = self.make_company("ZZCF")
		settings = frappe.get_doc(SETTINGS)
		settings.company = other_company
		settings.save()

		self.assertEqual([self.get_charge_account()], self.get_cod_accounts(other_company))


class TestEnsureCodChargeAccount(CodChargeAccountTestCase):
	def test_the_account_is_made_once(self):
		account = ensure_cod_charge_account(self.company)

		self.assertEqual(ensure_cod_charge_account(self.company), account)
		self.assertEqual(
			frappe.db.get_value(
				"Account", account, ["company", "root_type", "is_group", "disabled"], as_dict=True
			),
			{"company": self.company, "root_type": "Expense", "is_group": 0, "disabled": 0},
		)

	def test_a_disabled_account_is_left_disabled_and_not_used(self):
		disabled = ensure_cod_charge_account(self.company)
		frappe.db.set_value("Account", disabled, "disabled", 1)

		account = ensure_cod_charge_account(self.company)

		self.assertNotEqual(account, disabled)
		self.assertEqual(ensure_cod_charge_account(self.company), account)
		self.assertTrue(frappe.db.get_value("Account", disabled, "disabled"))

	def test_a_shipping_rules_account_is_not_shared(self):
		shipping_account = ensure_cod_charge_account(self.company)
		frappe.get_doc(
			{
				"doctype": "Shipping Rule",
				"label": f"ZZ Delivery {frappe.generate_hash(length=6)}",
				"shipping_rule_type": "Selling",
				"company": self.company,
				"account": shipping_account,
				"cost_center": frappe.get_cached_value("Company", self.company, "cost_center"),
				"calculate_based_on": "Fixed",
				"shipping_amount": 25,
			}
		).insert(ignore_permissions=True)

		self.assertNotEqual(ensure_cod_charge_account(self.company), shipping_account)

	def test_a_chart_in_another_language_gets_the_account(self):
		company = self.make_company("ZZCL")
		for index, account in enumerate(frappe.get_all("Account", {"company": company}, pluck="name")):
			frappe.db.set_value("Account", account, "account_name", f"Konto {index}")

		account = ensure_cod_charge_account(company)

		self.assertEqual(
			frappe.db.get_value("Account", account, ["company", "root_type"]), (company, "Expense")
		)

	def test_a_company_inside_a_group_gets_the_account(self):
		parent = self.make_company("ZZCP", is_group=1)
		child = self.make_company("ZZCC", parent_company=parent)

		account = ensure_cod_charge_account(child)

		self.assertEqual(frappe.db.get_value("Account", account, "company"), child)
		self.assertFalse(self.get_cod_accounts(parent))

	def test_a_company_without_a_chart_does_not_block_saving(self):
		self.assertIsNone(ensure_cod_charge_account("ZZ Company Without Accounts"))


class TestPatch(CodChargeAccountTestCase):
	def test_a_store_with_a_charge_and_no_account_gets_one(self):
		self.set_settings(cod_charge=COD_CHARGE)
		run_patch()

		self.assertEqual([self.get_charge_account()], self.get_cod_accounts(self.company))

	def test_a_chosen_account_and_a_store_without_a_charge_are_left_alone(self):
		run_patch()
		self.assertFalse(self.get_charge_account())

		chosen = frappe.db.get_value(
			"Account", {"company": self.company, "root_type": "Income", "is_group": 0}
		)
		self.set_settings(cod_charge=COD_CHARGE, charge_account_head=chosen)
		run_patch()

		self.assertEqual(self.get_charge_account(), chosen)
		self.assertFalse(self.get_cod_accounts(self.company))
