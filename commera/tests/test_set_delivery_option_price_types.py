# Copyright (c) 2026, company@bwhstudios.com and Contributors

import frappe
from frappe.tests import IntegrationTestCase

from commera.patches.set_delivery_option_price_types import execute
from commera.shipping.pricing import get_charge_amount
from commera.tests.test_admin_delivery_options import (
	AFTERSHIP_PROFILE,
	AFTERSHIP_SETTINGS,
	create_provider_profile,
)
from commera.tests.test_delivery_option_charges import make_service, make_store_rule, set_store_rule

CART = {"base_net_total": 650}


def get_option(name: str) -> dict:
	return frappe.db.get_value(
		"Shipping Service", name, ["price_type", "courier_choice", "service_code"], as_dict=True
	)


def get_bands(rule_name: str, shipping_service: str) -> list[tuple]:
	return [
		(band.from_value, band.to_value, band.shipping_amount)
		for band in frappe.get_doc("Shipping Rule", rule_name).conditions
		if band.shipping_service == shipping_service
	]


class TestSetDeliveryOptionPriceTypes(IntegrationTestCase):
	def setUp(self):
		self.addCleanup(set_store_rule, frappe.db.get_single_value("Commera Settings", "shipping_rule"))
		suffix = frappe.generate_hash(length=6)
		self.banded = make_service(f"_Test Patch Banded {suffix}")
		self.flat = make_service(f"_Test Patch Flat {suffix}", backup_charge=35)
		provider = create_provider_profile(AFTERSHIP_PROFILE, AFTERSHIP_SETTINGS)
		self.live = (
			frappe.get_doc(
				{
					"doctype": "Shipping Service",
					"title": f"_Test Patch Live {suffix}",
					"provider": provider,
					"service_code": "acc-1|express",
				}
			)
			.insert()
			.name
		)
		self.store_rule = make_store_rule(
			[
				{"shipping_service": self.banded, "from_value": 0, "to_value": 500, "shipping_amount": 80},
				{"shipping_service": self.banded, "from_value": 500, "to_value": 0, "shipping_amount": 40},
			]
		).name

	def test_an_option_with_steps_prices_by_order_value_and_keeps_them(self):
		before = get_charge_amount(self.banded, CART, shipping_rule=self.store_rule)

		execute()

		self.assertEqual(get_option(self.banded).price_type, "Order value")
		self.assertEqual(get_bands(self.store_rule, self.banded), [(0, 500, 80), (500, 0, 40)])
		self.assertEqual(get_charge_amount(self.banded, CART, shipping_rule=self.store_rule), before)

	def test_a_provider_option_without_steps_becomes_one_live_courier(self):
		execute()

		option = get_option(self.live)
		self.assertEqual((option.price_type, option.courier_choice), ("Live", "One courier"))
		self.assertEqual(option.service_code, "acc-1|express")

	def test_a_backup_charge_becomes_one_flat_step_at_the_same_price(self):
		before = get_charge_amount(self.flat, CART, shipping_rule=self.store_rule)

		execute()

		self.assertEqual(get_option(self.flat).price_type, "Flat")
		self.assertEqual(get_bands(self.store_rule, self.flat), [(0, 0, 35)])
		self.assertEqual(get_charge_amount(self.flat, CART, shipping_rule=self.store_rule), before)

	def test_a_store_without_a_rule_gets_one_for_its_flat_options(self):
		set_store_rule(None)

		execute()

		store_rule = frappe.db.get_single_value("Commera Settings", "shipping_rule")
		self.assertTrue(store_rule)
		self.assertEqual(get_bands(store_rule, self.flat), [(0, 0, 35)])
