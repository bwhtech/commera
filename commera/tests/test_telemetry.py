import json
import re
import unittest
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_to_date, now_datetime

import commera
from commera import erpnext_import, onboarding, telemetry, telemetry_scan
from commera.api.admin import onboarding as onboarding_api
from commera.api.admin.builder_theme import make_theme_live, publish_theme
from commera.api.admin.catalog import (
	DEFAULT_SIZE_VALUE,
	SIZE_ATTRIBUTE,
	create_product,
	ensure_attribute_exists,
)
from commera.api.admin.imports import OPTION_ATTRIBUTE, run_import
from commera.api.admin.markets import get_markets
from commera.api.admin.payments import save_payment_integration
from commera.api.admin.sample_products import get_sample_product_names, load_sample_products
from commera.api.admin.theme import THEME_SWITCHED_KEY, activate_theme, save_theme_settings
from commera.api.admin.theme_layout import get_editor
from commera.api.admin.theme_layout import publish as publish_layout
from commera.builder_themes.pages import is_builder_installed
from commera.builder_themes.theme import create_builder_theme
from commera.commera_ecommerce.doctype.commera_settings.commera_settings import create_configurator_log
from commera.tests.test_admin_imports import RunImportTestCase
from commera.tests.test_admin_orders import make_test_sales_order
from commera.tests.test_onboarding import STORE
from commera.tests.test_product_onboarding import ATTRIBUTE_VALUES, ProductOnboardingTestCase
from commera.www import commera as dashboard

OWNER = "zz-telemetry-owner@example.com"
GATEWAY_SLUG = "razorpay"
GATEWAY_SETTINGS = "Razorpay Gateway Settings"
GATEWAY_CREDENTIALS = {"key_id": "rzp_test_zz", "key_secret": "zz-key-secret", "webhook_secret": "zz-secret"}
SHIPPED_THEME = "Summer Theme"
OTHER_THEME = "Shop Default Theme"
BUILDER_THEME = "Zz Telemetry Builder Theme"
BUCKETS = {"0", "1", "2-5", "6-20", "21-100", "101+"}
SLUG_PATTERN = re.compile(r"^[a-z0-9_]+$")


@contextmanager
def capturing():
	with (
		patch("commera.telemetry.is_enabled", return_value=True),
		patch("commera.telemetry.frappe_capture") as mock_capture,
	):
		yield mock_capture
		frappe.db.after_commit.run()


def captured(mock_capture) -> list[tuple[str, dict]]:
	return [(call.args[0], call.kwargs.get("properties", {})) for call in mock_capture.call_args_list]


def captured_names(mock_capture) -> list[str]:
	return [name for name, _properties in captured(mock_capture)]


def properties_of(mock_capture, event: str) -> dict:
	matches = [properties for name, properties in captured(mock_capture) if name == event]
	if len(matches) != 1:
		raise AssertionError(f"expected one {event}, got {captured_names(mock_capture)}")
	return {key: value for key, value in matches[0].items() if key not in telemetry.shared_properties()}


class TestTelemetryWrapper(IntegrationTestCase):
	def test_capture_adds_app_and_shared_properties(self):
		with capturing() as mock_capture:
			telemetry.capture("thing_happened", {"kind": "a"}, interval="1d")

		mock_capture.assert_called_once()
		self.assertEqual(mock_capture.call_args.args, ("thing_happened", "commera"))
		self.assertEqual(mock_capture.call_args.kwargs["interval"], "1d")
		properties = mock_capture.call_args.kwargs["properties"]
		self.assertEqual(properties["kind"], "a")
		self.assertEqual(properties["app_version"], commera.__version__)
		self.assertIn(properties["entry"], {"system", "api", "desk", "dashboard", "storefront", "import"})

	def test_capture_sends_nothing_when_telemetry_is_off(self):
		with (
			patch("commera.telemetry.is_enabled", return_value=False),
			patch("commera.telemetry.frappe_capture") as mock_capture,
		):
			telemetry.capture("thing_happened", on_commit=False)
			telemetry.capture("thing_happened")
			frappe.db.after_commit.run()
		mock_capture.assert_not_called()

	def test_capture_is_silent_during_system_writes(self):
		for flag in ("in_install", "in_migrate", "in_patch", "in_fixtures"):
			with self.subTest(flag=flag), capturing() as mock_capture:
				frappe.flags[flag] = True
				try:
					telemetry.capture("thing_happened")
				finally:
					frappe.flags[flag] = False
				mock_capture.assert_not_called()

	def test_capture_never_raises(self):
		with (
			patch("commera.telemetry.is_enabled", return_value=True),
			patch("commera.telemetry.frappe_capture", side_effect=RuntimeError("pulse down")),
		):
			telemetry.capture("thing_happened")
			frappe.db.after_commit.run()

	def test_rolled_back_capture_is_never_sent(self):
		with capturing() as mock_capture:
			telemetry.capture("thing_happened")
			frappe.db.rollback()
		mock_capture.assert_not_called()

	def test_capture_waits_for_commit(self):
		with (
			patch("commera.telemetry.is_enabled", return_value=True),
			patch("commera.telemetry.frappe_capture") as mock_capture,
		):
			telemetry.capture("thing_happened")
			mock_capture.assert_not_called()
			telemetry.capture("page_seen", on_commit=False)
			mock_capture.assert_called_once()
			frappe.db.after_commit.reset()

	def test_entry_from_referrer(self):
		cases = {
			"http://site/app/sales-order/1": "desk",
			"http://site/desk": "desk",
			"http://site/commera/orders": "dashboard",
			"http://site/commera": "dashboard",
			"http://site/commerce": "storefront",
			"http://site/products/shirt": "storefront",
			"": "api",
		}
		original_request = getattr(frappe.local, "request", None)
		try:
			for referrer, expected in cases.items():
				with self.subTest(referrer=referrer):
					frappe.local.request = SimpleNamespace(
						path="/api/method/commera.api.ping", headers={"Referer": referrer}
					)
					self.assertEqual(telemetry.get_entry(), expected)
		finally:
			frappe.local.request = original_request

	def test_entry_from_page_path(self):
		cases = {"/commera": "dashboard", "/commera/orders": "dashboard", "/products/shirt": "storefront"}
		original_request = getattr(frappe.local, "request", None)
		try:
			for path, expected in cases.items():
				with self.subTest(path=path):
					frappe.local.request = SimpleNamespace(path=path, headers={})
					self.assertEqual(telemetry.get_entry(), expected)
		finally:
			frappe.local.request = original_request

	def test_entry_for_import(self):
		frappe.flags.in_import = True
		try:
			self.assertEqual(telemetry.get_entry(), "import")
		finally:
			frappe.flags.in_import = False


class TestActiveSite(IntegrationTestCase):
	def tearDown(self):
		frappe.set_user("Administrator")

	def test_dashboard_visit_reports_active_site_once_a_day(self):
		frappe.set_user("Administrator")
		with capturing() as mock_capture:
			dashboard.get_context(frappe._dict())

		self.assertEqual(captured_names(mock_capture), ["active_site"])
		self.assertEqual(mock_capture.call_args.kwargs["interval"], "1d")

	def test_guest_reports_nothing(self):
		frappe.set_user("Guest")
		with capturing() as mock_capture, self.assertRaises(frappe.Redirect):
			dashboard.get_context(frappe._dict())
		mock_capture.assert_not_called()


class TestTelemetryBuckets(IntegrationTestCase):
	def test_count_bucket(self):
		cases = {0: "0", 1: "1", 2: "2-5", 5: "2-5", 6: "6-20", 20: "6-20", 21: "21-100", 100: "21-100"}
		for count, expected in {**cases, 101: "101+"}.items():
			with self.subTest(count=count):
				self.assertEqual(telemetry.count_bucket(count), expected)

	def test_duration_bucket(self):
		cases = {None: "unknown", 0: "<1m", 59: "<1m", 60: "1-5m", 299: "1-5m", 300: "5-15m"}
		for seconds, expected in {**cases, 900: "15-60m", 3599: "15-60m", 3600: "1h+"}.items():
			with self.subTest(seconds=seconds):
				self.assertEqual(telemetry.duration_bucket(seconds), expected)

	def test_only_a_provider_shipped_in_commera_is_named(self):
		self.assertEqual(telemetry.get_provider(GATEWAY_SETTINGS), GATEWAY_SLUG)
		self.assertEqual(telemetry.get_provider("Shiprocket Shipping Settings"), "shiprocket")
		self.assertEqual(telemetry.get_provider("System Settings"), "other")
		self.assertEqual(telemetry.get_provider(None), "other")

	def test_only_a_theme_shipped_in_commera_is_named(self):
		self.assertEqual(telemetry.get_theme(SHIPPED_THEME), SHIPPED_THEME)
		self.assertEqual(telemetry.get_theme("Zz No Such Theme"), "custom")


class TestOnboardingStepEvents(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(frappe.cache.delete_value, onboarding_api.ONBOARDING_STARTED_CACHE_KEY)
		frappe.cache.delete_value(onboarding_api.ONBOARDING_STARTED_CACHE_KEY)
		onboarding.set_setup_status("")
		if not frappe.db.exists("User", OWNER):
			user = frappe.new_doc("User")
			user.email, user.first_name = OWNER, "Zz"
			user.flags.no_welcome_mail = True
			user.insert(ignore_permissions=True)
			user.add_roles("System Manager")

	def start_onboarding(self, minutes_ago: int):
		frappe.cache.set_value(
			onboarding_api.ONBOARDING_STARTED_CACHE_KEY, add_to_date(now_datetime(), minutes=-minutes_ago)
		)

	def test_opening_onboarding_records_its_start_once(self):
		self.start_onboarding(10)
		started_at = frappe.cache.get_value(onboarding_api.ONBOARDING_STARTED_CACHE_KEY)
		onboarding_api.get_onboarding()
		self.assertEqual(frappe.cache.get_value(onboarding_api.ONBOARDING_STARTED_CACHE_KEY), started_at)

		frappe.cache.delete_value(onboarding_api.ONBOARDING_STARTED_CACHE_KEY)
		onboarding_api.get_onboarding()
		self.assertTrue(frappe.cache.get_value(onboarding_api.ONBOARDING_STARTED_CACHE_KEY))

	def test_onboarding_start_survives_the_setup_wizard_cache_clear(self):
		self.start_onboarding(10)
		frappe.clear_cache()
		self.assertTrue(frappe.cache.get_value(onboarding_api.ONBOARDING_STARTED_CACHE_KEY))

	def test_profile_step(self):
		self.start_onboarding(10)
		frappe.set_user(OWNER)
		with capturing() as mock_capture:
			onboarding_api.save_profile("Zz Owner")

		self.assertEqual(
			properties_of(mock_capture, "onboarding_step_completed"),
			{"step": "you", "had_erpnext": True, "duration_bucket": "5-15m"},
		)

	def test_store_step_adopting_an_existing_company(self):
		self.start_onboarding(2)
		with capturing() as mock_capture:
			onboarding_api.start_store_setup(**STORE)

		self.assertEqual(
			properties_of(mock_capture, "onboarding_step_completed"),
			{"step": "store", "had_erpnext": True, "duration_bucket": "1-5m"},
		)

	def test_store_step_on_a_fresh_site(self):
		with (
			patch("frappe.is_setup_complete", return_value=False),
			patch("frappe.enqueue"),
			capturing() as mock_capture,
		):
			onboarding_api.start_store_setup(**STORE)

		self.assertEqual(
			properties_of(mock_capture, "onboarding_step_completed"),
			{"step": "store", "had_erpnext": False, "duration_bucket": "unknown"},
		)

	def test_done_step(self):
		self.start_onboarding(90)
		with capturing() as mock_capture:
			onboarding_api.complete_onboarding()

		self.assertEqual(
			properties_of(mock_capture, "onboarding_step_completed"),
			{"step": "done", "had_erpnext": True, "duration_bucket": "1h+"},
		)

	def test_a_refused_step_reports_nothing(self):
		frappe.set_user(OWNER)
		with capturing() as mock_capture, self.assertRaises(frappe.MandatoryError):
			onboarding_api.save_profile(" ")
		mock_capture.assert_not_called()


class TestProviderEnabledEvent(IntegrationTestCase):
	def setUp(self):
		self.addCleanup(frappe.clear_document_cache, GATEWAY_SETTINGS, GATEWAY_SETTINGS)
		self.addCleanup(frappe.db.rollback)
		frappe.clear_document_cache(GATEWAY_SETTINGS, GATEWAY_SETTINGS)

	def test_enabling_a_provider(self):
		with capturing() as mock_capture:
			save_payment_integration(GATEWAY_SLUG, 1, GATEWAY_CREDENTIALS)

		self.assertEqual(
			properties_of(mock_capture, "provider_enabled"), {"kind": "payment", "provider": GATEWAY_SLUG}
		)

	def test_saving_an_enabled_provider_again_reports_nothing(self):
		save_payment_integration(GATEWAY_SLUG, 1, GATEWAY_CREDENTIALS)
		with capturing() as mock_capture:
			save_payment_integration(GATEWAY_SLUG, 1, {"key_id": "rzp_test_edited"})
		self.assertNotIn("provider_enabled", captured_names(mock_capture))

	def test_disabling_a_provider_reports_nothing(self):
		save_payment_integration(GATEWAY_SLUG, 1, GATEWAY_CREDENTIALS)
		with capturing() as mock_capture:
			save_payment_integration(GATEWAY_SLUG, 0, {})
		self.assertNotIn("provider_enabled", captured_names(mock_capture))

	def test_a_refused_enable_reports_nothing(self):
		save_payment_integration(GATEWAY_SLUG, 0, {"key_id": "", "key_secret": None})
		with capturing() as mock_capture, self.assertRaises(frappe.ValidationError):
			save_payment_integration(GATEWAY_SLUG, 1, {"key_id": "rzp_test_zz"})
		self.assertNotIn("provider_enabled", captured_names(mock_capture))


class TestProductEvents(ProductOnboardingTestCase):
	def test_a_product_without_options(self):
		with capturing() as mock_capture:
			create_product(title=f"Zz Telemetry Plain {self.suffix}", collection=self.item_group)

		self.assertEqual(properties_of(mock_capture, "product_created"), {"source": "manual"})

	def test_a_product_with_options(self):
		with capturing() as mock_capture:
			create_product(
				title=f"Zz Telemetry Options {self.suffix}",
				collection=self.item_group,
				options=[{"attribute": self.attribute, "values": ATTRIBUTE_VALUES[:2]}],
			)

		self.assertEqual(properties_of(mock_capture, "product_created"), {"source": "options"})

	def test_a_refused_product_reports_nothing(self):
		with capturing() as mock_capture, self.assertRaises(frappe.ValidationError):
			create_product(title="New Item Zz", collection=self.item_group)
		mock_capture.assert_not_called()

	def test_loading_samples_reports_one_load_and_no_products(self):
		frappe.db.savepoint("telemetry_samples")
		self.addCleanup(frappe.db.rollback, save_point="telemetry_samples")
		self.assertFalse(get_sample_product_names(), "the site already carries sample products")

		with capturing() as mock_capture:
			load_sample_products()

		self.assertEqual(captured_names(mock_capture), ["sample_products_loaded"])

	def test_an_erpnext_import(self):
		ensure_attribute_exists(SIZE_ATTRIBUTE, DEFAULT_SIZE_VALUE, "OS")
		log = create_configurator_log()
		with capturing() as mock_capture, patch.object(frappe.db, "commit"):
			erpnext_import.import_items([self.make_plain_item()], log.name, import_id=f"test-{self.suffix}")

		self.assertEqual(captured_names(mock_capture), ["products_imported"])
		self.assertEqual(
			properties_of(mock_capture, "products_imported"), {"source": "erpnext", "count_bucket": "1"}
		)


class TestCsvImportEvent(RunImportTestCase):
	def setUp(self):
		ensure_attribute_exists(OPTION_ATTRIBUTE, "Zinc", "ZNC")
		ensure_attribute_exists(SIZE_ATTRIBUTE, DEFAULT_SIZE_VALUE, "OS")
		super().setUp()

	def test_a_csv_import_reports_one_import_and_no_products(self):
		with capturing() as mock_capture:
			run_import(self.make_import_file())

		self.assertEqual(captured_names(mock_capture), ["products_imported"])
		self.assertEqual(
			properties_of(mock_capture, "products_imported"), {"source": "csv", "count_bucket": "1"}
		)

	def test_a_refused_import_reports_nothing(self):
		with capturing() as mock_capture, self.assertRaises(frappe.ValidationError):
			run_import(self.make_import_file(), image_assignments='"just a string"')
		mock_capture.assert_not_called()


class TestThemeEvents(IntegrationTestCase):
	def setUp(self):
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(frappe.db.rollback)
		self.addCleanup(frappe.clear_cache)

	def test_switching_theme_reports_where_it_came_from_and_the_first_switch(self):
		activate_theme(OTHER_THEME)
		frappe.defaults.clear_default(THEME_SWITCHED_KEY)

		with capturing() as mock_capture:
			activate_theme(SHIPPED_THEME)
		self.assertEqual(
			properties_of(mock_capture, "theme_activated"),
			{"theme": SHIPPED_THEME, "previous_theme": OTHER_THEME, "first_switch": True},
		)

		with capturing() as mock_capture:
			activate_theme(OTHER_THEME)
		self.assertFalse(properties_of(mock_capture, "theme_activated")["first_switch"])

	def test_activating_the_live_theme_again_reports_nothing(self):
		activate_theme(SHIPPED_THEME)
		with capturing() as mock_capture:
			activate_theme(SHIPPED_THEME)
		mock_capture.assert_not_called()

	def test_a_refused_activation_reports_nothing(self):
		with capturing() as mock_capture, self.assertRaises(frappe.ValidationError):
			activate_theme("Zz No Such Theme")
		mock_capture.assert_not_called()

	def test_editing_a_theme_reports_once_a_day(self):
		with capturing() as mock_capture:
			save_theme_settings(SHIPPED_THEME, categories_title="Zz Categories")

		self.assertEqual(properties_of(mock_capture, "theme_edited"), {"theme": SHIPPED_THEME})
		self.assertEqual(mock_capture.call_args.kwargs["interval"], "1d")

	def test_publishing_a_theme_layout_reports_an_edit(self):
		frappe.db.delete("Theme Layout", {"theme": SHIPPED_THEME, "page": "index"})
		editor = get_editor(SHIPPED_THEME)
		with capturing() as mock_capture:
			publish_layout(SHIPPED_THEME, "index", editor["default_layout"], editor["revision"])

		self.assertEqual(properties_of(mock_capture, "theme_edited"), {"theme": SHIPPED_THEME})
		self.assertEqual(mock_capture.call_args.kwargs["interval"], "1d")

	@unittest.skipUnless(is_builder_installed(), "Frappe Builder is not installed on this site")
	def test_a_builder_theme_is_created_edited_and_made_live_as_custom(self):
		with capturing() as mock_capture:
			create_builder_theme(BUILDER_THEME)
		self.assertEqual(captured_names(mock_capture), ["theme_created"])

		with capturing() as mock_capture:
			publish_theme(BUILDER_THEME)
			make_theme_live(BUILDER_THEME)

		self.assertEqual(properties_of(mock_capture, "theme_edited"), {"theme": "custom"})
		self.assertEqual(properties_of(mock_capture, "theme_activated")["theme"], "custom")


def counting_raw():
	return patch("commera.telemetry_scan.telemetry.count_bucket", side_effect=lambda count: count)


class TestSiteProfile(IntegrationTestCase):
	def test_nothing_is_queried_when_telemetry_is_off(self):
		with (
			patch("commera.telemetry_scan.is_enabled", return_value=False),
			patch("commera.telemetry_scan.get_site_profile") as mock_profile,
			capturing() as mock_capture,
		):
			telemetry_scan.send_site_profile()

		mock_profile.assert_not_called()
		mock_capture.assert_not_called()

	def test_site_profile_is_sent_when_telemetry_is_on(self):
		with patch("commera.telemetry_scan.is_enabled", return_value=True), capturing() as mock_capture:
			telemetry_scan.send_site_profile()

		properties = properties_of(mock_capture, "site_profile")
		self.assertEqual(set(properties), set(telemetry_scan.get_site_profile()))
		self.assertLess(len(json.dumps(properties)), 4096)

	def test_site_profile_values_are_counts_not_names(self):
		standard_themes = set(frappe.get_all("Shop Theme", filters={"is_standard": 1}, pluck="name"))
		for key, value in telemetry_scan.get_site_profile().items():
			with self.subTest(key=key):
				if isinstance(value, list):
					self.assertTrue(all(SLUG_PATTERN.match(slug) for slug in value), f"{key}={value!r}")
				elif isinstance(value, str):
					self.assertIn(value, BUCKETS | standard_themes | {"custom"})
				else:
					self.assertTrue(
						value is None or isinstance(value, bool | int | float), f"{key}={value!r}"
					)
				self.assertNotIn("@", json.dumps(value))

	def test_markets_count_the_primary_market(self):
		self.assertEqual(telemetry_scan.get_store_profile()["markets"], len(get_markets()))
		self.assertGreaterEqual(telemetry_scan.get_store_profile()["markets"], 1)

	def test_a_failing_query_degrades_to_zero(self):
		with patch("frappe.db.sql", side_effect=Exception("table missing")):
			profile = telemetry_scan.get_site_profile()

		for key in ("orders_last_1d", "orders_last_30d", "products", "products_published"):
			self.assertEqual(profile[key], "0")
		for key in ("first_order_days_ago", "last_order_days_ago", "first_product_days_ago"):
			self.assertIsNone(profile[key])

	def test_a_storefront_order_moves_the_order_counts(self):
		with counting_raw():
			before = telemetry_scan.get_order_profile()
			make_test_sales_order(order_type="Shopping Cart")
			make_test_sales_order(order_type="Sales")
			after = telemetry_scan.get_order_profile()

		self.assertEqual(after["orders_last_1d"], before["orders_last_1d"] + 1)
		self.assertEqual(after["orders_last_30d"], before["orders_last_30d"] + 1)
		self.assertEqual(after["last_order_days_ago"], 0)


class TestSiteProfileCatalog(ProductOnboardingTestCase):
	def test_a_product_moves_the_product_count(self):
		with counting_raw():
			before = telemetry_scan.get_catalog_profile()
			create_product(title=f"Zz Telemetry Profile {self.suffix}", collection=self.item_group)
			after = telemetry_scan.get_catalog_profile()

		self.assertEqual(after["products"], before["products"] + 1)
		self.assertIsInstance(after["first_product_days_ago"], int)
