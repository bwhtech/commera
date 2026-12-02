from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

import commera
from commera import telemetry
from commera.www import commera as dashboard


@contextmanager
def capturing():
	with (
		patch("commera.telemetry.is_enabled", return_value=True),
		patch("commera.telemetry.frappe_capture") as mock_capture,
	):
		yield mock_capture
		frappe.db.after_commit.run()


def captured_names(mock_capture) -> list[str]:
	return [call.args[0] for call in mock_capture.call_args_list]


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
