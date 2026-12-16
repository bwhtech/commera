# Copyright (c) 2026, company@bwhstudios.com and Contributors
# See license.txt


import frappe
from frappe.tests import IntegrationTestCase

from commera.api.admin.delivery_options import (
	delete_delivery_option,
	delete_shipping_rule_row,
	get_delivery_options,
	save_delivery_option,
	save_shipping_rule_row,
	toggle_delivery_option,
)
from commera.shipping.providers import get_offline_profile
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


def find_rule_row(screen, shipping_service, from_value):
	return next(
		row
		for row in screen["rule_rows"]
		if row["shipping_service"] == shipping_service and row["from_value"] == from_value
	)


ORDER_VALUE_STEPS = [
	{"from_value": 1500, "shipping_amount": 0},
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
		self.offline = get_offline_profile()
		make_store_rule([])

	def create_live_option(self, title, **values):
		return save_delivery_option(
			values={
				"title": title,
				"courier_choice": "One courier",
				"provider": self.provider,
				"service_code": f"acc-1|{frappe.scrub(title)}",
				"backup_charge": 100,
				**values,
			}
		)

	def create_offline_option(self, title, steps=ORDER_VALUE_STEPS, **values):
		screen = save_delivery_option(values={"title": title, "provider": self.offline, **values})
		for step in steps:
			screen = save_shipping_rule_row(values={"shipping_service": title, **step})
		return screen

	def test_saved_rate_preview_includes_free_bands_and_excludes_carriers(self):
		from commera.api.admin.delivery_options import preview_delivery

		self.create_offline_option("_Test Estimate")
		self.create_live_option("_Test Carrier")
		for subtotal, expected in ((499, 80), (500, 40), (1500, 0)):
			prices = {row["title"]: row["amount"] for row in preview_delivery("India", subtotal)}
			self.assertEqual(prices["_Test Estimate"], expected)
			self.assertNotIn("_Test Carrier", prices)

	def test_screen_lists_options_and_the_rule_rows_that_price_them(self):
		self.create_offline_option("_Test List Local", carrier="Ravi Transport", delivery_time="1-2 days")

		screen = get_delivery_options()

		option = find_option(screen, "_Test List Local")
		self.assertEqual(option["provider"], self.offline)
		self.assertFalse(option["is_live"])
		self.assertEqual(option["carrier"], "Ravi Transport")
		self.assertEqual(option["delivery_time"], "1-2 days")
		self.assertEqual(
			[
				row["from_value"]
				for row in screen["rule_rows"]
				if row["shipping_service"] == "_Test List Local"
			],
			[0, 500, 1500],
		)
		self.assertEqual(screen["offline_provider"], self.offline)
		self.assertIn("currency", screen)
		self.assertIn(self.offline, screen["providers"])

	def test_a_service_saved_without_a_provider_is_offline(self):
		screen = save_delivery_option(values={"title": "_Test No Provider"})

		self.assertEqual(find_option(screen, "_Test No Provider")["provider"], self.offline)

	def test_a_carrier_service_is_live(self):
		screen = self.create_live_option("_Test Is Live")

		self.assertTrue(find_option(screen, "_Test Is Live")["is_live"])

	def test_each_row_runs_up_to_just_below_the_next_row_of_its_service(self):
		self.create_offline_option("_Test Steps Local")

		self.assertEqual(
			get_store_bands("_Test Steps Local"),
			[(0, 499.99, 80, 0), (500, 1499.99, 40, 0), (1500, 0, 0, 1)],
		)

	def test_rows_of_another_service_do_not_end_a_row(self):
		self.create_offline_option("_Test Own Rows A")
		self.create_offline_option("_Test Own Rows B", steps=[{"from_value": 100, "shipping_amount": 49}])

		self.assertEqual(get_store_bands("_Test Own Rows B"), [(100, 0, 49, 0)])
		self.assertEqual(get_store_bands("_Test Own Rows A")[0], (0, 499.99, 80, 0))

	def test_editing_a_row_moves_its_boundary(self):
		screen = self.create_offline_option("_Test Edit Row")
		row = find_rule_row(screen, "_Test Edit Row", 500)

		save_shipping_rule_row(
			name=row["name"],
			values={"shipping_service": "_Test Edit Row", "from_value": 700, "shipping_amount": 30},
		)

		self.assertEqual(
			get_store_bands("_Test Edit Row"),
			[(0, 699.99, 80, 0), (700, 1499.99, 30, 0), (1500, 0, 0, 1)],
		)

	def test_moving_a_row_to_another_service_rebuilds_both(self):
		screen = self.create_offline_option("_Test Move From")
		self.create_offline_option("_Test Move To", steps=[{"from_value": 0, "shipping_amount": 99}])
		row = find_rule_row(screen, "_Test Move From", 1500)

		save_shipping_rule_row(
			name=row["name"],
			values={"shipping_service": "_Test Move To", "from_value": 1000, "shipping_amount": 0},
		)

		self.assertEqual(get_store_bands("_Test Move From"), [(0, 499.99, 80, 0), (500, 0, 40, 0)])
		self.assertEqual(get_store_bands("_Test Move To"), [(0, 999.99, 99, 0), (1000, 0, 0, 1)])

	def test_deleting_a_row_lets_the_previous_one_run_on(self):
		screen = self.create_offline_option("_Test Delete Row")

		screen = delete_shipping_rule_row(find_rule_row(screen, "_Test Delete Row", 1500)["name"])

		self.assertEqual(get_store_bands("_Test Delete Row"), [(0, 499.99, 80, 0), (500, 0, 40, 0)])

	def test_a_zero_charge_row_is_free(self):
		self.create_offline_option("_Test Free Row", steps=[{"from_value": 0, "shipping_amount": 0}])

		self.assertEqual(get_store_bands("_Test Free Row"), [(0, 0, 0, 1)])

	def test_a_row_for_a_live_service_is_kept(self):
		self.create_live_option("_Test Live Row")

		save_shipping_rule_row(
			values={"shipping_service": "_Test Live Row", "from_value": 0, "shipping_amount": 60}
		)

		self.assertEqual(get_store_bands("_Test Live Row"), [(0, 0, 60, 0)])

	def test_the_first_row_creates_the_store_rule(self):
		set_store_rule(None)

		self.create_offline_option("_Test First Rule", steps=[{"from_value": 0, "shipping_amount": 49}])

		rule = frappe.get_doc(
			"Shipping Rule", frappe.db.get_single_value("Commera Settings", "shipping_rule")
		)
		self.assertEqual(rule.calculate_based_on, "Net Total")
		self.assertEqual(rule.shipping_rule_type, "Selling")
		self.assertEqual(get_store_bands("_Test First Rule"), [(0, 0, 49, 0)])

	def test_a_service_does_not_create_a_store_rule(self):
		set_store_rule(None)

		self.create_live_option("_Test Live No Rule")

		self.assertFalse(frappe.db.get_single_value("Commera Settings", "shipping_rule"))

	def test_two_rows_from_the_same_total_are_refused(self):
		self.assertRaises(
			frappe.ValidationError,
			self.create_offline_option,
			"_Test Same From",
			steps=[{"from_value": 0, "shipping_amount": 80}, {"from_value": 0, "shipping_amount": 40}],
		)

	def test_a_row_needs_a_service(self):
		self.assertRaises(
			frappe.ValidationError, save_shipping_rule_row, values={"from_value": 0, "shipping_amount": 40}
		)

	def test_a_weight_store_rule_is_not_given_order_value_rows(self):
		rule = make_store_rule([])
		rule.db_set("calculate_based_on", "Net Weight")

		self.assertRaises(frappe.ValidationError, self.create_offline_option, "_Test Weight Rule")

	def test_moving_a_service_offline_drops_its_courier_id(self):
		self.create_live_option("_Test Go Offline", carrier="Blue Dart")

		screen = save_delivery_option(name="_Test Go Offline", values={"provider": self.offline})

		option = find_option(screen, "_Test Go Offline")
		self.assertEqual(option["provider"], self.offline)
		self.assertIsNone(option["service_code"])
		self.assertEqual(option["carrier"], "Blue Dart")

	def test_a_courier_picked_from_quotes_drops_the_pinned_one(self):
		self.create_live_option("_Test Pick Courier")

		screen = save_delivery_option(name="_Test Pick Courier", values={"courier_choice": "Fastest"})

		self.assertIsNone(find_option(screen, "_Test Pick Courier")["service_code"])

	def test_editing_a_service_leaves_its_rows_alone(self):
		self.create_offline_option("_Test Keep Rows")

		save_delivery_option(name="_Test Keep Rows", values={"delivery_time": "Next day"})

		self.assertEqual(len(get_store_bands("_Test Keep Rows")), 3)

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
		self.create_live_option("_Test Toggle Unbookable", enabled=0, service_code="")

		self.assertRaises(frappe.ValidationError, toggle_delivery_option, "_Test Toggle Unbookable", 1)

	def test_delete_removes_the_option_and_its_rows(self):
		self.create_offline_option("_Test Delete Local")

		screen = delete_delivery_option("_Test Delete Local")

		self.assertIsNone(find_option(screen, "_Test Delete Local"))
		self.assertFalse(frappe.db.exists("Shipping Service", "_Test Delete Local"))
		self.assertEqual(get_store_bands("_Test Delete Local"), [])
