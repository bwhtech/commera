# Copyright (c) 2026, company@bwhstudios.com and Contributors

from unittest.mock import patch

import frappe
from frappe.model.naming import NamingSeries
from frappe.tests import IntegrationTestCase

from commera.orders.naming import (
	FIRST_ORDER_NUMBER,
	RETURN_SERIES,
	TRANSACTION_SERIES,
	add_naming_series,
	get_series_options,
)
from commera.tests.test_admin_orders import (
	credit_note_against_invoice,
	invoice_against_order,
	make_test_sales_order,
	return_against_order,
)

GST_INVOICE_NUMBER_LIMIT = 16


class TestTransactionNamingSeries(IntegrationTestCase):
	def setUp(self):
		add_naming_series()
		self.addCleanup(clear_naming_cache)

	def test_each_transaction_defaults_to_commera_series_and_keeps_erpnext_series(self):
		for doctype, series in TRANSACTION_SERIES.items():
			field = frappe.get_meta(doctype).get_field("naming_series")
			options = field.options.split("\n")
			self.assertEqual(field.default, series, doctype)
			self.assertTrue(any(option not in (series, RETURN_SERIES.get(doctype)) for option in options))

	def test_order_invoice_and_returns_are_named_from_commera_series(self):
		sales_order = make_test_sales_order()
		invoice = invoice_against_order(sales_order)
		credit_note = credit_note_against_invoice(invoice)
		delivery_return = return_against_order(make_test_sales_order())

		self.assertRegex(sales_order.name, r"^ORD-\d{5}$")
		self.assertGreaterEqual(int(sales_order.name.split("-")[1]), FIRST_ORDER_NUMBER)
		self.assertRegex(invoice.name, r"^INV-[\d-]+-\d{4}$")
		self.assertRegex(credit_note.name, r"^CN-[\d-]+-\d{4}$")
		self.assertRegex(delivery_return.name, r"^DNR-\d{5}$")
		for name in (invoice.name, credit_note.name):
			self.assertLessEqual(len(name), GST_INVOICE_NUMBER_LIMIT)

	def test_indian_fiscal_year_invoice_number_fits_gst_limit(self):
		invoice = frappe._dict(doctype="Sales Invoice", posting_date="2026-12-09", company=None)
		with patch("erpnext.accounts.utils.get_fiscal_year", return_value=("26-27",)):
			name = NamingSeries(TRANSACTION_SERIES["Sales Invoice"]).get_preview(invoice)[0]

		self.assertEqual(name, "INV-26-27-0001")
		self.assertLessEqual(len(name), GST_INVOICE_NUMBER_LIMIT)

	def test_a_store_owner_default_is_not_overwritten(self):
		naming_settings = frappe.get_single("Document Naming Settings")
		options = get_series_options("Sales Order").split("\n")
		owner_choice = next(option for option in options if option != TRANSACTION_SERIES["Sales Order"])
		reordered = [owner_choice, *(option for option in options if option != owner_choice)]
		naming_settings.set_series_options_in_meta("Sales Order", "\n".join(reordered))
		self.addCleanup(naming_settings.set_series_options_in_meta, "Sales Order", "\n".join(options))

		add_naming_series()

		self.assertEqual(frappe.get_meta("Sales Order").get_field("naming_series").default, owner_choice)


def clear_naming_cache():
	for doctype in TRANSACTION_SERIES:
		frappe.clear_cache(doctype=doctype)
