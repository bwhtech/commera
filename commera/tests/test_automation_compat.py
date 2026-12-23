from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from commera.abandoned_checkout.recovery import AUDIENCE_ANYONE
from commera.api.admin import automations
from commera.automation.compat import FRAPPE_CHECKS_FLOW_AUTHORS, has_role_permission
from commera.automation.reference_flows import (
	ensure_abandoned_checkout_flow,
	get_send_step,
	update_abandoned_checkout_flow_config,
)
from commera.automation.templates import TEMPLATE_CATALOG
from commera.roles import COMMERA_ADMIN, add_commera_roles


class TestFlowAuthorsOnFrappe16(IntegrationTestCase):
	"""Frappe 16 runs every flow as a trusted one, so Commera must decide who may write one."""

	def setUp(self):
		super().setUp()
		self.addCleanup(frappe.db.rollback)
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("Administrator")
		add_commera_roles()
		self.flow_name = ensure_abandoned_checkout_flow()
		self.enterContext(patch("commera.automation.compat.FRAPPE_CHECKS_FLOW_AUTHORS", False))
		self.commera_admin = self.make_user("flow-commera-admin@example.com", COMMERA_ADMIN)

	def make_user(self, email: str, *roles: str) -> str:
		user = frappe.get_doc(
			{"doctype": "User", "email": email, "first_name": "Flow", "send_welcome_email": 0}
		).insert(ignore_permissions=True, ignore_if_duplicate=True)
		user.add_roles(*roles)
		return user.name

	def build_flow(self, title: str):
		return frappe.get_doc(
			{
				"doctype": "Automation Flow",
				"title": title,
				"document_type": "Customer",
				"trigger_type": "Manual",
				"actions": [
					{
						"step_key": "wait",
						"step_type": "Wait",
						"params": '{"value": 1, "unit": "Hours"}',
					}
				],
			}
		)

	def test_a_commera_admin_cannot_write_a_flow(self):
		frappe.set_user(self.commera_admin)
		with self.assertRaises(frappe.PermissionError):
			self.build_flow("Written by a Commera Admin").insert()

	def test_a_commera_admin_cannot_change_what_a_flow_does(self):
		frappe.set_user(self.commera_admin)
		changes = {
			"step": lambda flow: get_send_step(flow).update({"params": '{"audience": "Anyone"}'}),
			"new step": lambda flow: flow.append(
				"actions",
				{"step_key": "more", "step_type": "Wait", "params": '{"value": 1, "unit": "Hours"}'},
			),
			"filters": lambda flow: flow.update({"filters": '[["status", "=", "Abandoned"]]'}),
		}
		# Frappe 17 puts the old user back by itself.
		if not FRAPPE_CHECKS_FLOW_AUTHORS:
			changes["user it runs as"] = lambda flow: flow.update({"automation_user": self.commera_admin})
		for name, change in changes.items():
			with self.subTest(name):
				flow = frappe.get_doc("Automation Flow", self.flow_name)
				change(flow)
				with self.assertRaises(frappe.PermissionError):
					flow.save()

	def test_a_request_cannot_claim_that_commera_wrote_the_flow(self):
		frappe.set_user(self.commera_admin)
		flow = self.build_flow("Forged").as_dict()
		flow.update({"flags": {"flow_written_by_commera": True}, "flow_written_by_commera": True})
		with self.assertRaises(frappe.PermissionError):
			frappe.get_doc(flow).insert()

	def test_a_commera_admin_can_switch_flows_and_use_commera_settings(self):
		frappe.set_user(self.commera_admin)
		self.assertTrue(automations.set_automation_enabled(self.flow_name, 1)["enabled"])
		self.assertFalse(automations.set_automation_enabled(self.flow_name, 0)["enabled"])

		config = update_abandoned_checkout_flow_config(delay_hours=24, audience=AUDIENCE_ANYONE)
		self.assertEqual((config["delay_hours"], config["audience"]), (24, AUDIENCE_ANYONE))

		created = automations.create_automation_from_template(TEMPLATE_CATALOG[0]["id"])
		self.assertTrue(automations.set_automation_enabled(created["name"], 1)["enabled"])

		# The permission from Commera's code ends with that save.
		with self.assertRaises(frappe.PermissionError):
			self.build_flow("After a template").insert()

	def test_a_system_manager_can_write_a_flow(self):
		frappe.set_user(self.make_user("flow-manager@example.com", COMMERA_ADMIN, "System Manager"))
		flow = self.build_flow("Written by a System Manager").insert()
		flow.title = "Changed by a System Manager"
		flow.save()

	def test_role_permission_follows_the_users_roles(self):
		self.assertTrue(has_role_permission("Customer", "write", self.commera_admin))
		self.assertFalse(has_role_permission("Customer", "delete", self.commera_admin))
