"""India Compliance: no GST portal call before an order is confirmed, the GSTIN attached only at confirmation,
and the company's GST registration changed only with ERP write permission. Skipped without the app."""

import unittest
from contextlib import ExitStack
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from commera.api.admin import taxes as taxes_api
from commera.api.admin.orders import confirm_order
from commera.compat import make_sales_invoice
from commera.core import _get_cart_quotation
from commera.print_views import get_invoice_document
from commera.sdk import checkout
from commera.taxes import service
from commera.taxes.business import NAME_FIELD, TAX_ID_FIELD
from commera.taxes.regional import india
from commera.tests import test_sdk_checkout, test_taxes
from commera.tests.test_admin_orders import ensure_fiscal_year
from commera.tests.test_cod_invoicing import make_cod_order
from commera.utils import get_store_company

IC = "india_compliance.gst_india"
SELLER_GSTIN = test_taxes.make_gstin("29", "AAACZ1234Q")
BUYER_GSTIN = test_taxes.make_gstin("29", "AABCU9603R")
OTHER_GSTIN = test_taxes.make_gstin("27", "AAFCB2230M")
INDIAN_ADDRESS = {
	"first_name": "ZZ",
	"last_name": "Buyer",
	"address_line1": "12 MG Road",
	"city": "Bengaluru",
	"state": "Karnataka",
	"pincode": "560001",
	"country": "India",
	"phone": "+919800000001",
}
GST_API_SETTINGS = {"enable_api": 1, "sandbox_mode": 0, "autofill_party_info": 1, "validate_gstin_status": 1}


def setUpModule():
	if not india.is_installed():
		raise unittest.SkipTest("India Compliance is not installed.")
	test_taxes.setUpModule()


def tearDownModule():
	test_taxes.tearDownModule()


def set_gst_settings(values: dict) -> dict:
	previous = {key: frappe.db.get_single_value("GST Settings", key) for key in values}
	for key, value in values.items():
		frappe.db.set_single_value("GST Settings", key, value)
	frappe.clear_document_cache("GST Settings", "GST Settings")
	return previous


def gstin_checks(calls) -> list[str]:
	"""Orders whose post-order GSTIN check was queued; other jobs may queue too."""
	return [
		call.kwargs.get("sales_order")
		for call in calls["enqueue"].call_args_list
		if call.args and call.args[0] == "commera.taxes.verification.check_order_gstin"
	]


class GstTestCase(IntegrationTestCase):
	"""A seller registered in Karnataka, with India Compliance's portal access switched on and watched."""

	create_shopper = test_sdk_checkout.TestSdkCheckout.create_shopper
	create_item = test_sdk_checkout.TestSdkCheckout.create_item
	set_store_pickup = test_sdk_checkout.TestSdkCheckout.set_store_pickup
	create_pickup_warehouse = test_sdk_checkout.TestSdkCheckout.create_pickup_warehouse
	create_shop_address = test_sdk_checkout.TestSdkCheckout.create_shop_address
	list_item = test_sdk_checkout.TestSdkCheckout.list_item
	fill_cart = test_sdk_checkout.TestSdkCheckout.fill_cart

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		settings = frappe.get_cached_doc("Commera Settings")
		cls.default_price_list = settings.get_default_price_list()
		cls.sale_price_list = settings.get_sale_price_list()
		cls.warehouse = settings.ecommerce_warehouse
		ensure_fiscal_year()

	def setUp(self):
		test_sdk_checkout.TestSdkCheckout.setUp(self)
		frappe.set_user("Administrator")
		self.company = get_store_company()
		self.register_seller()
		if not india.is_gst_registered(self.company):
			self.skipTest("The test company could not be registered for GST.")

	def register_seller(self):
		previous = frappe.db.get_value("Company", self.company, ["gstin", "gst_category"], as_dict=True)
		self.addCleanup(self.restore_company, previous)
		address = frappe.get_doc(
			{
				"doctype": "Address",
				"address_title": self.company,
				"address_type": "Billing",
				"address_line1": "1 Seller Street",
				"city": "Bengaluru",
				"state": "Karnataka",
				"pincode": "560002",
				"country": "India",
				"is_your_company_address": 1,
				"links": [{"link_doctype": "Company", "link_name": self.company}],
			}
		).insert(ignore_permissions=True)
		frappe.db.set_value(
			"Address", address.name, {"gstin": SELLER_GSTIN, "gst_category": "Registered Regular"}
		)
		frappe.db.set_value(
			"Company", self.company, {"gstin": SELLER_GSTIN, "gst_category": "Registered Regular"}
		)
		frappe.clear_document_cache("Company", self.company)

	def restore_company(self, previous):
		frappe.db.set_value("Company", self.company, previous)
		frappe.clear_document_cache("Company", self.company)

	def saved_gst_address(self, gstin: str, **fields) -> str:
		"""A buyer's saved address that already carries a GSTIN, as one saved in ERP would."""
		name = checkout.set_addresses({**INDIAN_ADDRESS, **fields})["billing_address"]["name"]
		frappe.db.set_value("Address", name, {"gstin": gstin, "gst_category": "Registered Regular"})
		return name

	def watch_portal(self):
		"""Switch portal access on and record every route India Compliance takes to the GST portal."""
		stack = ExitStack()
		self.addCleanup(stack.close)
		previous = set_gst_settings(GST_API_SETTINGS)
		self.addCleanup(set_gst_settings, previous)
		stack.enter_context(patch.dict(frappe.conf, {"ic_api_secret": "zz-test-secret"}))
		calls = {
			"party_lookup": stack.enter_context(
				patch(f"{IC}.overrides.party._get_gstin_info", return_value={})
			),
			"gstin_info": stack.enter_context(
				patch(f"{IC}.utils.gstin_info._get_gstin_info", return_value={})
			),
			"status": stack.enter_context(patch(f"{IC}.overrides.transaction.get_and_validate_gstin_status")),
			"request": stack.enter_context(
				patch(
					f"{IC}.api_classes.base.BaseAPI._make_request", side_effect=AssertionError("portal call")
				)
			),
			"enqueue": stack.enter_context(patch("commera.taxes.verification.frappe.enqueue")),
		}
		return calls

	def assert_no_portal_call(self, calls):
		for key in ("party_lookup", "gstin_info", "request"):
			calls[key].assert_not_called()
		self.assertEqual(gstin_checks(calls), [])
		looked_up = [call.args[0] for call in calls["status"].call_args_list if call.args and call.args[0]]
		self.assertEqual(looked_up, [], "India Compliance was asked to check a GSTIN status")


class TestNoPortalCallBeforeOrder(GstTestCase):
	def test_a_saved_billing_address_with_the_same_gstin_is_billed_without_it(self):
		self.fill_cart()
		saved = self.saved_gst_address(BUYER_GSTIN)
		calls = self.watch_portal()

		checkout.set_addresses(saved, business={"name": "ZZ Udyog Pvt Ltd", "tax_id": BUYER_GSTIN})

		self.assert_no_portal_call(calls)
		quotation = _get_cart_quotation()
		self.assertNotEqual(quotation.customer_address, saved)
		self.assertFalse(frappe.db.get_value("Address", quotation.customer_address, "gstin"))
		self.assertFalse(quotation.get("billing_address_gstin"))
		self.assertEqual(quotation.get(TAX_ID_FIELD), BUYER_GSTIN)
		# The saved address and the Customer stay as they were.
		self.assertEqual(frappe.db.get_value("Address", saved, "gstin"), BUYER_GSTIN)
		self.assertFalse(frappe.db.get_value("Customer", quotation.party_name, "gstin"))

	def test_a_shipping_address_with_another_gstin_triggers_no_lookup(self):
		self.fill_cart()
		shipping = self.saved_gst_address(OTHER_GSTIN, address_line1="5 Warehouse Lane")
		calls = self.watch_portal()

		checkout.set_addresses(INDIAN_ADDRESS, shipping, business={"name": "ZZ Udyog", "tax_id": BUYER_GSTIN})

		self.assert_no_portal_call(calls)
		quotation = _get_cart_quotation()
		self.assertEqual(quotation.shipping_address_name, shipping)
		self.assertFalse(quotation.get("billing_address_gstin"))

	def test_switching_addresses_and_dropping_business_details_triggers_no_lookup(self):
		self.fill_cart()
		first = self.saved_gst_address(BUYER_GSTIN)
		second = self.saved_gst_address(OTHER_GSTIN, address_line1="9 Brigade Road")
		calls = self.watch_portal()

		checkout.set_addresses(first, business={"name": "ZZ Udyog", "tax_id": BUYER_GSTIN})
		checkout.set_addresses(second, business={"name": "ZZ Udyog", "tax_id": BUYER_GSTIN})
		checkout.set_addresses(second)

		self.assert_no_portal_call(calls)
		quotation = _get_cart_quotation()
		self.assertFalse(quotation.get(TAX_ID_FIELD))
		self.assertFalse(frappe.db.get_value("Address", quotation.customer_address, "gstin"))

	def test_cached_cancellation_blocks_payment_without_a_portal_call(self):
		self.fill_cart()
		checkout.set_addresses(INDIAN_ADDRESS, business={"tax_id": BUYER_GSTIN})
		calls = self.watch_portal()
		frappe.get_doc(
			{
				"doctype": "GSTIN",
				"gstin": BUYER_GSTIN,
				"registration_date": "2021-01-01",
				"cancelled_date": "2022-01-01",
				"status": "Cancelled",
			}
		).insert(ignore_permissions=True)
		with self.assertRaisesRegex(frappe.ValidationError, "cancelled"):
			checkout.start_payment("Cash on Delivery")
		self.assert_no_portal_call(calls)

	def test_a_wrong_gstin_is_refused_offline(self):
		self.fill_cart()
		checkout.set_addresses(INDIAN_ADDRESS)
		calls = self.watch_portal()

		for gstin in ("29AABCU9603R1ZX", OTHER_GSTIN, SELLER_GSTIN):
			with self.subTest(gstin=gstin), self.assertRaises(frappe.ValidationError):
				checkout.set_addresses(INDIAN_ADDRESS, business={"name": "ZZ Udyog", "tax_id": gstin})

		self.assert_no_portal_call(calls)

	def test_a_returning_b2b_shopper_triggers_no_portal_call_on_new_cart_or_pickup(self):
		self.set_store_pickup(1)
		warehouse = self.create_pickup_warehouse(with_address=False)
		frappe.get_doc(
			{
				"doctype": "Address",
				"address_title": "ZZ Shop",
				"address_type": "Shop",
				"address_line1": "1 Shop Road",
				"city": "Bengaluru",
				"state": "Karnataka",
				"country": "India",
				"pincode": "560001",
				"links": [{"link_doctype": "Warehouse", "link_name": warehouse}],
			}
		).insert(ignore_permissions=True)
		self.fill_cart()
		saved = self.saved_gst_address(BUYER_GSTIN)
		frappe.db.set_value("Address", saved, "is_primary_address", 1)
		# Discard the first draft quotation so the shopper starts a fresh cart with that saved GSTIN address.
		frappe.delete_doc("Quotation", _get_cart_quotation().name, ignore_permissions=True, force=True)
		calls = self.watch_portal()

		self.fill_cart()
		self.assert_no_portal_call(calls)
		self.assertFalse(_get_cart_quotation().get("billing_address_gstin"))

		state = checkout.set_store_pickup(
			warehouse, business={"name": "ZZ Pickup Pvt Ltd", "tax_id": OTHER_GSTIN}
		)

		self.assert_no_portal_call(calls)
		quotation = _get_cart_quotation()
		self.assertFalse(quotation.customer_address)
		self.assertFalse(quotation.get("billing_address_gstin"))
		self.assertEqual(quotation.gst_category, "Unregistered")
		self.assertEqual(quotation.place_of_supply, "29-Karnataka")
		self.assertEqual(state["business"], {"name": "ZZ Pickup Pvt Ltd", "tax_id": OTHER_GSTIN})


class TestGstinAtConfirmation(GstTestCase):
	def make_order(self, tax_id: str, address_fields: dict | None = None, order_fields: dict | None = None):
		sales_order = make_cod_order(submit=False)
		address = frappe.get_doc(
			{
				"doctype": "Address",
				"address_title": "ZZ Buyer",
				"address_type": "Billing",
				**{
					key: value
					for key, value in INDIAN_ADDRESS.items()
					if key not in ("first_name", "last_name")
				},
				**(address_fields or {}),
				"links": [{"link_doctype": "Customer", "link_name": sales_order.customer}],
			}
		).insert(ignore_permissions=True)
		sales_order.db_set(
			{
				"customer_address": address.name,
				"shipping_address_name": address.name,
				NAME_FIELD: "ZZ Udyog Pvt Ltd",
				TAX_ID_FIELD: tax_id,
				**(order_fields or {}),
			},
			update_modified=False,
		)
		return sales_order.reload(), address.name

	def test_a_draft_cod_order_is_not_looked_up_and_confirmation_attaches_the_gstin(self):
		sales_order, address = self.make_order(BUYER_GSTIN)
		calls = self.watch_portal()

		sales_order.save()
		self.assert_no_portal_call(calls)
		self.assertFalse(sales_order.get("billing_address_gstin"))

		confirm_order(sales_order.name)

		sales_order.reload()
		self.assertEqual(sales_order.billing_address_gstin, BUYER_GSTIN)
		self.assertNotEqual(sales_order.customer_address, address)
		self.assertEqual(frappe.db.get_value("Address", sales_order.customer_address, "gstin"), BUYER_GSTIN)
		self.assertFalse(frappe.db.get_value("Address", address, "gstin"))
		self.assertFalse(frappe.db.get_value("Customer", sales_order.customer, "gstin"))
		calls["party_lookup"].assert_not_called()
		calls["request"].assert_not_called()

	def test_the_post_order_check_waits_for_the_commit(self):
		sales_order, _address = self.make_order(BUYER_GSTIN)
		calls = self.watch_portal()
		frappe.db.after_commit.reset()

		confirm_order(sales_order.name)
		self.assertEqual(gstin_checks(calls), [])

		frappe.db.after_commit.run()
		self.assertEqual(gstin_checks(calls), [sales_order.name])

	def test_a_foreign_tax_id_is_neither_attached_nor_looked_up(self):
		self.addCleanup(set_gst_settings, set_gst_settings({"enable_overseas_transactions": 1}))
		sales_order, address = self.make_order(
			"GB123456789",
			{"country": "United Kingdom", "state": "", "pincode": "SW1A 1AA", "city": "London"},
			# What checkout computes for a foreign address.
			{"place_of_supply": "96-Other Countries", "gst_category": "Overseas"},
		)
		calls = self.watch_portal()
		frappe.db.after_commit.reset()

		confirm_order(sales_order.name)
		frappe.db.after_commit.run()

		self.assert_no_portal_call(calls)
		sales_order.reload()
		self.assertEqual(sales_order.customer_address, address)
		self.assertFalse(sales_order.get("billing_address_gstin"))

	def test_a_business_pickup_order_attaches_gstin_on_confirmation_and_invoice(self):
		sales_order, personal_address = self.make_order(
			OTHER_GSTIN,
			order_fields={
				"custom_is_store_pickup": 1,
				"customer_address": None,
				"address_display": None,
				"shipping_address_name": None,
				"shipping_address": None,
				"place_of_supply": "29-Karnataka",
				"gst_category": "Unregistered",
			},
		)
		frappe.db.set_value("Address", personal_address, "is_primary_address", 1)
		calls = self.watch_portal()

		sales_order.save()
		self.assert_no_portal_call(calls)
		self.assertFalse(sales_order.customer_address)
		self.assertFalse(sales_order.get("billing_address_gstin"))

		confirm_order(sales_order.name)

		sales_order.reload()
		self.assertFalse(sales_order.customer_address)
		self.assertEqual(sales_order.billing_address_gstin, OTHER_GSTIN)
		self.assertEqual(sales_order.gst_category, "Registered Regular")
		self.assertEqual(sales_order.place_of_supply, "29-Karnataka")
		self.assertFalse(frappe.db.get_value("Address", personal_address, "gstin"))

		invoice = make_sales_invoice(sales_order.name, ignore_permissions=True)
		invoice.flags.ignore_permissions = True
		invoice.insert()
		invoice.submit()
		invoice.reload()
		self.assertFalse(invoice.customer_address)
		self.assertEqual(invoice.billing_address_gstin, OTHER_GSTIN)
		self.assertEqual(invoice.gst_category, "Registered Regular")
		document = get_invoice_document(invoice)
		self.assertEqual(document["customer_tax_id"], OTHER_GSTIN)
		self.assertEqual(document["billing"]["name"], "ZZ Udyog Pvt Ltd")

		from india_compliance.gst_india.utils.gstr_1.gstr_1_data import Category, GSTR1Invoices

		report = GSTR1Invoices({"company": invoice.company})
		rows = report.get_base_query().where(report.si.name == invoice.name).run(as_dict=True)
		self.assertTrue(rows)
		report.process_invoices(rows, bifurcate_hsn=False)
		self.assertEqual({row.invoice_category for row in rows}, {Category.B2B.value})

	def test_invoice_breakup_converts_cess_and_keeps_zero_rated_igst(self):
		row = {
			"HSN/SAC": "1234",
			"Taxable Amount": 8000,
			"IGST": {"tax_amount": 0, "tax_rate": 0},
			"CESS": {"tax_amount": 80},
			"CESS Non Advol": {"tax_amount": 40},
		}
		with patch(f"{IC}.utils.jinja.get_gst_breakup", return_value=[row]):
			context = india.get_invoice_gst_context(
				frappe._dict(company_gstin=SELLER_GSTIN, conversion_rate=80)
			)
		self.assertTrue(context["has_igst"])
		self.assertTrue(context["has_cess"])
		self.assertEqual(context["hsn_breakup"][0]["taxable_value"], 100)
		self.assertEqual(context["hsn_breakup"][0]["cess_amount"], 1.5)


class TestRegistrationPermission(GstTestCase):
	def make_store_manager(self) -> str:
		"""Can change store settings, but not the company or its addresses in ERP."""
		user = frappe.get_doc(
			{
				"doctype": "User",
				"email": f"zz-store-{frappe.generate_hash(length=6)}@example.com",
				"first_name": "ZZ Store",
				"send_welcome_email": 0,
				"roles": [{"role": "Website Manager"}],
			}
		).insert(ignore_permissions=True)
		return user.name

	def test_store_settings_alone_cannot_change_the_company_registration(self):
		frappe.set_user(self.make_store_manager())
		self.addCleanup(frappe.set_user, "Administrator")

		settings = taxes_api.get_tax_settings()
		self.assertFalse(settings["india"]["can_edit"])
		with self.assertRaises(frappe.PermissionError):
			taxes_api.save_tax_settings(gstin=test_taxes.make_gstin("29", "AAACZ9999Q"))
		with self.assertRaises(frappe.PermissionError):
			taxes_api.save_tax_settings(gst_status="unregistered")

		frappe.set_user("Administrator")
		self.assertEqual(frappe.db.get_value("Company", self.company, "gstin"), SELLER_GSTIN)

	def test_registered_company_cannot_apply_a_second_store_rate(self):
		settings = taxes_api.get_tax_settings()
		self.assertEqual(settings["status"], "regional")
		self.assertTrue(settings["gst_templates"])
		self.assertEqual(settings["erp_links"]["add_tax_rate"], "/app/item-tax-template/new")
		self.assertEqual(settings["erp_links"]["manage_taxes"], "/app/gst-india")
		with self.assertRaises(frappe.ValidationError):
			taxes_api.save_tax_settings(default_tax_template=settings["gst_templates"][0])

	def test_an_erp_user_can_change_it(self):
		self.assertTrue(taxes_api.get_tax_settings()["india"]["can_edit"])

		taxes_api.save_tax_settings(gst_status="composition")

		self.assertEqual(
			frappe.db.get_value("Company", self.company, "gst_category"), "Registered Composition"
		)

	def test_address_writer_without_company_permission_cannot_change_company_gst_address(self):
		user = frappe.get_doc(
			{
				"doctype": "User",
				"email": f"zz-addr-{frappe.generate_hash(length=6)}@example.com",
				"first_name": "ZZ Addr",
				"send_welcome_email": 0,
				"roles": [{"role": "Website Manager"}, {"role": "Sales User"}],
			}
		).insert(ignore_permissions=True)
		first_address = taxes_api.get_tax_settings()["india"]["company_address"]
		frappe.set_user(user.name)
		self.addCleanup(frappe.set_user, "Administrator")

		self.assertFalse(taxes_api.get_tax_settings()["india"]["can_edit"])
		self.assertFalse(taxes_api.get_tax_settings()["india"]["can_add_address"])
		with self.assertRaises(frappe.PermissionError):
			taxes_api.save_company_gst_address(
				address_line1="99 Unauthorized Rd", city="Bengaluru", state="Karnataka", pincode="560001"
			)
		with self.assertRaises(frappe.PermissionError):
			taxes_api.save_tax_settings(company_address=first_address)
		with self.assertRaises(frappe.PermissionError):
			taxes_api.save_tax_settings(prices_include_tax="Yes", gst_status="unregistered")
		self.assertFalse(frappe.db.get_single_value("Commera Settings", "prices_include_tax"))

	def test_selecting_and_adding_a_company_address_makes_it_active(self):
		first = taxes_api.get_tax_settings()["india"]["company_address"]

		added = taxes_api.save_company_gst_address(
			address_line1="22 Second Branch Rd", city="Bengaluru", state="Karnataka", pincode="560003"
		)
		second = added["india"]["company_address"]
		self.assertNotEqual(second, first)

		switched = taxes_api.save_tax_settings(company_address=first)
		self.assertEqual(switched["india"]["company_address"], first)

	def test_registering_without_a_gstin_raises_instead_of_silently_reverting(self):
		taxes_api.save_tax_settings(gst_status="unregistered")
		self.assertEqual(taxes_api.get_tax_settings()["india"]["gst_status"], "unregistered")

		with self.assertRaises(frappe.ValidationError):
			taxes_api.save_tax_settings(gst_status="registered")

		saved = taxes_api.save_tax_settings(gst_status="registered", gstin=SELLER_GSTIN)
		self.assertEqual(saved["india"]["gst_status"], "registered")
		self.assertEqual(saved["india"]["gstin"], SELLER_GSTIN)


class TestGstCart(GstTestCase):
	def setUp(self):
		super().setUp()
		if not service.india_templates(self.company):
			self.skipTest("India Compliance made no GST templates for the test company.")

	def test_an_intra_state_buyer_sees_one_gst_line_over_cgst_and_sgst(self):
		self.fill_cart()

		state = checkout.set_addresses(INDIAN_ADDRESS)

		added = state["summary"]["tax_summary"]["added"]
		self.assertEqual(added["label"], "GST")
		self.assertEqual(sorted(line["label"][:4] for line in added["lines"]), ["CGST", "SGST"])

	def test_an_inter_state_buyer_pays_igst(self):
		self.fill_cart()

		state = checkout.set_addresses(
			{**INDIAN_ADDRESS, "state": "Maharashtra", "city": "Pune", "pincode": "411001"}
		)

		added = state["summary"]["tax_summary"]["added"]
		self.assertEqual([line["label"][:4] for line in added["lines"]], ["IGST"])
		self.assertEqual(_get_cart_quotation().place_of_supply, "27-Maharashtra")
