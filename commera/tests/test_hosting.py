# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import set_request

from commera import hosting
from commera.api.admin import customer_payments
from commera.orders import payments
from commera.plugins.custom import can_build_custom_plugins


class TestHostingHooks(IntegrationTestCase):
	def test_stock_site_is_not_mounted_or_isolated(self):
		set_request(method="GET", path="/commera")
		self.assertFalse(hosting.is_mounted())
		self.assertFalse(hosting.is_isolated())
		self.assertEqual(hosting.get_dashboard_boot(), {})
		self.assertEqual(hosting.get_mount_prefix(), "")

	def test_mount_header_marks_request_mounted_and_isolated(self):
		set_request(method="GET", path="/commera", headers={"X-Commera-Mount": "/s/acme/"})
		self.assertTrue(hosting.is_mounted())
		self.assertTrue(hosting.is_isolated())
		self.assertEqual(hosting.get_mount_prefix(), "/s/acme")

	def test_isolated_site_disables_custom_plugin_building(self):
		set_request(method="GET", path="/commera", headers={"X-Commera-Mount": "/s/acme"})
		self.assertFalse(can_build_custom_plugins("Administrator"))

	def test_isolated_commera_admin_can_onboard_and_publish(self):
		set_request(method="GET", path="/commera", headers={"X-Commera-Mount": "/s/acme"})
		with (
			patch("commera.hosting.is_commera_admin", return_value=True),
			patch("frappe.get_roles", return_value=["Commera Admin", "Website Manager"]),
		):
			self.assertTrue(hosting.can_run_onboarding("merchant@example.com"))
			self.assertTrue(hosting.can_publish_storefront("merchant@example.com"))
			self.assertTrue(hosting.can_manage_store_owner_settings("merchant@example.com"))
			hosting.require_store_owner_permission()

	def test_non_isolated_commera_admin_cannot_bypass_system_manager(self):
		set_request(method="GET", path="/commera")
		with (
			patch("commera.hosting.is_commera_admin", return_value=True),
			patch("frappe.get_roles", return_value=["Commera Admin", "Website Manager"]),
		):
			self.assertFalse(hosting.can_run_onboarding("merchant@example.com"))
			self.assertFalse(hosting.can_publish_storefront("merchant@example.com"))
			self.assertFalse(hosting.can_manage_store_owner_settings("merchant@example.com"))
			with self.assertRaises(frappe.PermissionError):
				hosting.require_store_owner_permission()

	def test_refund_sql_avoids_mariadb_syntax_on_postgres(self):
		from commera.shop_themes import layout_cache

		payout = frappe.qb.DocType("Payment Entry")
		request = frappe.qb.DocType("Gateway Payment Request")
		layout = frappe.qb.DocType("Theme Layout")
		with patch.object(frappe.db, "db_type", "postgres"):
			for mod in (customer_payments, payments):
				expr = mod.OriginalPaymentEntry(payout).get_sql()
				self.assertIn("CASE WHEN", expr)
				self.assertNotIn("STRAIGHT_JOIN", expr)
				self.assertFalse(expr.startswith("IF("))
				legacy_sql = mod.legacy_has_payout(request, "PE-0001").get_sql()
				self.assertIn("STRING_TO_ARRAY", legacy_sql)
				self.assertNotIn("FIND_IN_SET", legacy_sql)
			sha_sql = layout_cache.sha256_expr(layout.published_layout).get_sql()
			self.assertIn("SHA256", sha_sql)
			self.assertNotIn("SHA2(", sha_sql)
