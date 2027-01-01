# Copyright (c) 2026, company@bwhstudios.com and Contributors

import frappe
from frappe.tests import IntegrationTestCase
from frappe.translate import print_language
from frappe.utils import add_days, get_datetime, getdate, now_datetime

from commera.api.admin.fulfilment import mark_package_delivered, mark_package_not_delivered
from commera.api.admin.orders import order_return_options
from commera.api.admin.settings import get_tab_settings, save_tab_settings
from commera.emails.notifications import EMAIL_CONTEXT, get_order_context, render_customer_email
from commera.orders.delivery_dates import record_delivery
from commera.orders.packages import read_order_packages
from commera.orders.return_window import get_last_return_date
from commera.orders.returns import can_return, read_return_windows, return_items
from commera.orders.shopper_view.order_detail import build_order_detail_view
from commera.orders.shopper_view.order_list import build_order_list_view
from commera.platform.compat import make_delivery_note
from commera.sdk.account import get_return_options
from commera.shipping.testing import insert_shipment_record
from commera.tests.test_admin_orders import ensure_fiscal_year, make_test_sales_order
from commera.tests.test_order_access import make_website_user

DISPATCHED = "2026-01-01 10:00:00"
DELIVERED = "2026-01-09 15:00:00"


class TestReturnWindow(IntegrationTestCase):
	"""A seven-day policy, on an order of two units."""

	def setUp(self):
		self.addCleanup(frappe.clear_document_cache, "Commera Settings", "Commera Settings")
		self.addCleanup(frappe.db.rollback)
		self.addCleanup(frappe.set_user, "Administrator")
		ensure_fiscal_year(DISPATCHED)
		self.set_return_period(7)
		self.shopper = make_website_user()
		self.order = make_test_sales_order()
		self.order.db_set("owner", self.shopper)
		self.item_code = self.order.items[0].item_code

	def set_return_period(self, days):
		frappe.db.set_single_value("Commera Settings", "return_period", days)
		frappe.clear_document_cache("Commera Settings", "Commera Settings")

	def ship(self, qty=2, delivered_at=None, status="Fulfilled"):
		note = make_delivery_note(self.order.name)
		note.items[0].qty = qty
		note.insert()
		note.submit()
		note.db_set(
			{
				"creation": DISPATCHED,
				"posting_date": "2026-01-01",
				"posting_time": "10:00:00",
				"custom_fulfilment_status": "Delivered" if delivered_at else status,
				"custom_delivered_at": delivered_at,
			}
		)
		return note.name

	def eligible(self):
		return get_shopper_options(self.order.name)["eligible"]

	def request(self, qty=1):
		return_items(self.order.name, [{"item_code": self.item_code, "qty": qty}])

	def returned_against(self):
		return frappe.get_all(
			"Delivery Note", filters={"is_return": 1, "customer": self.order.customer}, pluck="return_against"
		)

	def test_a_slow_parcel_gets_its_full_window_from_delivery(self):
		self.ship(delivered_at=DELIVERED)
		for now, is_open in (
			("2026-01-09 16:00:00", True),
			("2026-01-16 00:00:00", True),
			("2026-01-16 23:59:59", True),
			("2026-01-17 00:00:00", False),
		):
			with self.subTest(now=now), self.freeze_time(now):
				options = get_shopper_options(self.order.name)
				self.assertEqual(options["can_return"], is_open)
				self.assertEqual(
					options["return_by"], get_datetime("2026-01-16 23:59:59") if is_open else None
				)
				self.assertEqual(options["eligible"], {self.item_code: 2} if is_open else {})
				self.assertEqual(can_return(self.order.name, 7), is_open)
				self.assertEqual(
					order_return_options(self.order.name, "delivered")["eligible"], options["eligible"]
				)

	def test_a_request_is_taken_on_the_last_day_and_refused_the_day_after(self):
		self.ship(delivered_at=DELIVERED)
		with self.freeze_time("2026-01-17 00:00:00"):
			self.assertRaisesRegex(frappe.ValidationError, "return period has expired", self.request)
		with self.freeze_time("2026-01-16 23:59:59"):
			self.request()

	def test_the_day_is_counted_in_the_site_time_zone(self):
		self.assertEqual(get_last_return_date(get_datetime("2026-01-09 23:59:59"), 7), getdate("2026-01-16"))
		self.assertEqual(get_last_return_date(get_datetime("2026-01-10 00:00:00"), 7), getdate("2026-01-17"))

	def test_nothing_is_returnable_before_delivery(self):
		note = self.ship()
		insert_shipment_record(self.order.name, "Out For Delivery", note)
		with self.freeze_time("2026-01-03 10:00:00"):
			self.assertEqual(read_return_windows(self.order.name), [])
			self.assertRaisesRegex(frappe.ValidationError, "not delivered yet", self.request)

	def test_a_store_without_online_returns_offers_none(self):
		self.set_return_period(0)
		self.ship(delivered_at=DELIVERED)
		with self.freeze_time("2026-01-09 16:00:00"):
			self.assertEqual(self.eligible(), {})
			self.assertRaises(frappe.ValidationError, self.request)

	def test_the_merchant_sets_the_window_in_the_dashboard(self):
		self.assertEqual(save_tab_settings("checkout", return_period="14")["return_period"], 14)
		self.assertEqual(get_tab_settings("checkout")["return_period"], 14)
		self.assertRaises(frappe.ValidationError, save_tab_settings, "checkout", return_period="-1")

	def test_an_expired_item_is_refused_while_another_is_still_open(self):
		other = frappe.copy_doc(frappe.get_doc("Item", self.item_code))
		other.item_code = f"ZZ-WINDOW-{frappe.generate_hash(length=8)}"
		other.insert(ignore_permissions=True)
		order = make_test_sales_order(submit=False)
		order.append("items", {"item_code": other.name, "qty": 1, "rate": 10})
		order.submit()
		for item_code, delivered_at in (
			(order.items[0].item_code, "2026-01-03 09:00:00"),
			(other.name, DELIVERED),
		):
			note = make_delivery_note(order.name)
			note.items = [row for row in note.items if row.item_code == item_code]
			note.insert()
			note.submit()
			note.db_set(
				{
					"posting_date": "2026-01-01",
					"custom_fulfilment_status": "Delivered",
					"custom_delivered_at": delivered_at,
				}
			)
		with self.freeze_time("2026-01-12 12:00:00"):
			with self.assertRaisesRegex(frappe.ValidationError, "return period for this item has expired"):
				return_items(order.name, [{"item_code": order.items[0].item_code, "qty": 1}])
			return_items(order.name, [{"item_code": other.name, "qty": 1}])

	def test_a_later_parcel_of_the_same_item_never_extends_the_first(self):
		first = self.ship(qty=1, delivered_at="2026-01-03 09:00:00")
		second = self.ship(qty=1, delivered_at=DELIVERED)
		with self.freeze_time("2026-01-10 12:00:00"):
			options = get_shopper_options(self.order.name)
			self.assertEqual(options["return_by"], get_datetime("2026-01-10 23:59:59"))
			self.assertEqual(options["eligible"], {self.item_code: 2})
			self.assertEqual([window["items"] for window in options["windows"]], [{self.item_code: 1}] * 2)
		with self.freeze_time("2026-01-11 00:00:00"):
			self.assertEqual(self.eligible(), {self.item_code: 1})
			self.assertRaisesRegex(frappe.ValidationError, "between 1 and 1", self.request, 2)
			self.request()
		self.assertEqual(self.returned_against(), [second])
		self.assertNotIn(first, self.returned_against())

	def test_a_return_uses_the_unit_that_expires_first(self):
		self.ship(qty=1, delivered_at=DELIVERED)
		closing_first = self.ship(qty=1, delivered_at="2026-01-05 09:00:00")
		with self.freeze_time("2026-01-10 12:00:00"):
			self.request()
		self.assertEqual(self.returned_against(), [closing_first])

	def test_an_undelivered_parcel_is_not_opened_by_a_delivered_one(self):
		self.ship(qty=1, delivered_at=DELIVERED)
		self.ship(qty=1)
		with self.freeze_time("2026-01-10 12:00:00"):
			self.assertEqual(self.eligible(), {self.item_code: 1})

	def test_a_historical_parcel_uses_the_first_carrier_scan(self):
		note = self.ship()
		self.add_scans(insert_shipment_record(self.order.name, "Delivered", note))
		with self.freeze_time("2026-01-16 12:00:00"):
			self.assertEqual(
				get_shopper_options(self.order.name)["return_by"], get_datetime("2026-01-16 23:59:59")
			)

	def test_staff_confirmation_keeps_the_first_historical_scan(self):
		note = self.ship()
		self.add_scans(insert_shipment_record(self.order.name, "Delivered", note))
		mark_package_delivered(self.order.name, note)
		self.assertEqual(self.delivered_at(note), get_datetime(DELIVERED))
		with self.freeze_time("2026-01-17 00:00:00"):
			self.assertEqual(self.eligible(), {})

	def test_a_historical_parcel_without_a_scan_uses_its_dispatch_date(self):
		note = self.ship()
		shipment = insert_shipment_record(self.order.name, "Delivered", note)
		for modified in ("2026-01-09 10:00:00", "2026-02-20 10:00:00"):
			frappe.db.set_value("Shipment", shipment, "modified", modified, update_modified=False)
			with self.subTest(modified=modified):
				packages, _ = read_order_packages(self.order.name, self.order.items)
				self.assertIsNone(packages[0]["delivered_at"])
				with self.freeze_time("2026-01-08 12:00:00"):
					self.assertEqual(self.eligible(), {self.item_code: 2})
				with self.freeze_time("2026-01-09 00:00:00"):
					self.assertEqual(self.eligible(), {})

	def test_a_desk_note_counts_as_delivered_unless_the_orders_shipment_is_on_its_way(self):
		self.ship(status=None)
		with self.freeze_time("2026-01-08 12:00:00"):
			self.assertEqual(self.eligible(), {self.item_code: 2})
			insert_shipment_record(self.order.name, "In Transit")
			self.assertEqual(self.eligible(), {})

	def add_scans(self, shipment):
		doc = frappe.get_doc("Shipment", shipment)
		for timestamp, status in (
			("2026-01-08 09:00:00", "RTO DELIVERED"),
			("2026-01-09 15:00:00", "DELIVERED"),
			("2026-01-12 15:00:00", "Delivered"),
		):
			doc.append("custom_tracking_events", {"timestamp": timestamp, "status": status}).db_insert()
		return doc

	def test_the_carrier_delivery_is_dated_by_its_scan_and_never_moved(self):
		note = self.ship()
		shipment = frappe.get_doc("Shipment", insert_shipment_record(self.order.name, "Delivered", note))
		shipment.append("custom_tracking_events", {"timestamp": DELIVERED, "status": "Delivered"})
		record_delivery(shipment)
		self.assertEqual(self.delivered_at(note), get_datetime(DELIVERED))

		# Staff confirm the same delivery later, for example to record the cash.
		mark_package_delivered(self.order.name, note)
		self.assertEqual(self.delivered_at(note), get_datetime(DELIVERED))

	def test_a_carrier_status_change_dates_the_parcel(self):
		note = self.ship()
		shipment = frappe.get_doc("Shipment", insert_shipment_record(self.order.name, "In Transit", note))
		shipment.custom_shipment_status = "Delivered"
		shipment.flags.ignore_mandatory = True
		shipment.save(ignore_permissions=True)
		stamped = self.delivered_at(note)
		self.assertEqual(getdate(stamped), getdate())

		shipment.reload()
		shipment.flags.ignore_mandatory = True
		shipment.custom_provider_status = "POD uploaded"
		with self.freeze_time(add_days(now_datetime(), 3)):
			shipment.save(ignore_permissions=True)
		self.assertEqual(self.delivered_at(note), stamped)

	def test_a_repeated_carrier_delivery_keeps_the_original_date(self):
		note = self.ship()
		shipment = frappe.get_doc("Shipment", insert_shipment_record(self.order.name, "In Transit", note))
		for days, status in enumerate(("Delivered", "In Transit", "Delivered")):
			with self.freeze_time(add_days(now_datetime(), days)):
				shipment.custom_shipment_status = status
				shipment.flags.ignore_mandatory = True
				shipment.save(ignore_permissions=True)
				shipment.reload()
				if days == 0:
					stamped = self.delivered_at(note)
					self.assertIsNotNone(stamped)
		self.assertEqual(self.delivered_at(note), stamped)

	def test_a_plugin_shipment_that_names_only_the_order_dates_its_parcel(self):
		note = self.ship(status=None)
		shipment = frappe.get_doc("Shipment", insert_shipment_record(self.order.name, "Delivered"))
		shipment.append("custom_tracking_events", {"timestamp": DELIVERED, "status": "Delivered"})
		record_delivery(shipment)
		self.assertEqual(self.delivered_at(note), get_datetime(DELIVERED))

	def test_undoing_a_delivery_closes_the_window(self):
		note = self.ship()
		mark_package_delivered(self.order.name, note)
		self.assertEqual(self.eligible(), {self.item_code: 2})
		mark_package_not_delivered(self.order.name, note)
		self.assertEqual(self.eligible(), {})

	def delivered_at(self, note):
		return frappe.db.get_value("Delivery Note", note, "custom_delivered_at")

	def test_the_order_page_and_list_state_each_parcels_date(self):
		self.ship(qty=1, delivered_at="2026-01-03 09:00:00")
		self.ship(qty=1, delivered_at=DELIVERED)
		self.order.db_set("custom_ecommerce_status", "Delivered")
		frappe.set_user(self.shopper)
		for now, headline, summary, item_label, qty in (
			(
				"2026-01-10 12:00:00",
				"Return dates vary by package. The first is Jan 10, 2026",
				"First return window closes Jan 10, 2026",
				"1 by Jan 10, 2026 · 1 by Jan 16, 2026",
				2,
			),
			(
				"2026-01-11 12:00:00",
				"Some items are eligible for return until Jan 16, 2026",
				"Some items returnable until Jan 16, 2026",
				"Return by Jan 16, 2026",
				1,
			),
		):
			with self.subTest(now=now), self.freeze_time(now):
				view = build_order_detail_view(self.order.name)
				self.assertEqual(view["return_info"]["return_headline"], headline)
				[item] = view["returnable_items"]
				self.assertEqual((item["return_by_label"], item["max_qty"]), (item_label, qty))
				self.assertIn(summary, frappe.as_json(build_order_list_view()))

	def test_the_delivered_email_states_each_open_date(self):
		self.ship(qty=1, delivered_at="2026-01-03 09:00:00")
		with self.freeze_time("2026-01-09 16:00:00"):
			self.assertIn("you can return eligible items until January 10, 2026.", self.render_email())
			self.assertIn("10 يناير 2026", self.render_email("ar"))
			self.ship(qty=1, delivered_at=DELIVERED)
			html = self.render_email()
			arabic = self.render_email("ar")
		self.assertIn("Each package has its own return date.", html)
		self.assertIn("return by January 10, 2026", html)
		self.assertIn("return by January 16, 2026", html)
		self.assertIn("10 يناير 2026", arabic)
		self.assertIn("16 يناير 2026", arabic)
		with self.freeze_time("2026-02-09 16:00:00"):
			self.assertNotIn("View order and return options", self.render_email())

	def render_email(self, language="en"):
		with print_language(language):
			context = get_order_context(self.order)
			context["order"]["link"] = context["order"].get("link") or "https://example.com/order"
			EMAIL_CONTEXT["order_delivered"](context, self.order, {})
			return render_customer_email("order_delivered", {**context, "language": language})["html"]


def get_shopper_options(sales_order: str) -> dict:
	"""The shopper's own answer, read as them."""
	user = frappe.session.user
	frappe.set_user(frappe.db.get_value("Sales Order", sales_order, "owner"))
	try:
		return get_return_options(sales_order)
	finally:
		frappe.set_user(user)
