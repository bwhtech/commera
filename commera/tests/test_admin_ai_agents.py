# Copyright (c) 2026, company@bwhstudios.com and Contributors
# See license.txt

"""Dashboard AI agents settings: reading and writing Frappe v16 MCP fields on System Settings."""

import sys
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from commera.api.admin.ai_agents import (
	MCP_DOCS_URL,
	SYSTEM_SETTINGS_DOCTYPE,
	get_ai_agent_settings,
	is_mcp_settings_available,
	save_ai_agent_settings,
)
from commera.platform.roles import COMMERA_ADMIN, add_commera_roles
from commera.www import commera as dashboard


class TestAdminAiAgents(IntegrationTestCase):
	def setUp(self):
		settings = frappe.get_doc(SYSTEM_SETTINGS_DOCTYPE)
		original = {
			"enable_mcp": settings.enable_mcp,
			"server_name": settings.server_name,
			"agent_instructions": settings.agent_instructions,
		}
		self.addCleanup(self.restore_system_settings, original)

	def restore_system_settings(self, original: dict):
		with self.set_user("Administrator"):
			settings = frappe.get_doc(SYSTEM_SETTINGS_DOCTYPE)
			settings.update(original)
			settings.save()
			frappe.clear_document_cache(SYSTEM_SETTINGS_DOCTYPE, SYSTEM_SETTINGS_DOCTYPE)

	def create_commera_admin(self) -> str:
		add_commera_roles()
		email = f"mcp-admin-{frappe.generate_hash(length=6)}@example.com"
		user = frappe.get_doc(
			{
				"doctype": "User",
				"email": email,
				"first_name": "Commera",
				"last_name": "Admin",
				"enabled": 1,
				"send_welcome_email": 0,
				"roles": [{"role": COMMERA_ADMIN}],
			}
		).insert(ignore_permissions=True)
		return user.name

	def test_reads_mcp_settings_from_system_settings(self):
		settings = frappe.get_doc(SYSTEM_SETTINGS_DOCTYPE)
		settings.enable_mcp = 1
		settings.server_name = "Summer Store"
		settings.agent_instructions = "Check stock before offering discounts."
		settings.save()

		data = get_ai_agent_settings()

		self.assertEqual(data["enable_mcp"], 1)
		self.assertEqual(data["server_name"], "Summer Store")
		self.assertEqual(data["agent_instructions"], "Check stock before offering discounts.")
		self.assertTrue(data["mcp_url"].endswith("/api/v2/mcp"))
		self.assertEqual(data["docs_url"], MCP_DOCS_URL)
		self.assertTrue(data["default_server_name"])
		self.assertTrue(data["can_write"])

	def test_saves_each_field_directly_on_system_settings(self):
		save_ai_agent_settings(
			enable_mcp=1,
			server_name="  Boutique MCP  ",
			agent_instructions="Line one.\nLine two.",
		)

		stored = frappe.get_doc(SYSTEM_SETTINGS_DOCTYPE)
		self.assertEqual(stored.enable_mcp, 1)
		self.assertEqual(stored.server_name, "Boutique MCP")
		self.assertEqual(stored.agent_instructions, "Line one.\nLine two.")

		# Partial single-field autosave must leave the other fields intact.
		updated = save_ai_agent_settings(enable_mcp=0)
		self.assertEqual(updated["enable_mcp"], 0)
		self.assertEqual(updated["server_name"], "Boutique MCP")
		self.assertEqual(updated["agent_instructions"], "Line one.\nLine two.")
		self.assertEqual(frappe.get_doc(SYSTEM_SETTINGS_DOCTYPE).enable_mcp, 0)

	def test_non_system_manager_cannot_read_or_write_mcp_settings(self):
		user = self.create_commera_admin()
		with self.set_user(user):
			self.assertFalse(is_mcp_settings_available())
			with self.assertRaises(frappe.PermissionError):
				get_ai_agent_settings()
			with self.assertRaises(frappe.PermissionError):
				save_ai_agent_settings(enable_mcp=0)

	def test_boot_gates_mcp_tab_on_framework_support_and_permission(self):
		with self.set_user("Administrator"), patch.object(frappe.db, "commit"):
			self.assertTrue(dashboard.get_boot().mcp_settings_available)

		# A None module entry makes the import fail, as it does before Frappe v16.62.
		with (
			self.set_user("Administrator"),
			patch.object(frappe.db, "commit"),
			patch.dict(sys.modules, {"frappe.mcp.access": None}),
		):
			self.assertFalse(dashboard.get_boot().mcp_settings_available)
			with self.assertRaises(frappe.ValidationError):
				get_ai_agent_settings()
			with self.assertRaises(frappe.ValidationError):
				save_ai_agent_settings(enable_mcp=1)
