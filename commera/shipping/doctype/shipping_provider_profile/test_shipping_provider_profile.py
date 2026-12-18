# Copyright (c) 2026, Build With Hussain and Contributors
# See license.txt

import frappe
from frappe.tests import IntegrationTestCase

from commera.shipping.providers import OFFLINE_SETTINGS_DOCTYPE, get_provider

PROFILE = "Shipping Provider Profile"
FIELD = "custom_shipping_provider"


class TestShippingProviderProfile(IntegrationTestCase):
	def insert_row(self, doctype, **values):
		name = f"_Test Rename {frappe.generate_hash(length=8)}"
		table = frappe.qb.DocType(doctype)
		frappe.qb.into(table).columns("name", *values).insert(name, *values.values()).run()
		return name

	def test_a_rename_follows_the_profile_on_quotes_orders_and_shipments(self):
		old = frappe.get_doc(
			{
				"doctype": PROFILE,
				"__newname": "_Test Rename Old",
				"provider_settings": OFFLINE_SETTINGS_DOCTYPE,
			}
		).insert()
		quotation = self.insert_row("Quotation", **{FIELD: old.name})
		order = self.insert_row("Sales Order", **{FIELD: old.name})
		shipment = self.insert_row("Shipment", **{FIELD: old.name, "service_provider": old.name})

		new = frappe.rename_doc(PROFILE, old.name, "_Test Rename New")

		self.assertEqual(frappe.db.get_value("Quotation", quotation, FIELD), new)
		self.assertEqual(frappe.db.get_value("Sales Order", order, FIELD), new)
		self.assertEqual(frappe.db.get_value("Shipment", shipment, [FIELD, "service_provider"]), (new, new))
		self.assertTrue(get_provider(frappe.db.get_value("Sales Order", order, FIELD)))
