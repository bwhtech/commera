# Copyright (c) 2026, company@bwhstudios.com and Contributors

import importlib.util
import unittest

import frappe
from frappe.tests import IntegrationTestCase

HAS_FLOW = importlib.util.find_spec("frappe.flow") is not None
if HAS_FLOW:
	from frappe.flow.doctype.flow_skill.flow_skill import sync_skills
	from frappe.flow.lib.agent import sync_agents
	from frappe.flow.lib.tool import ToolContext

	from commera.flow_agents import GENERAL_ASSISTANT_SKILLS, call_api
	from commera.migrate import COMMERA_FLOW_SKILLS

AGENT = "commera/Merchant"


@unittest.skipUnless(HAS_FLOW, "Flow is not part of this Frappe version")
class TestMerchantAgent(IntegrationTestCase):
	def setUp(self):
		sync_skills()
		sync_agents()
		self.agent = frappe.get_doc("Flow Agent", AGENT)

	def tearDown(self):
		frappe.db.rollback()

	def test_it_has_every_store_skill_but_themes_and_plugins(self):
		skills = {row.skill for row in self.agent.skills}
		self.assertEqual(skills, set(COMMERA_FLOW_SKILLS) - set(GENERAL_ASSISTANT_SKILLS))
		self.assertLessEqual(set(GENERAL_ASSISTANT_SKILLS), set(COMMERA_FLOW_SKILLS))

	def test_it_cannot_write_records_or_run_code(self):
		tools = {tool.name for tool in self.agent.client_tools()}
		self.assertIn("commera__call_api", tools)
		self.assertFalse(tools & {"call_api", "create", "update", "delete", "run_action", "execute"})

	def test_it_calls_only_commera_apis(self):
		ctx = ToolContext(session_id="test", agent=AGENT, user=frappe.session.user)
		todo = frappe.get_doc({"doctype": "ToDo", "description": "Keep"}).insert()
		with self.assertRaisesRegex(ValueError, "not a Commera API"):
			call_api(method="frappe.client.delete", args={"doctype": "ToDo", "name": todo.name}, ctx=ctx)
		self.assertTrue(frappe.db.exists("ToDo", todo.name))
		frappe.db.rollback()
		orders = call_api(method="commera.api.admin.orders.get_orders", args={"page_length": 1}, ctx=ctx)
		self.assertIn("result", orders)

	def test_only_changes_ask_for_approval(self):
		tool = next(tool for tool in self.agent.client_tools() if tool.name == "commera__call_api")
		self.assertFalse(tool.requires_confirmation({"method": "commera.api.admin.orders.get_orders"}))
		self.assertTrue(tool.requires_confirmation({"method": "commera.api.admin.orders.confirm_order"}))
