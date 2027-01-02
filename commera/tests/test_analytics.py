# Copyright (c) 2026, company@bwhstudios.com and Contributors
# Tests for the first-party analytics beacon, its payload clamps and the event log retention job.

import json
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase, UnitTestCase
from frappe.utils import add_days, now_datetime

from commera.analytics import events
from commera.api.admin.analytics import get_base_discount_given, save_analytics_settings
from commera.api.admin.analytics_dashboard import get_traffic_sources
from commera.api.storefront.analytics import capture
from commera.commera.doctype.storefront_analytics_event.storefront_analytics_event import (
	StorefrontAnalyticsEvent,
)
from commera.tests import get_test_item

IPAD_USER_AGENT = (
	"Mozilla/5.0 (iPad; CPU OS 17_5 like Mac OS X) AppleWebKit/605.1.15 "
	"(KHTML, like Gecko) Version/17.5 Safari/605.1.15"
)
ANDROID_USER_AGENT = (
	"Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) "
	"Chrome/126.0.0.0 Mobile Safari/537.36"
)
DESKTOP_USER_AGENT = (
	"Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) "
	"Chrome/126.0.0.0 Safari/537.36"
)


class TestRevenueDiscounts(UnitTestCase):
	def test_shared_invoice_refund_uses_all_lines_even_for_a_single_order_report(self):
		from commera.api.admin.analytics import allocate_invoice_refunds

		items = [("invoice", "first", 10), ("invoice", "first", 15), ("invoice", "second", 75)]
		totals = {}
		allocate_invoice_refunds(totals, {"first"}, {"invoice": 40}, items)
		self.assertEqual(totals, {"first": 10})

	def test_daily_reports_are_inclusive_across_calendar_months(self):
		from datetime import date
		from unittest.mock import patch

		from commera.api.admin.analytics import report_buckets, report_window

		for days, first in [(7, "2026-12-10"), (30, "2026-11-17")]:
			with patch("commera.api.admin.analytics.getdate", return_value=date(2026, 12, 16)):
				start, end, size = report_window(12, days)
			buckets = report_buckets(start, end, size)
			self.assertEqual((len(buckets), buckets[0], buckets[-1]), (days, first, "2026-12-16"))

	def test_codes_and_the_discounts_erpnext_gave_on_its_own_both_count(self):
		allocations = [
			{"discount_class": "Product", "amount": 9},
			{"discount_class": "Order", "amount": 10},
		]
		row = frappe._dict(
			conversion_rate=2,
			base_discount_amount=30,
			custom_discount_allocations=json.dumps(allocations),
		)

		# 18 + 20 from codes in the company currency, plus the 10 a Pricing Rule added to the order discount.
		self.assertEqual(get_base_discount_given(row), 48)

	def test_an_order_without_codes_counts_its_additional_discount(self):
		row = frappe._dict(conversion_rate=1, base_discount_amount=12, custom_discount_allocations=None)

		self.assertEqual(get_base_discount_given(row), 12)


class TestGetDevice(UnitTestCase):
	def test_ipad_is_a_tablet(self):
		self.assertEqual(events.get_device(IPAD_USER_AGENT), "Tablet")

	def test_android_mobi_is_a_mobile(self):
		self.assertEqual(events.get_device(ANDROID_USER_AGENT), "Mobile")

	def test_android_tablet_beats_the_mobi_token(self):
		# Android tablets ship "Tablet" alongside "Mobi"; tablet must win.
		self.assertEqual(events.get_device("Mozilla/5.0 (Linux; Android 14; Tablet) Mobi Safari"), "Tablet")

	def test_desktop_is_the_fallback(self):
		self.assertEqual(events.get_device(DESKTOP_USER_AGENT), "Desktop")

	def test_absent_user_agent_is_blank_not_desktop(self):
		# "" is the doctype's own Literal option; "Desktop" would be a lie about a headless client.
		self.assertEqual(events.get_device(""), "")
		self.assertEqual(events.get_device(None), "")


class TestClip(UnitTestCase):
	def test_none_stays_none(self):
		self.assertIsNone(events.clip(None, 64))

	def test_empty_string_becomes_none(self):
		# "" would otherwise be stored as a distinct, meaningless value.
		self.assertIsNone(events.clip("", 64))

	def test_over_long_value_is_truncated(self):
		self.assertEqual(events.clip("x" * 200, 64), "x" * 64)

	def test_short_value_is_untouched(self):
		self.assertEqual(events.clip("abc", 64), "abc")

	def test_non_string_is_stringified_then_clipped(self):
		self.assertEqual(events.clip(1234567890, 4), "1234")


class TestGetItemsSnapshot(UnitTestCase):
	def test_non_list_input_returns_none(self):
		self.assertIsNone(events.get_items_snapshot({"item_code": "A"}))
		self.assertIsNone(events.get_items_snapshot("SKU-1"))
		self.assertIsNone(events.get_items_snapshot(None))

	def test_json_string_of_a_list_is_parsed(self):
		snapshot = json.loads(events.get_items_snapshot('[{"item_code": "A", "qty": "2", "price": "9.5"}]'))
		self.assertEqual(snapshot, [{"item_code": "A", "qty": 2, "price": 9.5}])

	def test_caps_at_max_snapshot_items(self):
		rows = [{"item_code": f"SKU-{index}", "qty": 1, "price": 1} for index in range(150)]
		snapshot = json.loads(events.get_items_snapshot(rows))
		self.assertEqual(len(snapshot), events.MAX_SNAPSHOT_ITEMS)
		self.assertEqual(snapshot[-1]["item_code"], f"SKU-{events.MAX_SNAPSHOT_ITEMS - 1}")

	def test_non_dict_rows_are_dropped(self):
		snapshot = json.loads(events.get_items_snapshot([{"item_code": "A"}, "junk", 7]))
		self.assertEqual(len(snapshot), 1)

	def test_empty_list_returns_none(self):
		self.assertIsNone(events.get_items_snapshot([]))

	def test_item_code_is_clipped_to_the_link_width(self):
		snapshot = json.loads(events.get_items_snapshot([{"item_code": "z" * 300}]))
		self.assertEqual(len(snapshot[0]["item_code"]), 140)


class AnalyticsCaptureTestBase(IntegrationTestCase):
	def setUp(self):
		self.session_id = frappe.generate_hash(length=32)
		self.set_first_party(1)
		# Drop any inherited request so the form_dict branch is under test and get_user_agent sees none.
		self.saved_request = getattr(frappe.local, "request", None)
		if hasattr(frappe.local, "request"):
			delattr(frappe.local, "request")
		self.saved_form_dict = frappe.local.form_dict

	def tearDown(self):
		frappe.local.form_dict = self.saved_form_dict
		if self.saved_request is not None:
			frappe.local.request = self.saved_request
		elif hasattr(frappe.local, "request"):
			delattr(frappe.local, "request")

	def set_first_party(self, enabled):
		frappe.db.set_single_value("Analytics Settings", "enable_first_party", enabled)
		frappe.clear_document_cache("Analytics Settings", "Analytics Settings")

	def post(self, as_user="Guest", **payload):
		payload.setdefault("session_id", self.session_id)
		with self.set_user(as_user):
			frappe.local.form_dict = frappe._dict(payload)
			capture()

	def captured_rows(self, fields=("name",)):
		return frappe.get_all(
			"Storefront Analytics Event",
			filters={"session_id": self.session_id},
			fields=list(fields),
		)

	def only_captured_row(self, fields):
		rows = self.captured_rows(fields)
		self.assertEqual(len(rows), 1)
		return rows[0]


class TestCaptureEventWhitelist(AnalyticsCaptureTestBase):
	def test_each_client_event_is_accepted(self):
		for event in ("page_view", "view_item", "add_to_cart", "begin_checkout"):
			with self.subTest(event=event):
				self.session_id = frappe.generate_hash(length=32)
				self.post(event=event)
				self.assertEqual(self.only_captured_row(["event"])["event"], event)

	def test_purchase_is_rejected_and_writes_no_row(self):
		# purchase is server-authoritative; accepting it from the browser would let anyone forge revenue.
		with self.assertRaises(frappe.ValidationError):
			self.post(event="purchase", value=99999)
		self.assertEqual(self.captured_rows(), [])

	def test_unknown_event_is_rejected_and_writes_no_row(self):
		with self.assertRaises(frappe.ValidationError):
			self.post(event="drop table")
		self.assertEqual(self.captured_rows(), [])

	def test_missing_event_is_rejected(self):
		with self.assertRaises(frappe.ValidationError):
			self.post(path="/en")
		self.assertEqual(self.captured_rows(), [])


class TestCaptureClamps(AnalyticsCaptureTestBase):
	def test_over_long_session_id_is_clipped_to_64(self):
		self.session_id = "s" * 200
		self.post(event="page_view")
		rows = frappe.get_all(
			"Storefront Analytics Event",
			filters={"session_id": "s" * 64},
			fields=["session_id"],
		)
		self.assertEqual(len(rows), 1)
		self.assertEqual(len(rows[0]["session_id"]), 64)

	def test_unknown_item_code_is_nulled_rather_than_stored(self):
		# item_code is a Link; a bogus value from the browser would break every report join.
		self.post(event="view_item", item_code=f"NO-SUCH-ITEM-{frappe.generate_hash(length=10)}")
		self.assertIsNone(self.only_captured_row(["item_code"])["item_code"])

	def test_existing_item_code_is_kept(self):
		item_code = get_test_item()
		self.post(event="view_item", item_code=item_code)
		self.assertEqual(self.only_captured_row(["item_code"])["item_code"], item_code)

	def test_items_snapshot_is_capped_at_100_rows(self):
		oversized = [{"item_code": f"SKU-{index}", "qty": 1, "price": 5} for index in range(250)]
		self.post(event="begin_checkout", items=json.dumps(oversized))
		snapshot = json.loads(self.only_captured_row(["items_json"])["items_json"])
		self.assertEqual(len(snapshot), events.MAX_SNAPSHOT_ITEMS)

	def test_over_long_free_text_fields_are_clipped(self):
		self.post(
			event="page_view",
			path="/en/" + ("p" * 400),
			referrer="https://ref.test/" + ("r" * 400),
			utm_source="u" * 400,
			currency="c" * 40,
		)
		row = self.only_captured_row(["path", "referrer", "utm_source", "currency"])
		self.assertEqual(len(row["path"]), 255)
		self.assertEqual(len(row["referrer"]), 255)
		self.assertEqual(len(row["utm_source"]), 140)
		self.assertEqual(len(row["currency"]), 8)

	def test_numeric_fields_are_coerced_from_strings(self):
		self.post(event="add_to_cart", qty="3", value="49.5")
		row = self.only_captured_row(["qty", "value"])
		self.assertEqual(row["qty"], 3)
		self.assertEqual(row["value"], 49.5)

	def test_garbage_numeric_fields_degrade_to_zero(self):
		self.post(event="add_to_cart", qty="lots", value="free")
		row = self.only_captured_row(["qty", "value"])
		self.assertEqual(row["qty"], 0)
		self.assertEqual(row["value"], 0)


class TestCaptureDisabled(AnalyticsCaptureTestBase):
	def test_capture_is_a_no_op_when_first_party_is_off(self):
		self.set_first_party(0)
		self.post(event="page_view")
		self.assertEqual(self.captured_rows(), [])

	def test_disabled_capture_does_not_even_validate_the_event(self):
		# The kill switch must short-circuit before the throw, so an in-flight beacon does not 417.
		self.set_first_party(0)
		self.post(event="purchase")
		self.assertEqual(self.captured_rows(), [])


def make_shopper() -> str:
	email = f"zz-analytics-shopper-{frappe.generate_hash(length=8)}@example.com"
	frappe.get_doc(
		{
			"doctype": "User",
			"email": email,
			"first_name": "ZZ Analytics Shopper",
			"send_welcome_email": 0,
			"user_type": "Website User",
		}
	).insert(ignore_permissions=True)
	return email


class TestCaptureVisitorAttribution(AnalyticsCaptureTestBase):
	def test_guest_beacon_has_no_visitor_user(self):
		self.post(event="page_view")
		self.assertIsNone(self.only_captured_row(["visitor_user"])["visitor_user"])

	def test_logged_in_beacon_records_the_session_user(self):
		shopper = make_shopper()
		self.post(as_user=shopper, event="page_view")
		self.assertEqual(self.only_captured_row(["visitor_user"])["visitor_user"], shopper)


class TestCaptureSkipsStaff(AnalyticsCaptureTestBase):
	def test_a_staff_view_is_not_logged(self):
		self.post(as_user="Administrator", event="view_item", item_code=get_test_item())
		self.assertEqual(self.captured_rows(), [])

	def test_a_guest_view_is_logged(self):
		item_code = get_test_item()
		self.post(event="view_item", item_code=item_code)
		self.assertEqual(self.only_captured_row(["item_code"])["item_code"], item_code)

	def test_device_is_blank_without_a_request(self):
		self.post(event="page_view")
		self.assertEqual(self.only_captured_row(["device"])["device"], "")


class TestAnalyticsProviderIds(IntegrationTestCase):
	def store_settings(self, **values):
		cleared = {"enable_ga4": 0, "ga4_measurement_id": "", "enable_facebook": 0, "fb_pixel_id": ""}
		frappe.db.set_single_value("Analytics Settings", {**cleared, **values})
		frappe.clear_document_cache("Analytics Settings", "Analytics Settings")
		self.addCleanup(frappe.clear_document_cache, "Analytics Settings", "Analytics Settings")

	def test_a_provider_without_its_id_is_not_turned_on(self):
		self.store_settings()
		for enabled_field, id_field, message in (
			("enable_ga4", "ga4_measurement_id", "Fill in Measurement ID before enabling GA4"),
			("enable_facebook", "fb_pixel_id", "Fill in Pixel ID before enabling Meta"),
		):
			for blank in ("", "  "):
				with (
					self.subTest(enabled_field=enabled_field, blank=blank),
					self.assertRaisesRegex(frappe.ValidationError, message),
				):
					save_analytics_settings(**{enabled_field: 1, id_field: blank})
			saved = save_analytics_settings(**{enabled_field: 1, id_field: "ZZ-1"})
			self.assertEqual((saved[enabled_field], saved[id_field]), (1, "ZZ-1"))

	def test_the_id_of_a_provider_that_is_on_is_not_cleared(self):
		self.store_settings(enable_facebook=1, fb_pixel_id="ZZ-1")

		with self.assertRaisesRegex(frappe.ValidationError, "Fill in Pixel ID"):
			save_analytics_settings(fb_pixel_id="")

		self.assertEqual(save_analytics_settings(enable_facebook=0, fb_pixel_id="")["enable_facebook"], 0)

	def test_a_store_already_on_without_ids_saves_its_other_settings(self):
		self.store_settings(enable_ga4=1, enable_facebook=1)

		saved = save_analytics_settings(ga4_property_id="123", enable_first_party=1)

		self.assertEqual((saved["ga4_property_id"], saved["enable_ga4"]), ("123", 1))


class TestClearOldLogs(IntegrationTestCase):
	def make_event(self, session_id, age_days):
		event = frappe.get_doc(
			{
				"doctype": "Storefront Analytics Event",
				"event": "page_view",
				"session_id": session_id,
			}
		).insert(ignore_permissions=True)
		if age_days:
			frappe.db.set_value(
				"Storefront Analytics Event",
				event.name,
				"creation",
				add_days(now_datetime(), -age_days),
				update_modified=False,
			)
		return event.name

	def test_rows_past_the_retention_window_are_deleted(self):
		stale = self.make_event(frappe.generate_hash(length=32), age_days=120)
		fresh = self.make_event(frappe.generate_hash(length=32), age_days=1)

		StorefrontAnalyticsEvent.clear_old_logs(days=90)

		self.assertFalse(frappe.db.exists("Storefront Analytics Event", stale))
		self.assertTrue(frappe.db.exists("Storefront Analytics Event", fresh))

	def test_retention_window_is_the_days_argument(self):
		event = self.make_event(frappe.generate_hash(length=32), age_days=45)

		StorefrontAnalyticsEvent.clear_old_logs(days=90)
		self.assertTrue(frappe.db.exists("Storefront Analytics Event", event))

		StorefrontAnalyticsEvent.clear_old_logs(days=30)
		self.assertFalse(frappe.db.exists("Storefront Analytics Event", event))


class TestGetTrafficSources(IntegrationTestCase):
	"""A window far outside the demo seeder's ~60 days keeps this test's rows the only ones in it."""

	WINDOW_FROM = "2024-01-10"
	WINDOW_TO = "2024-01-12"

	def setUp(self):
		self.event_names = []

	def tearDown(self):
		# get_traffic_sources aggregates the whole window, so leftover rows land in the next test's totals.
		frappe.db.delete("Storefront Analytics Event", {"name": ("in", self.event_names)})

	def make_session(self, session_id, source, medium, campaign, revenue=0):
		events_in_session = [("page_view", 0)] + ([("purchase", revenue)] if revenue else [])
		for event, value in events_in_session:
			row = frappe.get_doc(
				{
					"doctype": "Storefront Analytics Event",
					"event": event,
					"session_id": session_id,
					"utm_source": source,
					"utm_medium": medium,
					"utm_campaign": campaign,
					"value": value,
				}
			).insert(ignore_permissions=True)
			self.event_names.append(row.name)
			frappe.db.set_value(
				"Storefront Analytics Event",
				row.name,
				"creation",
				f"{self.WINDOW_FROM} 10:00:00",
				update_modified=False,
			)

	def get_rows(self):
		return {
			(row["source"], row["medium"], row["campaign"]): row
			for row in get_traffic_sources(self.WINDOW_FROM, self.WINDOW_TO)
		}

	def test_two_campaigns_on_one_channel_stay_separate_rows(self):
		self.make_session("test-diwali-1", "instagram", "social", "diwali", revenue=1000)
		self.make_session("test-diwali-2", "instagram", "social", "diwali")
		self.make_session("test-holi-1", "instagram", "social", "holi", revenue=250)

		rows = self.get_rows()

		self.assertEqual(rows[("instagram", "social", "diwali")]["sessions"], 2)
		self.assertEqual(rows[("instagram", "social", "diwali")]["revenue"], 1000)
		self.assertEqual(rows[("instagram", "social", "holi")]["sessions"], 1)
		self.assertEqual(rows[("instagram", "social", "holi")]["revenue"], 250)

	def test_campaignless_traffic_reports_an_empty_campaign(self):
		self.make_session("test-direct-1", None, None, None)
		self.make_session("test-organic-1", "google", "organic", None)

		rows = self.get_rows()

		self.assertEqual(rows[("Direct", "", "")]["sessions"], 1)
		self.assertEqual(rows[("google", "organic", "")]["sessions"], 1)

	def test_campaign_revenue_sums_to_the_channel_total(self):
		self.make_session("test-diwali-1", "instagram", "social", "diwali", revenue=1000)
		self.make_session("test-holi-1", "instagram", "social", "holi", revenue=250)

		instagram_revenue = sum(
			row["revenue"] for key, row in self.get_rows().items() if key[0] == "instagram"
		)

		self.assertEqual(instagram_revenue, 1250)


class TestPurchaseDevice(AnalyticsCaptureTestBase):
	def log_purchase_from(self, user_agent, session_id):
		order = frappe._dict(custom_analytics_session_id=session_id, grand_total=100, currency="INR")
		with patch.object(events, "get_user_agent", return_value=user_agent):
			events.log_purchase(order)
		return frappe.db.get_value(
			"Storefront Analytics Event", {"session_id": session_id, "event": "purchase"}, "device"
		)

	def log_view(self, session_id, device):
		frappe.get_doc(
			doctype="Storefront Analytics Event", event="page_view", session_id=session_id, device=device
		).insert(ignore_permissions=True)

	def test_a_purchase_a_gateway_confirms_keeps_the_shoppers_device(self):
		self.log_view("device-gateway", "Mobile")
		self.assertEqual(self.log_purchase_from("python-requests/2.32", "device-gateway"), "Mobile")

	def test_a_purchase_without_earlier_events_uses_the_request(self):
		self.assertEqual(self.log_purchase_from(ANDROID_USER_AGENT, "device-direct"), "Mobile")


class TestStockMovementBounds(IntegrationTestCase):
	def test_inverted_and_overlong_date_ranges_are_rejected(self):
		from commera.api.admin import analytics_dashboard
		from commera.tests.test_order_access import make_staff_user

		admin_user = make_staff_user("Commera Admin")
		with self.set_user(admin_user):
			with self.assertRaises(frappe.ValidationError):
				analytics_dashboard.get_stock_movement("2020-01-01", "2026-01-01")
			with self.assertRaises(frappe.ValidationError):
				analytics_dashboard.get_stock_movement("2026-01-10", "2026-01-01")

		with self.assertRaises(frappe.ValidationError):
			analytics_dashboard.get_sales_timeseries("2020-01-01", "2026-01-01")

	def test_valid_stock_movement_window_returns_chronological_series(self):
		from commera.api.admin import analytics_dashboard

		result = analytics_dashboard.get_stock_movement("2026-01-01", "2026-01-05")
		self.assertEqual(
			result["labels"],
			["2026-01-01", "2026-01-02", "2026-01-03", "2026-01-04", "2026-01-05"],
		)
		if result["warehouse"]:
			self.assertEqual(len(result["on_hand"]), 5)
			self.assertEqual(len(result["units_in"]), 5)
			self.assertEqual(len(result["units_out"]), 5)
