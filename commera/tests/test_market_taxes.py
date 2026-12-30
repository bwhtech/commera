from unittest.mock import Mock, patch

import frappe
from frappe.utils.data import flt

from commera.api.storefront.browser_checkout import generate_quotation_for_cart
from commera.checkout.charges import DELIVERY_CHARGE_DESCRIPTION, get_charge_amount
from commera.checkout.state import save_cart_quotation
from commera.checkout.taxes import TEMPLATE_DOCTYPE, apply_market_taxes, set_tax_template
from commera.commera.doctype.commera_cart.commera_cart import get_session_cart
from commera.doc_events.payment_request import on_payment_request_update
from commera.localization import pin_localization, resolve
from commera.localization.market_setup import validate_markets_for_store
from commera.localization.markets import StorefrontMarkets
from commera.platform.store_config import get_store_company
from commera.tests.test_admin_orders import ensure_fiscal_year
from commera.tests.test_market_cart import MarketCartTestCase
from commera.tests.test_market_orders import use_company_warehouse
from commera.tests.test_store_demo import get_test_company

GATEWAY = "ZZ Market Tax Gateway"


class MarketTaxTestCase(MarketCartTestCase):
	"""Gulf sells the item at 300. Its taxes come from the templates each test sets."""

	def setUp(self):
		super().setUp()
		# A shipping rule would add its charge to every grand total here.
		self.set_single("Commera Settings", "shipping_rule", None)
		self.company = get_store_company()
		self.account = make_tax_account(self.company)
		self.item_code = self.item("TAXED", market_sale=300)

	def make_template(self, rate, inclusive=0, is_default=0):
		template = {
			"doctype": TEMPLATE_DOCTYPE,
			"title": f"ZZ Market Tax {frappe.generate_hash(length=8)}",
			"company": self.company,
			"is_default": is_default,
			"taxes": [
				{
					"charge_type": "On Net Total",
					"account_head": self.account,
					"rate": rate,
					"description": f"VAT {rate}%",
					"included_in_print_rate": inclusive,
				}
			],
		}
		return frappe.get_doc(template).insert(ignore_permissions=True).name

	def set_market_template(self, template):
		market = frappe.get_doc("Commera Market", "gulf")
		market.tax_template = template
		market.save(ignore_permissions=True)

	def quote_in_market(self):
		self.sign_in_shopper()
		with self.in_market():
			self.add(self.item_code)
			return generate_quotation_for_cart({})

	def in_arabic_market(self):
		return pin_localization(resolve("/ar-ae/")[0])


class TestMarketTaxTemplate(MarketTaxTestCase):
	def test_an_exclusive_template_adds_tax_on_top_of_the_price(self):
		template = self.make_template(10)
		self.set_market_template(template)

		quotation = self.quote_in_market()

		self.assertEqual(quotation.taxes_and_charges, template)
		self.assertEqual([row.included_in_print_rate for row in quotation.taxes], [0])
		self.assertEqual((quotation.net_total, quotation.total_taxes_and_charges), (300, 30))
		self.assertEqual(quotation.grand_total, 330)

	def test_an_inclusive_template_takes_tax_out_of_the_price(self):
		template = self.make_template(10, inclusive=1)
		self.set_market_template(template)

		quotation = self.quote_in_market()

		self.assertEqual(quotation.taxes_and_charges, template)
		self.assertEqual([row.included_in_print_rate for row in quotation.taxes], [1])
		self.assertEqual(quotation.grand_total, 300)
		self.assertEqual(flt(quotation.net_total, 2), 272.73)
		self.assertEqual(flt(quotation.total_taxes_and_charges, 2), 27.27)

	def test_the_cart_price_preview_uses_the_market_template(self):
		template = self.make_template(10)
		self.set_market_template(template)
		self.sign_in_shopper()

		with self.in_market():
			self.add(self.item_code)
			preview = get_session_cart().get_quotation_preview()

		self.assertEqual((preview.taxes_and_charges, preview.grand_total), (template, 330))

	def test_a_market_without_a_template_uses_the_company_default(self):
		default = self.make_template(5, is_default=1)

		in_market = self.quote_in_market()
		in_store = generate_quotation_for_cart({})

		self.assertEqual((in_market.taxes_and_charges, in_market.grand_total), (default, 315))
		# The primary market keeps its behavior: ERPNext's tax rules only, none here.
		self.assertEqual((in_store.taxes_and_charges, in_store.taxes), (None, []))
		self.assertEqual(in_store.grand_total, 80)

	def test_a_switch_replaces_the_taxes_of_the_same_quotation(self):
		self.set_market_template(self.make_template(10))
		quotation = self.quote_in_market()

		in_store = generate_quotation_for_cart({})
		with self.in_market():
			back_in_market = generate_quotation_for_cart({})

		self.assertEqual(in_store.name, quotation.name)
		self.assertEqual((in_store.taxes_and_charges, in_store.taxes, in_store.grand_total), (None, [], 80))
		self.assertEqual((back_in_market.grand_total, len(back_in_market.taxes)), (330, 1))

	def test_a_switch_keeps_the_delivery_charge_after_the_new_taxes(self):
		old, new = self.make_template(10), self.make_template(5)
		self.set_market_template(new)
		quotation = frappe.new_doc("Quotation", company=self.company, taxes_and_charges=old)
		quotation.append(
			"taxes",
			{
				"charge_type": "On Net Total",
				"account_head": self.account,
				"rate": 10,
				"commera_cart_charge": "tax_template",
			},
		)
		delivery = {
			"description": f"{DELIVERY_CHARGE_DESCRIPTION} - Express",
			"charge_type": "Actual",
			"commera_cart_charge": "delivery",
		}
		quotation.append("taxes", {**delivery, "account_head": self.account, "tax_amount": 15})

		apply_market_taxes(quotation, StorefrontMarkets.load().find("gulf"), switched=True)

		rows = [(row.idx, row.description, row.tax_amount) for row in quotation.taxes]
		self.assertEqual(quotation.taxes_and_charges, new)
		self.assertEqual(rows, [(1, "VAT 5%", 0), (2, delivery["description"], 15)])

	def test_manual_rows_without_a_template_survive_market_taxes(self):
		self.set_market_template(self.make_template(10))
		quotation = frappe.new_doc("Quotation", company=self.company)
		quotation.append(
			"taxes",
			{
				"charge_type": "Actual",
				"account_head": self.account,
				"description": "Manual tax",
				"tax_amount": 7,
			},
		)
		for switched in (False, True):
			apply_market_taxes(quotation, StorefrontMarkets.load().find("gulf"), switched)
			self.assertIsNone(quotation.taxes_and_charges)
			self.assertEqual(
				[(row.description, row.tax_amount) for row in quotation.taxes], [("Manual tax", 7)]
			)

	def test_manual_rows_added_to_managed_taxes_survive_a_rebuild(self):
		self.set_market_template(self.make_template(10))
		quotation = self.quote_in_market()
		quotation.append(
			"taxes",
			{
				"charge_type": "Actual",
				"account_head": self.account,
				"description": "Manual tax",
				"tax_amount": 7,
			},
		)
		apply_market_taxes(quotation, StorefrontMarkets.load().find("gulf"), switched=True)
		self.assertEqual(
			[(row.description, row.tax_amount) for row in quotation.taxes],
			[("VAT 10%", 30), ("Manual tax", 7)],
		)

	def test_commera_template_rows_have_provenance(self):
		self.set_market_template(self.make_template(10))
		quotation = self.quote_in_market()
		self.assertEqual(quotation.taxes[0].commera_cart_charge, "tax_template")

	def test_a_disabled_template_is_refused_not_replaced(self):
		template = self.make_template(10)
		self.make_template(5, is_default=1)
		self.set_market_template(template)
		frappe.db.set_value(TEMPLATE_DOCTYPE, template, "disabled", 1)

		with self.assertRaisesRegex(frappe.ValidationError, "cannot be calculated"):
			self.quote_in_market()

	def test_a_template_of_another_company_is_refused_not_replaced(self):
		template = self.make_template(10)
		self.set_market_template(template)
		other_company = "ZZ Other Company"
		frappe.db.set_value(TEMPLATE_DOCTYPE, template, "company", other_company)

		with self.assertRaisesRegex(frappe.ValidationError, "cannot be calculated"):
			self.quote_in_market()

	def test_disabling_the_template_refuses_an_existing_cart(self):
		template = self.make_template(10)
		self.make_template(5, is_default=1)
		self.set_market_template(template)
		self.quote_in_market()
		frappe.db.set_value(TEMPLATE_DOCTYPE, template, "disabled", 1)

		with self.in_market(), self.assertRaisesRegex(frappe.ValidationError, "cannot be calculated"):
			generate_quotation_for_cart({})

	def test_clearing_the_template_reprices_an_existing_cart(self):
		self.set_market_template(self.make_template(10))
		quotation = self.quote_in_market()
		default = self.make_template(5, is_default=1)
		self.set_market_template(None)

		with self.in_market():
			rebuilt = generate_quotation_for_cart({})

		self.assertEqual(rebuilt.name, quotation.name)
		self.assertEqual((rebuilt.taxes_and_charges, rebuilt.grand_total), (default, 315))

	def test_repeated_tax_rebuilds_preserve_charge_order(self):
		from commera.checkout.charges import COD_CHARGE_DESCRIPTION

		self.set_market_template(self.make_template(10))
		quotation = self.quote_in_market()
		charges = [
			{"description": f"{DELIVERY_CHARGE_DESCRIPTION} - Express", "commera_cart_charge": "delivery"},
			{"description": COD_CHARGE_DESCRIPTION, "commera_cart_charge": "cod"},
			{"description": "Gift wrap", "commera_plugin_fee": 1},
			{"description": "Rule shipping", "commera_cart_charge": "shipping_rule"},
		]
		for charge in charges:
			quotation.append(
				"taxes",
				{
					**charge,
					"charge_type": "Actual",
					"account_head": self.account,
					"tax_amount": 5,
				},
			)
		quotation.shipping_rule = "ZZ Rule"
		rule = frappe._dict(account=self.account, cost_center=None)
		with patch("commera.checkout.charges.get_shipping_rule_accounts", return_value=rule):
			for _ in range(3):
				apply_market_taxes(quotation, StorefrontMarkets.load().find("gulf"), switched=False)
				self.assertEqual(
					[row.description for row in quotation.taxes],
					["VAT 10%", *[charge["description"] for charge in charges]],
				)
				self.assertEqual([row.idx for row in quotation.taxes], [1, 2, 3, 4, 5])

	def test_template_charge_collisions_do_not_duplicate_or_disappear_on_pickup(self):
		from commera.checkout.charges import clear_pickup_charges, set_delivery_charge_row

		charge_account = make_tax_account(self.company)
		template = self.make_template(10)
		doc = frappe.get_doc(TEMPLATE_DOCTYPE, template)
		doc.taxes[0].description = "Delivery Charges - template levy"
		doc.append(
			"taxes",
			{
				"charge_type": "Actual",
				"account_head": charge_account,
				"description": " Cash on Delivery Charges",
				"tax_amount": 7,
				"included_in_print_rate": 0,
			},
		)
		doc.save(ignore_permissions=True)
		self.set_market_template(template)
		quotation = self.quote_in_market()
		with patch("commera.checkout.charges.get_charge_account", return_value=charge_account):
			set_delivery_charge_row(quotation, 15, "Express")
		for _ in range(3):
			apply_market_taxes(quotation, StorefrontMarkets.load().find("gulf"), switched=False)
			save_cart_quotation(quotation)
			quotation = frappe.get_doc("Quotation", quotation.name)
			self.assertEqual(len(quotation.taxes), 3)
			self.assertEqual(
				[row.description for row in quotation.taxes[:2]],
				["Delivery Charges - template levy", " Cash on Delivery Charges"],
			)
		clear_pickup_charges(quotation)
		self.assertEqual(len(quotation.taxes), 2)
		self.assertEqual(quotation.grand_total, 337)

	def test_shipping_rule_keeps_a_template_levy_on_the_same_account(self):
		from commera.checkout.charges import clear_pickup_charges, set_charges

		charge_account = make_tax_account(self.company)
		template = self.make_template(10)
		doc = frappe.get_doc(TEMPLATE_DOCTYPE, template)
		doc.append(
			"taxes",
			{
				"charge_type": "Actual",
				"account_head": charge_account,
				"description": "Template levy",
				"tax_amount": 7,
				"included_in_print_rate": 0,
			},
		)
		doc.save(ignore_permissions=True)
		self.set_market_template(template)
		rule = frappe.get_doc(
			{
				"doctype": "Shipping Rule",
				"label": f"ZZ Tax Shipping {frappe.generate_hash(length=8)}",
				"shipping_rule_type": "Selling",
				"company": self.company,
				"account": charge_account,
				"calculate_based_on": "Fixed",
				"shipping_amount": 40,
			}
		).insert(ignore_permissions=True)
		self.set_single("Commera Settings", "shipping_rule", rule.name)
		quotation = self.quote_in_market()
		for _ in range(3):
			apply_market_taxes(quotation, StorefrontMarkets.load().find("gulf"), switched=False)
			set_charges(quotation)
			save_cart_quotation(quotation)
			quotation = frappe.get_doc("Quotation", quotation.name)
			self.assertEqual(len(quotation.taxes), 3)
			self.assertEqual(quotation.taxes[1].tax_amount, 7)
			self.assertEqual(quotation.taxes[2].get("commera_cart_charge"), "shipping_rule")
		clear_pickup_charges(quotation)
		self.assertEqual(len(quotation.taxes), 2)
		self.assertEqual(quotation.grand_total, 337)

	def test_unmarked_legacy_charges_survive_tax_replacement_but_not_pickup(self):
		from commera.checkout.charges import clear_pickup_charges

		self.set_market_template(self.make_template(10))
		quotation = self.quote_in_market()
		quotation.append(
			"taxes",
			{
				"description": "Delivery Charges - legacy",
				"charge_type": "Actual",
				"account_head": self.account,
				"tax_amount": 15,
			},
		)
		self.set_single("Commera Settings", "charge_account_head", self.account)
		apply_market_taxes(quotation, StorefrontMarkets.load().find("gulf"), switched=False)
		self.assertEqual(len(quotation.taxes), 2)
		clear_pickup_charges(quotation)
		self.assertEqual([row.description for row in quotation.taxes], ["VAT 10%"])

	def test_identical_unmarked_cod_fee_does_not_claim_a_template_row(self):
		from commera.checkout.charges import add_cod_charge, clear_pickup_charges
		from commera.checkout.cod import COD_CHARGE_DESCRIPTION

		template = self.make_template(0)
		doc = frappe.get_doc(TEMPLATE_DOCTYPE, template)
		doc.taxes[0].update(
			{"charge_type": "Actual", "description": COD_CHARGE_DESCRIPTION, "tax_amount": 15}
		)
		doc.save(ignore_permissions=True)
		self.set_market_template(template)
		self.set_single("Commera Settings", "charge_account_head", self.account)
		quotation = self.quote_in_market()
		for _ in range(2):
			add_cod_charge(quotation, 15, self.account)
			self.assertEqual(quotation.grand_total, 330)
			self.assertEqual(len(quotation.taxes), 2)
			for row in quotation.taxes:
				row.set("commera_cart_charge", None)
			set_tax_template(quotation, template)
		clear_pickup_charges(quotation)
		self.assertEqual(len(quotation.taxes), 1)
		self.assertEqual(quotation.grand_total, 315)

	def test_unmarked_plugin_and_cod_fees_use_the_shared_charge_rule(self):
		from commera.checkout.charges import add_cod_charge, clear_pickup_charges
		from commera.checkout.cod import COD_CHARGE_DESCRIPTION
		from commera.checkout.plugin_hooks import apply_plugin_fees

		self.set_market_template(self.make_template(10))
		fee_account = make_tax_account(self.company)
		self.set_single("Commera Settings", "charge_account_head", fee_account)
		quotation = self.quote_in_market()
		fee = {
			"description": "Delivery Charges - plugin",
			"charge_type": "Actual",
			"account_head": fee_account,
			"tax_amount": 9,
			"included_in_print_rate": 0,
			"commera_plugin_fee": 1,
		}
		quotation.append("taxes", {**fee, "commera_plugin_fee": 0})
		quotation.append("taxes", {**fee, "description": COD_CHARGE_DESCRIPTION, "commera_plugin_fee": 0})
		with (
			patch("commera.checkout.plugin_hooks.get_plugin_fee_rows", return_value=[fee]),
			patch("commera.checkout.plugin_hooks.get_handlers", return_value=["test_fee"]),
		):
			apply_market_taxes(quotation, StorefrontMarkets.load().find("gulf"), switched=False)
			add_cod_charge(quotation, 5, fee_account)
			self.assertEqual(len(quotation.taxes), 3)
			apply_plugin_fees(quotation)
			self.assertEqual(len(quotation.taxes), 3)
			clear_pickup_charges(quotation)
		self.assertEqual([row.description for row in quotation.taxes], ["VAT 10%", fee["description"]])
		self.assertEqual(quotation.grand_total, 339)


class TestMarketTaxTemplateValidation(MarketTaxTestCase):
	def test_a_template_of_another_company_is_refused(self):
		template = self.make_template(10)

		frappe.db.set_value(TEMPLATE_DOCTYPE, template, "company", get_test_company())

		with self.assertRaisesRegex(frappe.ValidationError, "Choose a template of the store company"):
			self.set_market_template(template)

	def test_a_disabled_template_is_refused(self):
		template = self.make_template(10)
		frappe.db.set_value(TEMPLATE_DOCTYPE, template, "disabled", 1)

		with self.assertRaisesRegex(frappe.ValidationError, "is disabled"):
			self.set_market_template(template)

	def test_an_existing_disabled_template_allows_unrelated_changes(self):
		template = self.make_template(10)
		self.set_market_template(template)
		frappe.db.set_value(TEMPLATE_DOCTYPE, template, "disabled", 1)

		market = frappe.get_doc("Commera Market", "gulf")
		market.market_name = "Renamed market"
		market.save()

	def test_a_market_template_cannot_be_disabled(self):
		template = self.make_template(10)
		self.set_market_template(template)
		doc = frappe.get_doc(TEMPLATE_DOCTYPE, template)
		doc.disabled = 1

		with self.assertRaisesRegex(frappe.ValidationError, "must stay enabled in the store company"):
			doc.save()

	def test_a_new_store_company_must_own_the_market_templates(self):
		self.set_market_template(self.make_template(10))
		settings = frappe.get_doc("Commera Settings")
		settings.company = get_test_company()

		with self.assertRaisesRegex(frappe.ValidationError, "Choose a template of the store company"):
			validate_markets_for_store(settings)

	def test_disabled_markets_do_not_keep_template_enabled(self):
		template = self.make_template(10)
		self.set_market_template(template)
		market = frappe.get_doc("Commera Market", "gulf")
		market.enabled = 0
		market.save()
		doc = frappe.get_doc(TEMPLATE_DOCTYPE, template)
		doc.disabled = 1
		doc.save()

	def test_company_change_can_repair_a_mismatched_disabled_template(self):
		template = self.make_template(10)
		self.set_market_template(template)
		other = get_test_company()
		frappe.db.set_value(TEMPLATE_DOCTYPE, template, {"company": other, "disabled": 1})
		settings = frappe.get_doc("Commera Settings")
		settings.company = other
		validate_markets_for_store(settings)

	def test_a_template_of_the_store_company_is_kept(self):
		template = self.make_template(10)

		self.set_market_template(template)

		self.assertEqual(frappe.db.get_value("Commera Market", "gulf", "tax_template"), template)


class TestMarketOrderRecords(MarketTaxTestCase):
	"""A gateway-paid order: the webhook places it outside any market."""

	def setUp(self):
		super().setUp()
		ensure_fiscal_year()
		use_company_warehouse(self)
		mode_of_payment = {"doctype": "Mode of Payment", "mode_of_payment": GATEWAY, "type": "Bank"}
		frappe.get_doc(mode_of_payment).insert(ignore_permissions=True, ignore_if_duplicate=True)

	def test_the_quotation_and_order_record_market_language_and_taxes(self):
		template = self.make_template(10)
		self.set_market_template(template)
		self.sign_in_shopper()
		with self.in_arabic_market():
			self.add(self.item_code)
			quotation = generate_quotation_for_cart({})
		frappe.set_user("Administrator")

		sales_order = self.pay(quotation)

		for doc in (quotation, sales_order):
			with self.subTest(doctype=doc.doctype):
				self.assertEqual((doc.commera_market, doc.language), ("gulf", "ar"))
				self.assertEqual((doc.taxes_and_charges, doc.grand_total), (template, 330))

	def test_a_paid_order_keeps_its_taxes_after_market_configuration_changes(self):
		template = self.make_template(10)
		self.set_market_template(template)
		quotation = self.quote_in_market()
		self.set_market_template(self.make_template(18))
		frappe.set_user("Administrator")

		order = self.pay(quotation)

		self.assertEqual((order.taxes_and_charges, order.grand_total), (template, 330))

	def test_the_primary_market_records_its_handle_and_language(self):
		self.sign_in_shopper()
		self.add(self.item_code)

		quotation = generate_quotation_for_cart({})

		self.assertEqual((quotation.commera_market, quotation.language), ("primary", "en"))

	def pay(self, quotation):
		quotation = frappe.get_doc("Quotation", quotation.name)
		payment_request = frappe._dict(
			status="Paid",
			ref_doctype="Quotation",
			ref_docname=quotation.name,
			gateway=GATEWAY,
			amount=get_charge_amount(quotation),
			currency_code=quotation.currency,
			order_ref="pi_zz_market_tax",
		)
		payment_request.db_set = Mock()
		# Billing needs a gateway Mode of Payment; placement is what this tests.
		with patch("commera.checkout.payments.create_sales_invoice"):
			on_payment_request_update(payment_request)
		return frappe.get_doc("Sales Order", payment_request.db_set.call_args.args[0]["ref_docname"])


def make_tax_account(company):
	parent_account = frappe.get_all(
		"Account", {"company": company, "root_type": "Liability", "is_group": 1}, pluck="name", limit=1
	)[0]
	account = {
		"doctype": "Account",
		"account_name": f"ZZ Market VAT {frappe.generate_hash(length=6)}",
		"parent_account": parent_account,
		"company": company,
		"account_type": "Tax",
	}
	return frappe.get_doc(account).insert(ignore_permissions=True).name
