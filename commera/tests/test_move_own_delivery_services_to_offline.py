# Copyright (c) 2026, company@bwhstudios.com and Contributors

import frappe
from frappe.tests import IntegrationTestCase

from commera.patches.move_own_delivery_services_to_offline import execute
from commera.shipping.pricing import get_charge_amount
from commera.shipping.providers import get_offline_profile
from commera.tests.test_admin_delivery_options import (
	AFTERSHIP_PROFILE,
	AFTERSHIP_SETTINGS,
	create_provider_profile,
)
from commera.tests.test_delivery_option_charges import make_service, make_store_rule, set_store_rule

CART = {"base_net_total": 650}


def make_providerless_service(title: str, **values) -> str:
	name = make_service(title, **values)
	frappe.db.set_value("Shipping Service", name, "provider", None)
	return name


def get_bands(rule_name: str, shipping_service: str) -> list[tuple]:
	return [
		(band.from_value, band.to_value, band.shipping_amount)
		for band in frappe.get_doc("Shipping Rule", rule_name).conditions
		if band.shipping_service == shipping_service
	]


class TestMoveOwnDeliveryServicesToOffline(IntegrationTestCase):
	def setUp(self):
		self.addCleanup(set_store_rule, frappe.db.get_single_value("Commera Settings", "shipping_rule"))
		suffix = frappe.generate_hash(length=6)
		self.banded = make_providerless_service(f"_Test Offline Banded {suffix}")
		self.flat = make_providerless_service(f"_Test Offline Flat {suffix}", backup_charge=35)
		provider = create_provider_profile(AFTERSHIP_PROFILE, AFTERSHIP_SETTINGS)
		self.live = (
			frappe.get_doc(
				{
					"doctype": "Shipping Service",
					"title": f"_Test Offline Live {suffix}",
					"provider": provider,
					"courier_choice": "One courier",
					"service_code": "acc-1|express",
				}
			)
			.insert()
			.name
		)
		frappe.db.set_value("Shipping Service", self.live, "courier_choice", "Cheapest")
		self.store_rule = make_store_rule(
			[
				{"shipping_service": self.banded, "from_value": 0, "to_value": 499.99, "shipping_amount": 80},
				{"shipping_service": self.banded, "from_value": 500, "to_value": 0, "shipping_amount": 40},
			]
		).name

	def test_a_service_with_no_provider_moves_to_offline(self):
		execute()

		offline = get_offline_profile()
		self.assertEqual(frappe.db.get_value("Shipping Service", self.banded, "provider"), offline)
		self.assertEqual(frappe.db.get_value("Shipping Service", self.flat, "provider"), offline)

	def test_an_offline_service_keeps_its_rule_rows_and_price(self):
		before = get_charge_amount(self.banded, CART, shipping_rule=self.store_rule)

		execute()

		self.assertEqual(get_bands(self.store_rule, self.banded), [(0, 499.99, 80), (500, 0, 40)])
		self.assertEqual(get_charge_amount(self.banded, CART, shipping_rule=self.store_rule), before)

	def test_a_backup_charge_becomes_a_rule_row_from_zero(self):
		execute()

		self.assertEqual(get_bands(self.store_rule, self.flat), [(0, 0, 35)])
		self.assertEqual(get_charge_amount(self.flat, CART, shipping_rule=self.store_rule), 35)

	def test_a_carrier_service_with_a_code_keeps_booking_that_courier(self):
		execute()

		self.assertEqual(
			frappe.db.get_value("Shipping Service", self.live, ["provider", "courier_choice"]),
			(AFTERSHIP_PROFILE, "One courier"),
		)
