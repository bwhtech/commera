# Copyright (c) 2026, company@bwhstudios.com and Contributors
# See license.txt

"""The dashboard Delivery Options API: managing Shipping Services and their prices without opening Desk."""

import frappe
from frappe.tests import IntegrationTestCase

from commera.api.admin.delivery_options import (
	delete_delivery_option,
	get_delivery_options,
	save_delivery_option,
	toggle_delivery_option,
)
from commera.tests.test_delivery_option_charges import make_store_rule, set_store_rule

AFTERSHIP_SETTINGS = "AfterShip Shipping Settings"
AFTERSHIP_PROFILE = "_Test Delivery AfterShip"


def create_provider_profile(name: str, provider_settings: str, enabled: int = 1) -> str:
	if not frappe.db.exists("Shipping Provider Profile", name):
		frappe.get_doc(
			{
				"doctype": "Shipping Provider Profile",
				"__newname": name,
				"provider_settings": provider_settings,
				"enabled": enabled,
			}
		).insert()
	return name


def find_option(screen, title):
	return next((option for option in screen["options"] if option["title"] == title), None)


def get_store_bands(shipping_service: str | None = None) -> list[tuple]:
	rule = frappe.get_doc("Shipping Rule", frappe.db.get_single_value("Commera Settings", "shipping_rule"))
	return [
		(band.from_value, band.to_value, band.shipping_amount, band.free_shipping)
		for band in sorted(rule.conditions, key=lambda band: band.from_value)
		if band.shipping_service == shipping_service
	]


ORDER_VALUE_STEPS = [
	{"from_value": 1500, "shipping_amount": 0, "free_shipping": 1},
	{"from_value": 0, "shipping_amount": 80},
	{"from_value": 500, "shipping_amount": 40},
]


class TestAdminDeliveryOptions(IntegrationTestCase):
	# Frappe rolls a test run back per class, so each case uses its own titles; sharing them would make
	# one case's inserts another's pre-existing row.

	def setUp(self):
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(frappe.db.rollback)
		self.addCleanup(frappe.clear_cache)
		self.addCleanup(set_store_rule, frappe.db.get_single_value("Commera Settings", "shipping_rule"))

		frappe.set_user("Administrator")
		self.provider = create_provider_profile(AFTERSHIP_PROFILE, AFTERSHIP_SETTINGS)
		make_store_rule([])

	def create_live_option(self, title, **values):
		return save_delivery_option(
			values={
				"title": title,
				"price_type": "Live",
				"courier_choice": "One courier",
				"provider": self.provider,
				"service_code": f"acc-1|{frappe.scrub(title)}",
				"backup_charge": 100,
				**values,
			}
		)

	def create_priced_option(self, title, price_type="Order value", steps=ORDER_VALUE_STEPS, **values):
		return save_delivery_option(
			values={"title": title, "price_type": price_type, **values}, price_steps=steps
		)

	def test_screen_lists_every_option_with_its_price_steps(self):
		self.create_priced_option("_Test List Local", carrier="Ravi Transport", delivery_time="1-2 days")

		screen = get_delivery_options()

		option = find_option(screen, "_Test List Local")
		self.assertEqual(option["price_type"], "Order value")
		self.assertEqual(option["carrier"], "Ravi Transport")
		self.assertEqual(option["delivery_time"], "1-2 days")
		self.assertEqual([step["from_value"] for step in option["price_steps"]], [0, 500, 1500])
		self.assertIn("currency", screen)
		self.assertIn("providers", screen)

	def test_order_value_steps_run_up_to_just_below_the_next_step(self):
		self.create_priced_option("_Test Steps Local")

		self.assertEqual(
			get_store_bands("_Test Steps Local"),
			[(0, 499.99, 80, 0), (500, 1499.99, 40, 0), (1500, 0, 0, 1)],
		)

	def test_saving_replaces_only_its_own_steps(self):
		self.create_priced_option("_Test Own Steps A")
		self.create_priced_option("_Test Own Steps B", price_type="Flat", steps=[{"shipping_amount": 49}])

		save_delivery_option(
			name="_Test Own Steps A",
			values={"price_type": "Order value"},
			price_steps=[{"from_value": 0, "shipping_amount": 60}],
		)

		self.assertEqual(get_store_bands("_Test Own Steps A"), [(0, 0, 60, 0)])
		self.assertEqual(get_store_bands("_Test Own Steps B"), [(0, 0, 49, 0)])

	def test_flat_is_one_step_from_zero(self):
		self.create_priced_option(
			"_Test Flat Standard", price_type="Flat", steps=[{"from_value": 300, "shipping_amount": 49}]
		)

		self.assertEqual(get_store_bands("_Test Flat Standard"), [(0, 0, 49, 0)])

	def test_a_free_step_charges_no_amount(self):
		self.create_priced_option(
			"_Test Flat Free", price_type="Flat", steps=[{"shipping_amount": 30, "free_shipping": 1}]
		)

		self.assertEqual(get_store_bands("_Test Flat Free"), [(0, 0, 0, 1)])

	def test_live_keeps_no_steps_and_drops_the_ones_it_had(self):
		self.create_priced_option("_Test Live Later")

		save_delivery_option(
			name="_Test Live Later",
			values={"price_type": "Live", "courier_choice": "Cheapest", "provider": self.provider},
			price_steps=ORDER_VALUE_STEPS,
		)

		self.assertEqual(get_store_bands("_Test Live Later"), [])
		self.assertEqual(
			frappe.db.get_value("Shipping Service", "_Test Live Later", "provider"), self.provider
		)

	def test_the_first_priced_option_creates_the_store_rule(self):
		set_store_rule(None)

		self.create_priced_option("_Test First Rule", price_type="Flat", steps=[{"shipping_amount": 49}])

		rule = frappe.get_doc(
			"Shipping Rule", frappe.db.get_single_value("Commera Settings", "shipping_rule")
		)
		self.assertEqual(rule.calculate_based_on, "Net Total")
		self.assertEqual(rule.shipping_rule_type, "Selling")
		self.assertEqual(get_store_bands("_Test First Rule"), [(0, 0, 49, 0)])

	def test_a_live_option_does_not_create_a_store_rule(self):
		set_store_rule(None)

		self.create_live_option("_Test Live No Rule")

		self.assertFalse(frappe.db.get_single_value("Commera Settings", "shipping_rule"))

	def test_two_steps_from_the_same_total_are_refused(self):
		self.assertRaises(
			frappe.ValidationError,
			self.create_priced_option,
			"_Test Same From",
			steps=[{"from_value": 0, "shipping_amount": 80}, {"from_value": 0, "shipping_amount": 40}],
		)

	def test_order_value_without_steps_is_refused(self):
		self.assertRaises(frappe.ValidationError, self.create_priced_option, "_Test No Steps", steps=[])

	def test_a_weight_store_rule_is_not_given_order_value_steps(self):
		rule = make_store_rule([])
		rule.db_set("calculate_based_on", "Net Weight")

		self.assertRaises(frappe.ValidationError, self.create_priced_option, "_Test Weight Rule")

	def test_switching_off_live_drops_the_provider_and_keeps_delivered_by(self):
		self.create_live_option("_Test Own Delivery", carrier="Blue Dart")

		screen = save_delivery_option(
			name="_Test Own Delivery",
			values={"price_type": "Flat"},
			price_steps=[{"shipping_amount": 70}],
		)

		option = find_option(screen, "_Test Own Delivery")
		self.assertFalse(option["provider"])
		self.assertIsNone(option["service_code"])
		self.assertEqual(option["carrier"], "Blue Dart")

	def test_a_courier_picked_from_quotes_drops_the_pinned_one(self):
		self.create_live_option("_Test Pick Courier")

		screen = save_delivery_option(name="_Test Pick Courier", values={"courier_choice": "Fastest"})

		self.assertIsNone(find_option(screen, "_Test Pick Courier")["service_code"])

	def test_edit_without_steps_leaves_them_alone(self):
		self.create_priced_option("_Test Keep Steps")

		save_delivery_option(name="_Test Keep Steps", values={"delivery_time": "Next day"})

		self.assertEqual(len(get_store_bands("_Test Keep Steps")), 3)

	def test_edit_accepting_the_unchanged_title_is_not_a_rename(self):
		"""The editor posts back every field it rendered, title included."""
		self.create_live_option("_Test Same Title")

		screen = save_delivery_option(
			name="_Test Same Title", values={"title": "_Test Same Title", "handling_fee": 10}
		)

		self.assertEqual(find_option(screen, "_Test Same Title")["handling_fee"], 10)

	def test_edit_refuses_to_rename_an_option(self):
		"""Sales Order.custom_delivery_option stores the title, so a rename orphans placed orders."""
		self.create_live_option("_Test Rename Express")

		self.assertRaises(
			frappe.ValidationError,
			save_delivery_option,
			name="_Test Rename Express",
			values={"title": "_Test Renamed Express"},
		)
		self.assertTrue(frappe.db.exists("Shipping Service", "_Test Rename Express"))
		self.assertFalse(frappe.db.exists("Shipping Service", "_Test Renamed Express"))

	def test_save_refuses_a_fieldname_the_screen_does_not_render(self):
		self.assertRaises(
			frappe.ValidationError, save_delivery_option, values={"title": "_Test Bad", "owner": "x@y.com"}
		)

	def test_enabled_options_are_listed_before_disabled_ones(self):
		self.create_live_option("_Test A Switched Off", enabled=0)
		screen = self.create_live_option("_Test Z Switched On")

		titles = [option["title"] for option in screen["options"]]
		self.assertLess(titles.index("_Test Z Switched On"), titles.index("_Test A Switched Off"))

	def test_toggle_offers_and_withdraws_an_option(self):
		self.create_live_option("_Test Toggle Express")

		screen = toggle_delivery_option("_Test Toggle Express", 0)
		self.assertEqual(find_option(screen, "_Test Toggle Express")["enabled"], 0)

		screen = toggle_delivery_option("_Test Toggle Express", 1)
		self.assertEqual(find_option(screen, "_Test Toggle Express")["enabled"], 1)

	def test_toggle_runs_the_doctypes_own_validation(self):
		"""One pinned courier with no id cannot be booked, so enabling it has to fail here."""
		self.create_live_option("_Test Toggle Unbookable", enabled=0, service_code="")

		self.assertRaises(frappe.ValidationError, toggle_delivery_option, "_Test Toggle Unbookable", 1)

	def test_delete_removes_the_option_and_its_steps(self):
		self.create_priced_option("_Test Delete Local")

		screen = delete_delivery_option("_Test Delete Local")

		self.assertIsNone(find_option(screen, "_Test Delete Local"))
		self.assertFalse(frappe.db.exists("Shipping Service", "_Test Delete Local"))
		self.assertEqual(get_store_bands("_Test Delete Local"), [])
