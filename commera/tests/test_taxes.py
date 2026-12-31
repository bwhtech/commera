"""Opt-in store taxes on any ERPNext site: settings, store rate, price basis, product rates, business
details and the post-order GSTIN check gate. India Compliance cases live in test_taxes_india.py."""

import itertools
from unittest.mock import patch

import frappe
from erpnext.controllers.item_variant import create_variant
from frappe.tests import IntegrationTestCase
from frappe.utils.data import flt

from commera.api.admin import taxes as taxes_api
from commera.api.admin.catalog import create_product, update_product
from commera.api.storefront import checkout as checkout_api
from commera.api.storefront.browser_checkout import generate_quotation_for_cart
from commera.checkout.quotation import get_cart_quotation
from commera.checkout.summary import get_charge_summary
from commera.orders.print_views import get_invoice_document, get_invoice_taxes
from commera.platform.compat import make_sales_invoice
from commera.shop_themes.tests import test_commera_standard_checkout
from commera.shop_themes.theme_resolver import page_controller_modules
from commera.taxes import service
from commera.taxes.billing import get_billing_identity
from commera.taxes.business import NAME_FIELD, TAX_ID_FIELD
from commera.taxes.regional import india
from commera.taxes.tax_ids import get_gstin_check_character
from commera.taxes.verification import schedule_gstin_check
from commera.tests import test_sdk_checkout
from commera.tests.test_admin_orders import ensure_fiscal_year
from commera.tests.test_cod_invoicing import make_cod_order
from commera.tests.test_market_taxes import TEMPLATE_DOCTYPE, MarketTaxTestCase
from commera.tests.test_sdk_checkout import BILLING_ADDRESS

SETTINGS = "Commera Settings"
TEST_SIZE = "ZZ Tax Size"
SETTING_KEYS = ("default_tax_template", "default_item_tax_template", "prices_include_tax", "invoice_format")


hsn_check = None


def setUpModule():
	"""Test items carry no HSN code; India Compliance, where installed, would refuse them."""
	global hsn_check
	if india.is_installed():
		hsn_check = frappe.db.get_single_value("GST Settings", "validate_hsn_code")
		frappe.db.set_single_value("GST Settings", "validate_hsn_code", 0)
		frappe.clear_document_cache("GST Settings", "GST Settings")


def tearDownModule():
	if hsn_check is not None:
		frappe.db.set_single_value("GST Settings", "validate_hsn_code", hsn_check)
		frappe.clear_document_cache("GST Settings", "GST Settings")


def make_gstin(state_code: str = "29", pan: str = "AABCU9603R") -> str:
	base = f"{state_code}{pan}1Z"
	return base + get_gstin_check_character(base)


def make_customer_address(customer: str) -> str:
	address = frappe.get_doc(
		{
			"doctype": "Address",
			"address_title": "ZZ Buyer",
			"address_type": "Billing",
			"address_line1": "1 Billing Street",
			"city": "Riyadh",
			"country": "Saudi Arabia",
			"links": [{"link_doctype": "Customer", "link_name": customer}],
		}
	)
	return address.insert(ignore_permissions=True).name


def restore_variant_fields(fields: list[str]):
	settings = frappe.get_doc("Item Variant Settings")
	settings.set("fields", [{"field_name": name} for name in fields])
	settings.save(ignore_permissions=True)


class StoreRateTestCase(MarketTaxTestCase):
	"""The store's own rate applies to the primary market only; Gulf keeps its market template."""

	def setUp(self):
		super().setUp()
		for key in (
			"taxes_enabled",
			"default_tax_template",
			"default_item_tax_template",
			"prices_include_tax",
			"print_format",
		):
			self.set_single(SETTINGS, key, 0 if key == "taxes_enabled" else None)
		self.addCleanup(frappe.clear_document_cache, SETTINGS, SETTINGS)
		# Sold at 80 in the primary market.
		self.primary_item = self.item("PRIMARY")

	def use_store_rate(self, rate, inclusive=0, price_basis=None):
		template = self.make_template(rate, inclusive=inclusive)
		service.save_tax_settings({"default_tax_template": template, "prices_include_tax": price_basis or ""})
		return template

	def quote_in_primary_market(self, *item_codes):
		self.sign_in_shopper()
		self.add(*(item_codes or (self.primary_item,)))
		return generate_quotation_for_cart({})

	def make_item_tax_template(self, rate):
		template = frappe.get_doc(
			{
				"doctype": "Item Tax Template",
				"title": f"ZZ Item Rate {rate} {frappe.generate_hash(length=6)}",
				"company": self.company,
				"taxes": [{"tax_type": self.account, "tax_rate": rate}],
			}
		)
		if template.meta.has_field("gst_treatment"):
			# India Compliance asks every template for its GST treatment.
			template.update({"gst_treatment": "Taxable" if rate else "Nil-Rated", "gst_rate": rate})
		return template.insert(ignore_permissions=True).name

	def set_item_rate(self, item_code, template):
		item = frappe.get_doc("Item", item_code)
		item.append("taxes", {"item_tax_template": template})
		item.save(ignore_permissions=True)


class TestTaxSettingsSave(StoreRateTestCase):
	def test_every_combination_of_store_settings_saves(self):
		template = self.make_template(12)
		item_template = self.make_item_tax_template(12)
		values = {
			"default_tax_template": template,
			"default_item_tax_template": item_template,
			"prices_include_tax": "Yes",
			"invoice_format": "Commera Invoice",
		}
		for size in range(1, len(SETTING_KEYS) + 1):
			for keys in itertools.combinations(SETTING_KEYS, size):
				with self.subTest(keys=keys):
					saved = taxes_api.save_tax_settings(**{key: values[key] for key in keys})
					for key in keys:
						self.assertEqual(saved[key], values[key])

	def test_saving_the_same_values_again_writes_nothing(self):
		template = self.use_store_rate(12)
		modified = frappe.db.get_single_value(SETTINGS, "modified")

		with patch.object(type(frappe.get_doc(SETTINGS)), "save") as save:
			service.save_tax_settings({"default_tax_template": template, "prices_include_tax": ""})

		save.assert_not_called()
		self.assertEqual(frappe.db.get_single_value(SETTINGS, "modified"), modified)

	def test_clearing_the_store_rate_turns_it_off(self):
		self.use_store_rate(12)
		self.assertEqual(service.get_tax_status(self.company), "store_rate")

		taxes_api.save_tax_settings(default_tax_template="")

		self.assertFalse(frappe.db.get_single_value(SETTINGS, "default_tax_template"))
		self.assertNotEqual(service.get_tax_status(self.company), "store_rate")

	def test_bad_values_are_refused(self):
		with self.assertRaises(frappe.ValidationError):
			taxes_api.save_tax_settings(prices_include_tax="Sometimes")
		with self.assertRaises(frappe.ValidationError):
			taxes_api.save_tax_settings(invoice_format="ZZ No Such Format")

	def test_a_store_setting_changes_no_shared_erp_record(self):
		template = self.make_template(12)
		basis = frappe.db.get_single_value("Accounts Settings", "determine_address_tax_category_from")

		taxes_api.save_tax_settings(default_tax_template=template, prices_include_tax="Yes")

		self.assertEqual(
			frappe.db.get_value("Sales Taxes and Charges", {"parent": template}, "included_in_print_rate"), 0
		)
		self.assertEqual(
			frappe.db.get_single_value("Accounts Settings", "determine_address_tax_category_from"), basis
		)

	def test_a_user_without_settings_permission_cannot_save(self):
		frappe.set_user("Guest")
		self.addCleanup(frappe.set_user, "Administrator")

		with self.assertRaises(frappe.PermissionError):
			taxes_api.save_tax_settings(prices_include_tax="Yes")

	def test_a_shopper_cannot_read_tax_settings(self):
		shopper = frappe.get_doc(
			{
				"doctype": "User",
				"email": f"zz-shopper-{frappe.generate_hash(length=6)}@example.com",
				"first_name": "ZZ Shopper",
				"user_type": "Website User",
				"send_welcome_email": 0,
			}
		).insert(ignore_permissions=True)
		frappe.set_user(shopper.name)
		self.addCleanup(frappe.set_user, "Administrator")

		with self.assertRaises(frappe.PermissionError):
			taxes_api.get_tax_settings()

	def test_non_shopping_cart_tax_rules_do_not_turn_store_taxes_on(self):
		if india.is_installed() and india.is_gst_registered(self.company):
			self.skipTest("India GST takes precedence over Tax Rules.")
		for market in frappe.get_all("Commera Market", filters={"enabled": 1}, pluck="name"):
			frappe.db.set_value("Commera Market", market, "enabled", 0)
		frappe.db.delete("Tax Rule", {"tax_type": "Sales", "company": self.company})
		template = self.make_template(10)
		rule = frappe.get_doc(
			{
				"doctype": "Tax Rule",
				"tax_type": "Sales",
				"company": self.company,
				"sales_tax_template": template,
				"use_for_shopping_cart": 0,
			}
		).insert(ignore_permissions=True)
		service.bump_tax_caches()

		self.assertEqual(service.get_tax_status(self.company), "off")
		self.assertEqual(service.count_store_tax_rules(self.company), 0)

		frappe.db.set_value("Tax Rule", rule.name, {"use_for_shopping_cart": 1, "company": None})
		service.bump_tax_caches()
		self.assertEqual(service.get_tax_status(self.company), "erp_rules")
		self.assertEqual(service.count_store_tax_rules(self.company), 1)

	def test_registration_needs_india_compliance_and_an_indian_company(self):
		if india.is_installed():
			self.skipTest("India Compliance is installed; test_taxes_india covers registration.")
		with self.assertRaises(frappe.ValidationError):
			taxes_api.save_tax_settings(gst_status="registered")


class TestTaxOptInAndProductDefaults(StoreRateTestCase):
	def test_taxes_start_off_and_toggling_controls_cart_charging(self):
		initial = taxes_api.get_tax_settings()
		self.assertFalse(initial["taxes_enabled"])
		self.assertEqual(initial["erp_links"]["add_tax_rate"], "/app/sales-taxes-and-charges-template/new")
		manage_taxes = "/app/sales-taxes-and-charges-template"
		if india.is_installed() and india.is_indian_company(self.company):
			manage_taxes = "/app/gst-india"
		self.assertEqual(initial["erp_links"]["manage_taxes"], manage_taxes)

		template = self.make_template(10)
		saved = taxes_api.save_tax_settings(taxes_enabled=1, default_tax_template=template)
		self.assertTrue(saved["taxes_enabled"])
		self.assertEqual(self.quote_in_primary_market().grand_total, 88)

		disabled = self._as_admin(taxes_api.save_tax_settings, taxes_enabled=0)
		self.assertFalse(disabled["taxes_enabled"])
		self.assertEqual(disabled["default_tax_template"], template)
		self.assertEqual(flt(self.quote_in_primary_market().total_taxes_and_charges), 0)

		reenabled = self._as_admin(taxes_api.save_tax_settings, taxes_enabled=1)
		self.assertTrue(reenabled["taxes_enabled"])
		self.assertEqual(self.quote_in_primary_market().grand_total, 88)

	def _as_admin(self, fn, **kwargs):
		frappe.set_user("Administrator")
		return fn(**kwargs)

	def test_new_product_gets_default_tax_only_when_taxes_are_enabled(self):
		item_group = frappe.db.get_value("Item", self.item_code, "item_group")
		item_template = self.make_item_tax_template(12)
		taxes_api.save_tax_settings(taxes_enabled=0, default_item_tax_template=item_template)

		off_title = f"ZZ OptOut {frappe.generate_hash(length=6)}"
		off_product = create_product(title=off_title, category=item_group)["name"]
		self.assertEqual(service.read_product_tax(off_product, item_group)["tax_template"], "")

		taxes_api.save_tax_settings(taxes_enabled=1, default_item_tax_template=item_template)
		on_title = f"ZZ OptIn {frappe.generate_hash(length=6)}"
		on_product = create_product(title=on_title, category=item_group)["name"]
		self.assertEqual(service.read_product_tax(on_product, item_group)["tax_template"], item_template)
		variants = frappe.get_all("Item", filters={"variant_of": on_product}, pluck="name")
		self.assertTrue(variants)
		for variant in variants:
			row = service.get_base_tax_row(frappe.get_doc("Item", variant).taxes, self.company)
			self.assertEqual(row.item_tax_template if row else None, item_template)
		# Existing products stay unchanged when default product tax is turned on.
		self.assertEqual(service.read_product_tax(off_product, item_group)["tax_template"], "")

	def test_default_product_tax_refuses_other_company_or_disabled_template(self):
		other = self.make_item_tax_template(5)
		frappe.db.set_value("Item Tax Template", other, "company", "ZZ No Such Company")
		with self.assertRaises(frappe.ValidationError):
			taxes_api.save_tax_settings(default_item_tax_template=other)

		disabled = self.make_item_tax_template(5)
		frappe.db.set_value("Item Tax Template", disabled, "disabled", 1)
		with self.assertRaises(frappe.ValidationError):
			taxes_api.save_tax_settings(default_item_tax_template=disabled)


class TestStoreRate(StoreRateTestCase):
	def test_without_a_store_rate_the_primary_market_charges_no_tax(self):
		quotation = self.quote_in_primary_market()

		self.assertEqual(flt(quotation.total_taxes_and_charges), 0)
		self.assertFalse(service.get_store_tax_context()["prices_include_tax"])

	def test_the_store_rate_adds_tax_in_the_primary_market(self):
		self.use_store_rate(10)

		quotation = self.quote_in_primary_market()

		self.assertEqual((flt(quotation.net_total), flt(quotation.total_taxes_and_charges)), (80, 8))
		self.assertEqual(get_charge_summary(quotation)["tax_summary"]["added"]["total"], 8)

	def test_prices_include_tax_takes_the_tax_out_of_an_exclusive_template(self):
		template = self.use_store_rate(10, price_basis="Yes")

		quotation = self.quote_in_primary_market()

		self.assertEqual([row.included_in_print_rate for row in quotation.taxes], [1])
		self.assertEqual(flt(quotation.grand_total), 80)
		self.assertEqual(flt(quotation.total_taxes_and_charges, 2), 7.27)
		# The shared template stays as ERP set it.
		self.assertEqual(
			frappe.db.get_value("Sales Taxes and Charges", {"parent": template}, "included_in_print_rate"), 0
		)
		self.assertTrue(service.get_store_tax_context()["prices_include_tax"])

	def test_prices_exclude_tax_adds_an_inclusive_template_on_top(self):
		self.use_store_rate(10, inclusive=1, price_basis="No")

		quotation = self.quote_in_primary_market()

		self.assertEqual([row.included_in_print_rate for row in quotation.taxes], [0])
		self.assertEqual(flt(quotation.grand_total), 88)

	def test_an_explicit_zero_rate_on_a_product_is_kept(self):
		self.use_store_rate(10)
		self.set_item_rate(self.primary_item, self.make_item_tax_template(0))

		quotation = self.quote_in_primary_market()

		self.assertEqual(flt(quotation.total_taxes_and_charges), 0)
		self.assertIsNone(get_charge_summary(quotation)["tax_summary"]["added"])

	def test_mixed_product_rates_print_one_line_per_rate(self):
		self.use_store_rate(18)
		reduced = self.item("REDUCED")
		self.set_item_rate(reduced, self.make_item_tax_template(5))

		quotation = self.quote_in_primary_market(self.primary_item, reduced)

		self.assertEqual(flt(quotation.total_taxes_and_charges), 14.4 + 4)
		quotation.is_return = 0  # read as an invoice
		quotation.posting_date = quotation.transaction_date
		taxes, _charges = get_invoice_taxes(quotation)
		self.assertEqual(
			sorted((tax["rate"], flt(tax["taxable_value"]), flt(tax["amount"], 2)) for tax in taxes),
			[("18%", 80, 14.4), ("5%", 80, 4)],
		)
		self.assertEqual(flt(get_invoice_document(quotation)["taxable_value"]), 160)

	def test_the_store_rate_cannot_be_a_template_of_another_company(self):
		other = frappe.get_doc(TEMPLATE_DOCTYPE, self.make_template(10))
		frappe.db.set_value(TEMPLATE_DOCTYPE, other.name, "company", "ZZ No Such Company")

		with self.assertRaises(frappe.ValidationError):
			service.save_tax_settings({"default_tax_template": other.name})


class TestProductTax(StoreRateTestCase):
	def setUp(self):
		super().setUp()
		if not frappe.db.exists("Item Attribute", TEST_SIZE):
			frappe.get_doc(
				{
					"doctype": "Item Attribute",
					"attribute_name": TEST_SIZE,
					"item_attribute_values": [{"attribute_value": size, "abbr": size} for size in ("S", "M")],
				}
			).insert(ignore_permissions=True)
		self.template = frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": f"ZZ Tax Template {frappe.generate_hash(length=6)}",
				"item_group": frappe.db.get_value("Item", self.item_code, "item_group"),
				"stock_uom": "Nos",
				"has_variants": 1,
				"attributes": [{"attribute": TEST_SIZE}],
			}
		).insert(ignore_permissions=True)
		self.variants = [self.add_variant(size) for size in ("S", "M")]
		# ERPNext copies taxes to every variant when Item Variant Settings say so: these cases are for
		# stores that keep per-variant rates.
		settings = frappe.get_doc("Item Variant Settings")
		copied = [row.field_name for row in settings.fields]
		settings.set("fields", [{"field_name": name} for name in copied if name != "taxes"])
		settings.save(ignore_permissions=True)
		self.addCleanup(restore_variant_fields, copied)

	def add_variant(self, size):
		variant = create_variant(self.template.name, {TEST_SIZE: size})
		variant.item_code = f"{self.template.name}-{size}"
		return variant.insert(ignore_permissions=True)

	def variant_rate(self, variant):
		row = service.get_base_tax_row(frappe.get_doc("Item", variant.name).taxes, self.company)
		return row.item_tax_template if row else None

	def test_a_product_rate_reaches_variants_but_not_a_variant_override(self):
		reduced, standard = self.make_item_tax_template(5), self.make_item_tax_template(18)
		self.set_item_rate(self.variants[1].name, reduced)

		update_product(self.template.name, tax_template=standard)

		self.assertEqual(
			service.read_product_tax(self.template.name, self.template.item_group)["tax_template"], standard
		)
		self.assertEqual(self.variant_rate(self.variants[0]), standard)
		self.assertEqual(self.variant_rate(self.variants[1]), reduced)

	def test_resetting_the_product_rate_returns_it_to_the_category(self):
		standard = self.make_item_tax_template(18)
		update_product(self.template.name, tax_template=standard)

		update_product(self.template.name, tax_template="")

		product = service.read_product_tax(self.template.name, self.template.item_group)
		self.assertEqual(product["tax_template"], "")
		self.assertIsNone(self.variant_rate(self.variants[0]))

	def test_a_rate_of_another_company_is_refused(self):
		other = self.make_item_tax_template(5)
		frappe.db.set_value("Item Tax Template", other, "company", "ZZ No Such Company")

		with self.assertRaises(frappe.ValidationError):
			update_product(self.template.name, tax_template=other)


class TestBusinessCheckout(IntegrationTestCase):
	"""Business details ride on the cart, order and invoice, never on the Customer or a saved address."""

	create_shopper = test_sdk_checkout.TestSdkCheckout.create_shopper
	create_item = test_sdk_checkout.TestSdkCheckout.create_item
	set_store_pickup = test_sdk_checkout.TestSdkCheckout.set_store_pickup
	create_pickup_warehouse = test_sdk_checkout.TestSdkCheckout.create_pickup_warehouse
	create_shop_address = test_sdk_checkout.TestSdkCheckout.create_shop_address
	list_item = test_sdk_checkout.TestSdkCheckout.list_item
	fill_cart = test_sdk_checkout.TestSdkCheckout.fill_cart
	setUp = test_sdk_checkout.TestSdkCheckout.setUp

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		settings = frappe.get_cached_doc(SETTINGS)
		cls.default_price_list = settings.get_default_price_list()
		cls.sale_price_list = settings.get_sale_price_list()
		cls.warehouse = settings.ecommerce_warehouse
		ensure_fiscal_year()

	def test_a_foreign_buyer_adds_a_vat_number_to_the_invoice(self):
		self.fill_cart()

		state = checkout_api.set_addresses(
			frappe.as_json(BILLING_ADDRESS),
			business={"name": "ZZ Trading LLC", "tax_id": "3001 2345 6700 003"},
		)

		quotation = get_cart_quotation()
		self.assertEqual(state["business"], {"name": "ZZ Trading LLC", "tax_id": "300123456700003"})
		self.assertEqual(
			(quotation.get(NAME_FIELD), quotation.get(TAX_ID_FIELD)), ("ZZ Trading LLC", "300123456700003")
		)
		customer = frappe.get_doc("Customer", quotation.party_name)
		self.assertNotEqual(customer.customer_name, "ZZ Trading LLC")
		self.assertFalse(customer.tax_id)
		self.assertEqual(get_billing_identity(quotation)["name"], "ZZ Trading LLC")

	def test_removing_business_details_bills_the_person_again(self):
		self.fill_cart()
		checkout_api.set_addresses(
			frappe.as_json(BILLING_ADDRESS), business={"name": "ZZ Co", "tax_id": "VAT123"}
		)

		state = checkout_api.set_addresses(frappe.as_json(BILLING_ADDRESS))

		quotation = get_cart_quotation()
		self.assertIsNone(state["business"])
		self.assertFalse(quotation.get(TAX_ID_FIELD))
		self.assertFalse(get_billing_identity(quotation)["is_business"])

	def test_a_pickup_at_an_indian_store_checks_the_gstin_offline(self):
		self.set_store_pickup(1)
		warehouse = self.create_pickup_warehouse()
		self.fill_cart()

		with self.assertRaises(frappe.ValidationError):
			checkout_api.set_store_pickup(
				warehouse, business={"name": "ZZ Pvt Ltd", "tax_id": "29AABCU9603R1ZX"}
			)

		gstin = make_gstin()
		state = checkout_api.set_store_pickup(
			warehouse, business={"name": "ZZ Pvt Ltd", "tax_id": gstin.lower()}
		)
		self.assertEqual(state["business"]["tax_id"], gstin)

	def test_a_tax_id_without_a_name_needs_no_name_but_a_name_needs_a_tax_id(self):
		self.fill_cart()
		checkout_api.set_addresses(frappe.as_json(BILLING_ADDRESS), business={"name": "", "tax_id": "VAT123"})
		quotation = get_cart_quotation()
		self.assertEqual(get_billing_identity(quotation)["name"], quotation.customer_name)

		frappe.set_user("Administrator")
		quotation.set(NAME_FIELD, "ZZ Co")
		quotation.set(TAX_ID_FIELD, None)
		with self.assertRaises(frappe.ValidationError):
			quotation.save(ignore_permissions=True)


class TestBusinessOrderRecords(IntegrationTestCase):
	def test_business_details_follow_the_order_to_its_invoice(self):
		sales_order = make_cod_order(submit=False)
		address = make_customer_address(sales_order.customer)
		sales_order.db_set(
			{NAME_FIELD: "ZZ Trading LLC", TAX_ID_FIELD: "VAT123", "customer_address": address},
			update_modified=False,
		)
		sales_order.reload().submit()

		invoice = make_sales_invoice(sales_order.name)

		self.assertEqual((invoice.get(NAME_FIELD), invoice.get(TAX_ID_FIELD)), ("ZZ Trading LLC", "VAT123"))
		identity = get_billing_identity(invoice)
		self.assertEqual(identity, {"name": "ZZ Trading LLC", "tax_id": "VAT123", "is_business": True})
		document = get_invoice_document(invoice)
		self.assertEqual(document["customer_tax_id"], "VAT123")
		self.assertEqual(document["billing"]["name"], "ZZ Trading LLC")

	def test_business_pickup_invoice_without_address_still_prints_business_identity(self):
		sales_order = make_cod_order(submit=False)
		sales_order.db_set(
			{
				NAME_FIELD: "ZZ Pickup LLC",
				TAX_ID_FIELD: "VAT999",
				"custom_is_store_pickup": 1,
				"customer_address": None,
				"address_display": None,
				"shipping_address_name": None,
				"shipping_address": None,
			},
			update_modified=False,
		)
		sales_order.reload().submit()

		invoice = make_sales_invoice(sales_order.name)
		invoice.customer_address = None
		invoice.address_display = None
		invoice.shipping_address_name = None
		invoice.shipping_address = None
		document = get_invoice_document(invoice)
		self.assertEqual(document["customer_tax_id"], "VAT999")
		self.assertEqual(document["billing"], {"name": "ZZ Pickup LLC", "lines": []})


class TestGstinCheckGate(IntegrationTestCase):
	"""Only a GSTIN on a confirmed order of a registered seller is ever looked up."""

	def schedule(self, tax_id, registered=True, can_look_up=True):
		sales_order = make_cod_order(submit=False)
		sales_order.db_set(TAX_ID_FIELD, tax_id, update_modified=False)
		with (
			patch("commera.taxes.verification.india.is_gst_registered", return_value=registered),
			patch("commera.taxes.verification.india.can_look_up_gstin", return_value=can_look_up),
			patch("commera.taxes.verification.frappe.enqueue") as enqueue,
		):
			schedule_gstin_check(sales_order.name)
		return sales_order, enqueue

	def test_a_foreign_tax_id_is_never_sent_to_the_gst_portal(self):
		for tax_id in ("300123456700003", "GB123456789", "DE811907980", "29AABCU9603R1ZX"):
			with self.subTest(tax_id=tax_id):
				_order, enqueue = self.schedule(tax_id)
				enqueue.assert_not_called()

	def test_a_gstin_is_checked_once_per_order(self):
		sales_order, enqueue = self.schedule(make_gstin())

		enqueue.assert_called_once()
		self.assertEqual(enqueue.call_args.kwargs["job_id"], f"commera-gstin-check-{sales_order.name}")
		self.assertTrue(enqueue.call_args.kwargs["deduplicate"])

	def test_no_check_without_registration_or_portal_access(self):
		for registered, can_look_up in ((False, True), (True, False)):
			with self.subTest(registered=registered, can_look_up=can_look_up):
				_order, enqueue = self.schedule(make_gstin(), registered, can_look_up)
				enqueue.assert_not_called()

	def test_a_portal_outage_leaves_a_note_and_changes_nothing(self):
		from commera.taxes.verification import check_order_gstin

		gstin = make_gstin()
		sales_order = make_cod_order()
		sales_order.db_set(TAX_ID_FIELD, gstin, update_modified=False)
		frappe.cache.delete_value(f"commera:gstin_check:{gstin}")
		before = (sales_order.customer_address, flt(sales_order.grand_total))

		with patch("commera.taxes.verification.india.look_up_gstin", return_value={}):
			check_order_gstin(sales_order.name)

		sales_order.reload()
		self.assertEqual((sales_order.customer_address, flt(sales_order.grand_total)), before)
		comments = frappe.get_all(
			"Comment",
			filters={
				"reference_doctype": "Sales Order",
				"reference_name": sales_order.name,
				"comment_type": "Info",
			},
			pluck="content",
		)
		self.assertTrue(any("did not respond" in comment for comment in comments))


class TestCheckoutCopy(IntegrationTestCase):
	setUp = test_commera_standard_checkout.IntegrationTestCommeraStandardCheckout.setUp
	restore_locals = test_commera_standard_checkout.IntegrationTestCommeraStandardCheckout.restore_locals
	render = test_commera_standard_checkout.IntegrationTestCommeraStandardCheckout.render

	def test_the_checkout_page_offers_business_details_only_with_taxes(self):
		frappe.set_user("Guest")
		self.addCleanup(frappe.set_user, "Administrator")
		page = "commera.taxes.service.get_store_tax_context"
		off = {"taxes_enabled": False, "tax_id_label": "Tax ID", "is_india_gst": False}
		on = {"taxes_enabled": True, "tax_id_label": "GSTIN", "is_india_gst": True}

		# The controller module is cached once loaded; load it again under each patch.
		with patch(page, return_value=off), patch.dict(page_controller_modules, clear=True):
			_status, html = self.render("pages/cart/checkout.html", "/en/cart/checkout")
		self.assertNotIn("business.enabled", html)

		with patch(page, return_value=on), patch.dict(page_controller_modules, clear=True):
			_status, html = self.render("pages/cart/checkout.html", "/en/cart/checkout")
		self.assertIn('x-model="business.tax_id"', html)
		self.assertIn('maxlength="15"', html)
		self.assertIn("summary?.tax_summary?.added", html)
		self.assertIn("Includes {0}", html)
		self.assertIn("Total {0}", html)
