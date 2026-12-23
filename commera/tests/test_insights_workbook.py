import json
import re
from unittest.mock import patch

import frappe
from frappe.core.doctype.user_permission.test_user_permission import create_user
from frappe.permissions import setup_custom_perms
from frappe.tests import IntegrationTestCase

from commera.patches import grant_commera_admin_dashboard_reads
from commera.roles import COMMERA_ADMIN, add_commera_roles
from commera.sdk import STORE_ORDER_TYPE
from commera.www import commera as dashboard_page

WORKBOOK_PATH = ("commera_ecommerce", "insights_workbook", "commera", "commera.json")
# A child table read without a parenttype filter is joined on its parent.
JOINED_CHILD_PARENTS = {"UOM Conversion Detail": "Item"}
READER = "insights-workbook-admin@example.com"


def read_workbook():
	with open(frappe.get_app_path("commera", *WORKBOOK_PATH)) as workbook:
		return json.load(workbook)


def get_filters(query):
	for operation in query["operations"]:
		if operation["type"] == "filter_group":
			yield from (rule for rule in operation["filters"] if "column" in rule)


def get_site_tables(query):
	"""The doctypes a query reads, each with the columns it joins in."""
	for operation in query["operations"]:
		if operation.get("table", {}).get("type") != "table":
			continue
		columns = [column["column_name"] for column in operation.get("select_columns", [])]
		yield operation["table"]["table_name"].removeprefix("tab"), columns


class TestInsightsWorkbook(IntegrationTestCase):
	"""These read the shipped file only, so they run on a site without Insights."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.workbook = read_workbook()
		cls.queries = cls.workbook["queries"]
		cls.charts = cls.workbook["charts"]

	def test_a_commera_admin_can_read_every_table_the_dashboards_query(self):
		self.addCleanup(frappe.db.rollback)
		add_commera_roles()
		create_user(READER, COMMERA_ADMIN)
		for name, query in self.queries.items():
			parents = [
				rule["value"] for rule in get_filters(query) if rule["column"]["column_name"] == "parenttype"
			]
			for doctype, _columns in get_site_tables(query):
				if doctype == "Singles":
					doctype = "Commera Settings"
				parent = None
				if frappe.get_meta(doctype).istable:
					parent = JOINED_CHILD_PARENTS.get(doctype) or parents[0]
				with self.subTest(query=name, doctype=doctype):
					self.assertTrue(
						frappe.has_permission(doctype, "read", user=READER, parent_doctype=parent)
					)

	def test_the_bin_patch_lets_an_existing_admin_read_stock(self):
		self.addCleanup(frappe.db.rollback)
		add_commera_roles()
		frappe.db.delete("Custom DocPerm", {"parent": "Bin", "role": COMMERA_ADMIN})

		grant_commera_admin_dashboard_reads.execute()

		create_user(READER, COMMERA_ADMIN)
		frappe.clear_cache(user=READER)
		self.assertTrue(frappe.has_permission("Bin", "read", user=READER))
		self.assertFalse(frappe.has_permission("Bin", "write", user=READER))

	def test_the_patch_adds_the_event_read_where_a_merchant_customized_its_permissions(self):
		self.addCleanup(frappe.db.rollback)
		add_commera_roles()
		setup_custom_perms("Storefront Analytics Event")
		row = {"parent": "Storefront Analytics Event", "role": COMMERA_ADMIN}
		frappe.db.delete("Custom DocPerm", row)

		grant_commera_admin_dashboard_reads.execute()

		self.assertEqual(frappe.db.get_value("Custom DocPerm", row, ["read", "write"]), (1, 0))

	def test_the_dashboards_need_the_island_and_the_installed_app(self):
		island = {"insights.dashboard.island.js": "/assets/insights/dist/js/insights.dashboard.island.js"}
		for apps, assets, expected in (
			(["frappe", "insights"], island, True),
			(["frappe", "insights"], {}, False),
			(["frappe"], island, False),
		):
			with (
				self.subTest(apps=apps, assets=bool(assets)),
				patch.object(dashboard_page.frappe, "get_installed_apps", return_value=apps),
				patch.object(dashboard_page, "get_assets_json", return_value=assets),
			):
				self.assertEqual(dashboard_page.has_insights_dashboards(), expected)

	def test_every_joined_column_exists(self):
		for name, query in self.queries.items():
			for doctype, columns in get_site_tables(query):
				if doctype == "Singles":
					continue
				for column in columns:
					with self.subTest(query=name, column=f"{doctype}.{column}"):
						self.assertTrue(frappe.get_meta(doctype).has_field(column))

	def test_order_queries_read_store_orders_only(self):
		for name in ("commera-orders", "commera-order-items", "commera-not-shipped"):
			order_types = [
				rule["value"]
				for rule in get_filters(self.queries[name])
				if rule["column"]["column_name"] == "order_type"
			]
			self.assertEqual(order_types, [STORE_ORDER_TYPE], name)

	def test_every_reference_stays_inside_the_workbook(self):
		for chart in self.charts.values():
			self.assertIn(chart["query"], self.queries)
		for dashboard in self.workbook["dashboards"].values():
			for item in dashboard["items"]:
				if item["type"] == "chart":
					self.assertIn(item["chart"], self.charts)
				if item["type"] == "filter":
					self.assert_filter_links_resolve(item)

	def assert_filter_links_resolve(self, item):
		for chart, link in item["links"].items():
			query = re.match(r"`(.+?)`\.`.+?`", link).group(1)
			self.assertEqual(self.charts[chart]["query"], query, f"{item['filter_name']} on {chart}")
