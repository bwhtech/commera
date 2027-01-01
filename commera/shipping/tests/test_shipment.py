import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest.mock import patch

import frappe
from frappe.handler import is_valid_http_method
from frappe.tests import IntegrationTestCase, UnitTestCase
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request

from commera.sdk import STORE_ORDER_TYPE
from commera.shipping.fulfilment import create_shipment
from commera.shipping.providers import use_providers
from commera.shipping.shipment import (
	book,
	cancel_booking,
	fire_dispatched_events,
	generate_manifest,
	schedule_pickup,
	sync_status,
)
from commera.shipping.testing import InMemoryShippingProvider
from commera.shipping.tests.test_carrier_import import create_test_address, create_test_provider_profile
from commera.tests.test_admin_orders import make_test_sales_order
from commera.tests.test_order_status import deliver

SERVICE_CODE = "express"


class TestCarrierCallMethods(UnitTestCase):
	def test_a_cross_site_get_cannot_call_the_carrier(self):
		self.addCleanup(setattr, frappe.local, "request", getattr(frappe.local, "request", None))
		frappe.local.request = Request(EnvironBuilder(method="GET").get_environ())
		for method in (
			create_shipment,
			book,
			cancel_booking,
			sync_status,
			schedule_pickup,
			generate_manifest,
		):
			with self.subTest(method.__name__), self.assertRaises(frappe.PermissionError):
				is_valid_http_method(method)


class TestShipmentBooking(IntegrationTestCase):
	def setUp(self):
		self.addCleanup(frappe.db.rollback)
		self.profile = create_test_provider_profile()
		self.carrier = InMemoryShippingProvider()
		self.enterContext(use_providers({self.profile: self.carrier}))

		sales_order = self.make_store_order()
		self.sales_order = sales_order.name
		self.delivery_note = deliver(sales_order).name

	def make_store_order(self):
		sales_order = make_test_sales_order(order_type=STORE_ORDER_TYPE)
		sales_order.db_set(
			{
				"shipping_address_name": create_test_address("India", "Customer", sales_order.customer),
				"company_address": create_test_address("India", "Company", sales_order.company),
				"custom_shipping_provider": self.profile,
				"custom_shipping_service_code": SERVICE_CODE,
			}
		)
		return sales_order

	def book(self):
		shipment = create_shipment(self.delivery_note)
		book(shipment)
		return frappe.get_doc("Shipment", shipment)

	def test_a_shipment_is_drafted_with_the_customers_choice(self):
		shipment = frappe.get_doc("Shipment", create_shipment(self.delivery_note))

		self.assertEqual(
			(shipment.docstatus, shipment.custom_sales_order, shipment.custom_shipping_provider),
			(0, self.sales_order, self.profile),
		)
		self.assertEqual(shipment.custom_service_code, SERVICE_CODE)
		self.assertTrue(shipment.shipment_parcel)

	def test_booking_buys_the_label_and_submits_the_shipment(self):
		shipment = self.book()

		shipment.reload()
		self.assertEqual((shipment.docstatus, shipment.status), (1, "Booked"))
		self.assertEqual(
			(shipment.awb_number, shipment.custom_shipment_status), ("AWB-MEM-1", "Ready To Ship")
		)
		self.assertEqual(self.carrier.shipments["MEM-1"]["order_reference"], self.sales_order)

	def test_a_carrier_rate_without_a_shipping_service_still_ships(self):
		frappe.db.set_value("Sales Order", self.sales_order, "custom_delivery_option", "Carrier Surface")

		shipment = frappe.get_doc("Shipment", create_shipment(self.delivery_note))

		self.assertEqual(
			(shipment.custom_service_code, shipment.custom_shipping_service), (SERVICE_CODE, None)
		)

	def test_booking_holds_its_lock_until_the_carrier_answers(self):
		shipment = frappe.get_doc("Shipment", create_shipment(self.delivery_note))

		with patch.object(frappe.db, "commit", side_effect=AssertionError("committed mid-booking")):
			book(shipment.name)

		shipment.reload()
		self.assertEqual(shipment.docstatus, 1)

	def test_a_booked_shipment_cancels_only_with_the_carrier(self):
		shipment = self.book()

		self.assertRaises(frappe.ValidationError, shipment.cancel)
		self.assertEqual(self.carrier.cancelled, [])

	def test_a_delivery_note_ships_once(self):
		create_shipment(self.delivery_note)

		self.assertRaises(frappe.ValidationError, create_shipment, self.delivery_note)

	def test_two_requests_at_once_draft_one_shipment(self):
		self.addCleanup(self.remove_committed_order, self.sales_order, self.delivery_note)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		site, sites_path = frappe.local.site, frappe.local.sites_path
		snapshot_open = Event()

		def create_on_second_connection():
			frappe.init(site, sites_path=sites_path)
			try:
				frappe.connect()
				with use_providers({self.profile: self.carrier}):
					self.assertEqual(frappe.db.count("Shipment", {"custom_sales_order": self.sales_order}), 0)
					snapshot_open.set()
					shipment = create_shipment(self.delivery_note)
				frappe.db.commit()  # nosemgrep: frappe-manual-commit
				return shipment
			finally:
				frappe.destroy()

		first = create_shipment(self.delivery_note)
		with ThreadPoolExecutor(max_workers=1) as executor:
			second = executor.submit(create_on_second_connection)
			try:
				self.assertTrue(snapshot_open.wait(timeout=10))
				with self.assertRaises(TimeoutError):
					second.result(timeout=0.5)
			finally:
				frappe.db.commit()  # nosemgrep: frappe-manual-commit
			with self.assertRaisesRegex(frappe.ValidationError, first):
				second.result(timeout=10)

		self.assertEqual(
			frappe.get_all("Shipment", {"custom_sales_order": self.sales_order}, pluck="name"), [first]
		)

	def remove_committed_order(self, sales_order: str, delivery_note: str):
		frappe.db.rollback()
		for shipment in frappe.get_all("Shipment", {"custom_sales_order": sales_order}, pluck="name"):
			frappe.db.delete("Commera Booking Request", {"result": json.dumps(shipment)})
			frappe.delete_doc("Shipment", shipment, force=True)
		frappe.get_doc("Delivery Note", delivery_note).cancel()
		frappe.get_doc("Sales Order", sales_order).cancel()
		frappe.delete_doc("Shipping Provider Profile", self.profile, force=True)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit

	def test_a_delivery_note_is_free_again_once_its_draft_is_deleted_or_moved_to_another_note(self):
		frappe.delete_doc("Shipment", create_shipment(self.delivery_note))

		shipment = frappe.get_doc("Shipment", create_shipment(self.delivery_note))
		shipment.shipment_delivery_note[0].delivery_note = deliver(self.make_store_order()).name
		shipment.save()

		self.assertTrue(create_shipment(self.delivery_note))

	def test_cancelling_the_booking_cancels_the_shipment_and_frees_the_delivery_note(self):
		shipment = self.book()

		cancel_booking(shipment.name)

		shipment.reload()
		self.assertEqual((shipment.docstatus, shipment.custom_shipment_status), (2, "Cancelled"))
		self.assertEqual(self.carrier.cancelled, ["MEM-1"])
		self.assertTrue(create_shipment(self.delivery_note))

	def test_a_delivered_scan_completes_the_erpnext_shipment(self):
		shipment = self.book()
		scan = {"timestamp": "2026-10-01 10:00:00", "status": "Delivered", "message": "Handed over"}
		self.carrier.tracking[shipment.awb_number] = {"status": "Delivered", "events": [scan]}

		sync_status(shipment.name)

		shipment.reload()
		self.assertEqual(
			(shipment.status, shipment.tracking_status, len(shipment.custom_tracking_events)),
			("Completed", "Delivered", 1),
		)

	def sync_to(self, shipment, status: str) -> str:
		self.carrier.tracking[shipment.awb_number] = {"status": status, "events": []}
		return sync_status(shipment.name)

	def test_a_carrier_reattempt_after_a_failed_delivery_moves_the_shipment_on(self):
		shipment = self.book()

		self.assertEqual(
			[
				self.sync_to(shipment, status)
				for status in ("Out For Delivery", "Undelivered", "Out For Delivery")
			],
			["Out For Delivery", "Undelivered", "Out For Delivery"],
		)
		self.assertEqual(self.sync_to(shipment, "Delivered"), "Delivered")

	def test_a_parcel_on_its_way_back_to_the_store_never_becomes_delivered(self):
		shipment = self.book()
		self.sync_to(shipment, "RTO")

		self.assertEqual(self.sync_to(shipment, "Delivered"), "RTO")
		self.assertEqual(self.sync_to(shipment, "Lost"), "Lost")

	def test_a_cancelled_partial_booking_is_not_finished_at_the_carrier(self):
		shipment = frappe.get_doc("Shipment", create_shipment(self.delivery_note))
		shipment.submit()
		shipment.db_set("custom_order_ref", "MEM-PARTIAL")
		cancel_booking(shipment.name)

		self.assertRaisesRegex(frappe.ValidationError, "cannot be booked", book, shipment.name)
		self.assertEqual(self.carrier.shipments, {})

	def dispatched_events(self) -> list[dict]:
		return [
			frappe.parse_json(data)
			for data in frappe.get_all(
				"Commera Event",
				filters={"reference_name": self.sales_order, "event": "order_shipment_dispatched"},
				pluck="data",
				order_by="creation asc",
			)
		]

	def ship_without_carrier(self, delivery_note: str) -> str:
		shipment = frappe.get_doc("Shipment", create_shipment(delivery_note))
		shipment.custom_shipping_provider = None
		shipment.submit()
		return shipment.name

	def test_a_carrier_shipment_is_dispatched_when_it_reaches_in_transit_not_at_booking(self):
		shipment = self.book()
		self.assertEqual(self.dispatched_events(), [])

		self.sync_to(shipment, "In Transit")
		self.sync_to(shipment, "Out For Delivery")

		events = self.dispatched_events()
		self.assertEqual(len(events), 1)
		item_code = frappe.db.get_value("Sales Order Item", {"parent": self.sales_order}, "item_code")
		self.assertEqual(
			(events[0].shipment, events[0].awb, events[0].carrier, events[0].line_items),
			(
				shipment.name,
				"AWB-MEM-1",
				shipment.carrier,
				[{"item_code": item_code, "item_name": "ZZ Fulfilment Ladder Item", "qty": 2.0}],
			),
		)

	def test_a_carrier_shipment_that_jumps_straight_to_delivered_is_dispatched(self):
		shipment = self.book()

		self.sync_to(shipment, "Delivered")

		self.assertEqual([event.shipment for event in self.dispatched_events()], [shipment.name])

	def test_each_parcel_of_an_order_is_dispatched_once(self):
		sales_order = self.make_store_order()
		self.sales_order = sales_order.name
		first_parcel = self.ship_without_carrier(deliver(sales_order, first_line_qty=1).name)
		second_parcel = self.ship_without_carrier(deliver(sales_order).name)

		frappe.get_doc("Shipment", first_parcel).save()

		self.assertEqual(
			[(event.shipment, event.line_items[0]["qty"]) for event in self.dispatched_events()],
			[(first_parcel, 1.0), (second_parcel, 1.0)],
		)

	def test_a_draft_shipment_is_not_dispatched(self):
		create_shipment(self.delivery_note)

		self.assertEqual(self.dispatched_events(), [])

	def test_a_parcel_with_no_delivery_note_is_dispatched_without_line_items(self):
		shipment = frappe.get_doc(
			{"doctype": "Shipment", "custom_sales_order": self.sales_order, "custom_shipping_provider": None}
		)
		shipment.name = "SHIP-NO-NOTE"
		shipment.docstatus = 1

		fire_dispatched_events(shipment)

		events = self.dispatched_events()
		self.assertEqual([event.shipment for event in events], ["SHIP-NO-NOTE"])
		self.assertNotIn("line_items", events[0])

	def test_a_pickup_is_only_scheduled_before_the_carrier_collects(self):
		shipment = self.book()
		schedule_pickup(shipment.name)
		shipment.reload()
		self.assertEqual(shipment.custom_shipment_status, "Pickup Scheduled")

		self.sync_to(shipment, "Delivered")

		self.assertRaisesRegex(
			frappe.ValidationError, "no longer be scheduled", schedule_pickup, shipment.name
		)
		self.assertEqual(self.carrier.pickups, ["MEM-1"])
