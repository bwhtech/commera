"""Unit tests for Commera Standard customer order list & detail view-models."""

from datetime import datetime

from frappe.tests import IntegrationTestCase

from commera.orders.shopper_view.headline import build_headline
from commera.orders.shopper_view.labels import (
	format_compact_date,
	format_day_label,
	format_event_timestamp,
	format_item_count,
	normalize_carrier_status,
	short_order_id,
)
from commera.orders.shopper_view.order_list import build_list_next_step, build_product_summary
from commera.orders.shopper_view.stages import resolve_bucket, resolve_customer_stage
from commera.orders.shopper_view.stepper import build_stepper


class TestOrdersView(IntegrationTestCase):
	def test_short_order_id_extracts_trailing_sequence(self):
		self.assertEqual(short_order_id("SAL-ORD-2026-00019"), "#00019")
		self.assertEqual(short_order_id("ORD-42"), "#42")
		self.assertEqual(short_order_id("CUSTOM123"), "#CUSTOM123")

	def test_normalize_carrier_status_humanizes_carrier_codes(self):
		self.assertEqual(normalize_carrier_status("Out For Delivery"), "Out for delivery")
		self.assertEqual(normalize_carrier_status("In Transit"), "In transit")
		self.assertEqual(normalize_carrier_status("RTO"), "Returning to sender")
		self.assertEqual(normalize_carrier_status(""), "")

	def test_format_compact_date_drops_current_year(self):
		ref = datetime(2026, 12, 10, 14, 0, 0)
		self.assertEqual(format_compact_date("2026-12-09 11:00:00", ref), "Dec 9")
		self.assertIn("2025", format_compact_date("2025-11-26 11:00:00", ref))

	def test_format_day_label_uses_unified_48h_rule(self):
		ref = datetime(2026, 12, 10, 14, 0, 0)
		self.assertEqual(format_day_label("2026-12-10 11:40:00", ref), "Today")
		self.assertEqual(format_day_label("2026-12-10 11:40:00", ref, lowercase_relative=True), "today")
		self.assertEqual(format_day_label("2026-12-09 15:30:00", ref), "Yesterday")
		self.assertEqual(format_day_label("2026-12-09 15:30:00", ref, lowercase_relative=True), "yesterday")
		self.assertEqual(format_day_label("2026-12-08 14:00:00", ref), "Dec 8")
		self.assertEqual(
			format_day_label(
				"2026-11-22 13:05:00", ref, lowercase_relative=True, include_year=True, with_on_prefix=True
			),
			"on Nov 22, 2026",
		)

	def test_format_event_timestamp_uses_relative_within_48h(self):
		ref = datetime(2026, 12, 10, 14, 0, 0)
		self.assertEqual(format_event_timestamp("2026-12-10 08:45:00", ref), "Today, 8:45 AM")
		self.assertEqual(format_event_timestamp("2026-12-09 18:10:00", ref), "Yesterday, 6:10 PM")
		self.assertEqual(format_event_timestamp("2026-12-06 16:10:00", ref), "Dec 6, 4:10 PM")

	def test_format_item_count_uses_consistent_units(self):
		self.assertEqual(format_item_count(1), "1 unit")
		self.assertEqual(format_item_count(4), "4 units")

	def test_build_product_summary_handles_single_and_multi_items(self):
		items = [
			{"title": "Enamel Casserole", "item_code": "A", "image": "/a.jpg"},
			{"title": "Enamel Bowl", "item_code": "B", "image": "/b.jpg"},
			{"title": "Coffee Pot", "item_code": "C", "image": "/c.jpg"},
		]
		summary = build_product_summary(items)
		self.assertEqual(summary["primary_title"], "Enamel Casserole")
		self.assertEqual(summary["extra_count"], 2)
		self.assertEqual(len(summary["thumbnails"]), 3)

	def test_resolve_customer_stage_and_buckets(self):
		# Hold takes precedence over preparing/to_fulfil
		held_badge = resolve_customer_stage(
			{"stage": {"key": "delivery_note_drafted", "label": "Preparing"}},
			{"held": {"reason": "Address needs checking"}},
		)
		self.assertEqual(held_badge["key"], "on_hold")
		self.assertEqual(resolve_bucket(held_badge["key"]), "attention")

		# Split order with at least one delivered package shows Partly delivered
		split_badge = resolve_customer_stage(
			{"stage": {"key": "partly_fulfilled", "label": "Partly shipped"}},
			{"delivered_count": 1, "shipped_count": 1},
		)
		self.assertEqual(split_badge["key"], "partly_delivered")
		self.assertEqual(resolve_bucket(split_badge["key"]), "active")

		# Out for delivery promotes shipped stage
		ofd_badge = resolve_customer_stage(
			{"stage": {"key": "shipped", "label": "Shipped"}},
			{"out_for_delivery": True},
		)
		self.assertEqual(ofd_badge["key"], "out_for_delivery")

		# Cancelled & returned map to closed bucket
		self.assertEqual(resolve_bucket("cancelled"), "closed")
		self.assertEqual(resolve_bucket("returned"), "closed")
		self.assertEqual(resolve_bucket("delivered"), "delivered")

	def test_list_next_step_surfaces_hold_split_cod_and_closed_money_states(self):
		base_order = {
			"name": "SAL-ORD-2026-00019",
			"currency": "INR",
			"rounded_total": 5299.0,
			"grand_total": 5299.0,
			"items": [{"qty": 2}, {"qty": 1}, {"qty": 1}],
		}
		# On hold
		text, urgent, reason = build_list_next_step(
			base_order,
			{"key": "on_hold"},
			{"held": {"reason": "Address needs checking"}},
			{"key": "paid"},
			30,
		)
		self.assertTrue(urgent)
		self.assertEqual(reason, "Address needs checking")
		self.assertIn("Address needs checking", text)

		# Split order
		text, urgent, _ = build_list_next_step(
			base_order,
			{"key": "partly_delivered"},
			{"delivered_count": 1, "shipped_count": 1, "allocated_qty": 3.0},
			{"key": "paid"},
			30,
		)
		self.assertFalse(urgent)
		self.assertIn("1 package delivered", text)
		self.assertIn("1 in transit", text)
		self.assertIn("1 unit awaiting shipment", text)

		# Cancelled unpaid
		text, urgent, _ = build_list_next_step(
			base_order,
			{"key": "cancelled"},
			{},
			{"key": "not_charged"},
			30,
		)
		self.assertEqual(text, "Not charged")

	def test_stepper_is_monotonic_single_current_and_handles_returned_and_cancelled(self):
		# Cancelled hides stepper
		self.assertEqual(build_stepper("cancelled", "2026-12-01", [], []), [])

		# Split order: exactly 1 current step; preparing date clamped <= shipped date
		split_packages = [
			{
				"status": "delivered",
				"badge": {"key": "delivered"},
				"created_at": "2026-12-10 15:00:00",  # deliberately later than fulfilled_at to test clamp
				"fulfilled_at": "2026-12-08 15:00:00",
				"delivered_at": "2026-12-10 11:40:00",
			},
			{
				"status": "fulfilled",
				"badge": {"key": "shipped"},
				"created_at": "2026-12-10 15:00:00",
				"fulfilled_at": "2026-12-09 15:30:00",
				"delivered_at": None,
			},
		]
		steps = build_stepper(
			"partly_delivered",
			"2026-12-07 11:20:00",
			split_packages,
			[{"qty": 1}],
			now=datetime(2026, 12, 10, 12),
		)
		self.assertEqual([s["key"] for s in steps], ["placed", "preparing", "shipped", "delivered"])
		self.assertEqual([s["state"] for s in steps], ["done", "done", "partial", "current"])
		self.assertEqual(steps[1]["date"], "Dec 8")
		self.assertEqual(steps[2]["date"], "Dec 8")
		self.assertEqual(steps[3]["sublabel"], "1 package")

		# On-hold order highlights preparing as hold
		hold_steps = build_stepper("on_hold", "2026-12-06", [], [])
		self.assertEqual([s["state"] for s in hold_steps], ["done", "hold", "upcoming", "upcoming"])
		self.assertEqual(hold_steps[1]["sublabel"], "On hold")

		# Returned order renders 3-step return progress
		ret_steps = build_stepper(
			"returned",
			"2026-11-26",
			[{"delivered_at": "2026-11-30 14:15:00"}],
			[],
			payment_summary={"state_key": "refunded", "refunded_on_label": "Dec 2, 2026"},
			returned_on="2026-12-02",
		)
		self.assertEqual([s["key"] for s in ret_steps], ["delivered", "returned", "refunded"])
		self.assertEqual([s["state"] for s in ret_steps], ["done", "done", "done"])

	def test_stepper_shows_time_of_day_for_same_day_shipped_and_delivered(self):
		now = datetime(2026, 12, 12, 20, 0, 0)
		same_day_packages = [
			{
				"status": "delivered",
				"badge": {"key": "delivered"},
				"created_at": "2026-12-12 10:15:00",
				"fulfilled_at": "2026-12-12 14:30:00",
				"delivered_at": "2026-12-12 18:45:00",
			}
		]
		steps = build_stepper("delivered", "2026-12-12", same_day_packages, [], now=now)
		self.assertEqual([s["date"] for s in steps], ["Today", "Today", "2:30 PM", "6:45 PM"])
		self.assertIn("6:45 PM", steps[3]["full_date"])

		# Date-only values on the same day fall back to "Today" instead of a fake 12:00 AM
		date_only_packages = [
			{
				"status": "delivered",
				"badge": {"key": "delivered"},
				"created_at": "2026-12-12",
				"fulfilled_at": "2026-12-12",
				"delivered_at": "2026-12-12",
			}
		]
		fallback_steps = build_stepper("delivered", "2026-12-12", date_only_packages, [], now=now)
		self.assertEqual([s["date"] for s in fallback_steps], ["Today", "Today", "Today", "Today"])

		# Returned 3-step timeline also shows time of day for same-day delivery
		ret_steps = build_stepper(
			"returned",
			"2026-12-12",
			[{"delivered_at": "2026-12-12 18:45:00"}],
			[],
			returned_on="2026-12-12",
			now=now,
		)
		self.assertEqual(ret_steps[0]["date"], "6:45 PM")
		self.assertEqual(ret_steps[1]["date"], "Today")

	def test_hero_copy_handles_split_cod_and_returned_states(self):
		order = {"currency": "INR"}
		headline, subline = build_headline(
			order,
			{"key": "partly_delivered"},
			{"delivered_count": 1, "shipped_count": 1},
			[{"status": "delivered"}, {"status": "fulfilled"}],
			[{"qty": 1}],
			{"state_key": "paid"},
			{},
			False,
			"",
		)
		self.assertEqual(headline, "Your order is arriving separately")
		self.assertIn("1 package delivered", subline)
		self.assertIn("1 in transit", subline)
		self.assertIn("1 unit awaiting shipment", subline)

		# COD out-for-delivery promotes courier ETA cleanly without repetition
		ofd_head, ofd_sub = build_headline(
			order,
			{"key": "out_for_delivery"},
			{},
			[
				{
					"tracking": {"courier": "Delhivery"},
					"latest_event": {"message": "Out for delivery — expected today by 7:00 PM"},
				}
			],
			[],
			{"state_key": "cod"},
			{},
			False,
			"",
		)
		self.assertEqual(ofd_head, "Arriving today")
		self.assertEqual(ofd_sub, "Delhivery · expected by 7:00 PM")

		# Shipped orders omit the courier summary line so multi-package orders don't show only one provider
		shipped_head, shipped_sub = build_headline(
			order,
			{"key": "shipped"},
			{},
			[
				{"tracking": {"courier": "India Post"}},
				{"tracking": {"courier": "BlueDart"}},
			],
			[],
			{"state_key": "paid"},
			{},
			False,
			"",
		)
		self.assertEqual(shipped_head, "Your order is on the way")
		self.assertEqual(shipped_sub, "")
