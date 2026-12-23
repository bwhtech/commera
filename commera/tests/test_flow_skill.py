# Copyright (c) 2026, company@bwhstudios.com and Contributors

import importlib.util
import unittest
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from commera.api.admin.catalog import create_product
from commera.api.admin.discounts import save_discount
from commera.migrate import COMMERA_FLOW_SKILLS, enable_commera_flow_skill
from commera.plugins.custom import get_custom_plugins, has_studio_islands
from commera.tests.test_admin_orders import ITEM_GROUP, make_test_sales_order
from commera.www import commera as dashboard

HAS_FLOW = importlib.util.find_spec("frappe.flow") is not None
if HAS_FLOW:
	from frappe.flow.assistant.assistant import ASSISTANT_AGENT_NAME, sync_builtin_assistant
	from frappe.flow.doctype.flow_skill.flow_skill import sync_skills
	from frappe.flow.lib.tool import ToolContext
	from frappe.flow.tools.builtins import call_api, create, delete, update

READ_APIS = (
	"commera.api.admin.catalog.get_products",
	"commera.api.admin.catalog.get_product",
	"commera.api.admin.catalog.get_top_products",
	"commera.api.admin.catalog.get_pricing_rows",
	"commera.api.admin.orders.get_orders",
	"commera.api.admin.orders.get_order",
	"commera.api.admin.orders.get_overview",
	"commera.api.admin.inventory.get_inventory",
	"commera.api.admin.inventory.get_stock_movements",
	"commera.api.admin.discounts.get_discounts",
	"commera.api.admin.discounts.get_discount",
	"commera.api.admin.analytics.get_revenue_report",
	"commera.api.admin.analytics.get_inventory_report",
	"commera.api.admin.analytics.get_storefront_report",
)
DETAIL_APIS = (
	"commera.api.admin.catalog.get_product",
	"commera.api.admin.orders.get_order",
	"commera.api.admin.discounts.get_discount",
)


@unittest.skipUnless(HAS_FLOW, "Frappe Flow is not installed")
class TestFlowSkill(IntegrationTestCase):
	def setUp(self):
		frappe.db.rollback()

	def tearDown(self):
		frappe.db.rollback()

	def test_the_skills_sync_as_flow_skills(self):
		synced = sync_skills()
		for skill in COMMERA_FLOW_SKILLS:
			with self.subTest(skill):
				self.assertIn(skill, synced)
				self.assertEqual(frappe.db.get_value("Flow Skill", skill, "app"), "commera")

	def test_the_skills_are_user_invocable_and_visible_in_flow(self):
		for skill in COMMERA_FLOW_SKILLS:
			enable_commera_flow_skill(skill)
			self.assertEqual(frappe.db.get_value("Flow Skill", skill, "user_invocable"), 1, skill)
		frappe.get_doc(
			{
				"doctype": "Flow Model",
				"title": f"ZZ Flow Model {frappe.generate_hash(length=6)}",
				"model_id": "openai/gpt-4o-mini",
				"enabled": 1,
			}
		).insert()
		sync_builtin_assistant()
		invocable = [
			row["name"] for row in frappe.get_doc("Flow Agent", ASSISTANT_AGENT_NAME).invocable_skills()
		]
		self.assertLessEqual(set(COMMERA_FLOW_SKILLS), set(invocable))

	def test_reads_run_without_approval_and_writes_still_ask(self):
		for path in READ_APIS:
			self.assertFalse(call_api.requires_confirmation({"method": path}), path)
		for path in (
			"commera.api.admin.catalog.create_product",
			"commera.api.admin.catalog.set_variant_price",
			"commera.api.admin.orders.fulfil_order",
		):
			self.assertTrue(call_api.requires_confirmation({"method": path}), path)

	def test_list_and_report_apis_run_in_a_read_only_transaction(self):
		ctx = ToolContext(session_id="test", agent="test", user=frappe.session.user, read_only=True)
		for path in READ_APIS:
			if path in DETAIL_APIS:
				continue
			with self.subTest(path):
				call_api(method=path, ctx=ctx)

	def test_detail_apis_never_write(self):
		item_template = create_product(
			title=f"ZZ Flow Product {frappe.generate_hash(length=6)}", category=ITEM_GROUP, price=100
		)["name"]
		sales_order = make_test_sales_order().name
		discount = save_discount(
			{
				"method": "Code",
				"discount_type": "Amount Off Order",
				"value_type": "Percentage",
				"value": 10,
				"code": f"zz{frappe.generate_hash(length=6)}",
			}
		)["name"]
		args_by_path = {
			"commera.api.admin.catalog.get_product": {"item_template": item_template},
			"commera.api.admin.orders.get_order": {"sales_order": sales_order},
			"commera.api.admin.discounts.get_discount": {"name": discount},
		}
		self.assertEqual(set(args_by_path), set(DETAIL_APIS))

		for path, args in args_by_path.items():
			with self.subTest(path):
				writes_before = frappe.db.transaction_writes
				frappe.get_attr(path)(**args)
				self.assertEqual(frappe.db.transaction_writes, writes_before)

	def test_the_custom_plugin_steps_run_with_flow_tools(self):
		if not has_studio_islands():
			self.skipTest("Frappe has no Studio islands")
		ctx = ToolContext(session_id="test", agent="test", user=frappe.session.user)
		app = f"zz-flow-{frappe.generate_hash(length=6)}"

		create(
			doctype="Studio App",
			records=[
				{
					"app_title": "ZZ Flow Tracker",
					"app_name": app,
					"route": f"plugin-{app}",
					"publish_as_island": 1,
					"show_on_desktop": 0,
				}
			],
			ctx=ctx,
		)
		page = create(
			doctype="Studio Page",
			records=[{"studio_app": app, "page_title": "Tracker", "route": "/tracker"}],
			ctx=ctx,
		)["created"][0]
		plugin = create(
			doctype="Commera Custom Plugin",
			records=[{"title": "ZZ Flow Tracker", "icon": "repeat", "studio_app": app}],
			ctx=ctx,
		)["created"][0]
		self.assertEqual(self.get_plugin(plugin).state, "draft")
		self.assertEqual(frappe.db.get_value("Studio App", app, "app_home"), page)

		update(
			doctype="Commera Custom Plugin",
			names=[plugin],
			values={"share_with_users": 1, "hidden_pages": [page], "enabled": 0},
			ctx=ctx,
		)
		changed = self.get_plugin(plugin)
		self.assertEqual((changed.state, changed.hidden_pages), ("off", [page]))
		self.assertTrue(changed.share_with_users)

		delete(doctype="Commera Custom Plugin", names=[plugin], ctx=ctx)
		self.assertTrue(frappe.db.exists("Studio App", app))

	def get_plugin(self, name):
		return next(plugin for plugin in get_custom_plugins() if plugin.name == name)


class TestFlowPanelSocket(IntegrationTestCase):
	def test_the_dashboard_tells_the_flow_panel_its_socket_port(self):
		with patch.dict(frappe.local.conf, {"socketio_port": 9123}), patch.object(frappe.db, "commit"):
			self.assertEqual(dashboard.get_boot().socketio_port, 9123)
