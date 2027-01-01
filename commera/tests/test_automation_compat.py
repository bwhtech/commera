from unittest.mock import patch

import frappe
from frappe.api import v1, v2
from frappe.tests import IntegrationTestCase

from commera.abandoned_checkout.recovery import AUDIENCE_ANYONE
from commera.api.admin import automations
from commera.automation.compat import FRAPPE_CHECKS_FLOW_AUTHORS, has_role_permission
from commera.automation.reference_flows import (
	EVENT_MATCHED_CONDITION,
	LEGACY_TIMED_OUT_CONDITION,
	ensure_abandoned_checkout_flow,
	get_send_step,
	update_abandoned_checkout_flow_config,
)
from commera.automation.templates import TEMPLATE_CATALOG
from commera.platform.roles import COMMERA_ADMIN, add_commera_roles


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
			"step order": lambda flow: get_send_step(flow).update({"idx": 9}),
			"step name": lambda flow: get_send_step(flow).update({"name": "missing"}),
			"nothing": lambda flow: None,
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

	def test_a_commera_admin_cannot_change_a_step_on_its_own(self):
		"""The REST API saves the step first and its flow second, so the flow looks unchanged."""
		step = get_send_step(frappe.get_doc("Automation Flow", self.flow_name))
		change = {"params": '{"audience": "Anyone"}'}
		new_step = {
			"parent": self.flow_name,
			"parenttype": "Automation Flow",
			"parentfield": "actions",
			"step_key": "more",
			"step_type": "Wait",
			"params": '{"value": 1, "unit": "Hours"}',
		}
		saved_step = frappe.parse_json(frappe.as_json({**step.as_dict(), **change}))
		requests = {
			"v1 update": (
				{"data": frappe.as_json(change)},
				lambda: v1.update_doc("Automation Action", step.name),
			),
			"v2 update": (change, lambda: v2.update_doc("Automation Action", step.name)),
			"v1 create": ({"data": frappe.as_json(new_step)}, lambda: v1.create_doc("Automation Action")),
			"v2 create": (new_step, lambda: v2.create_doc("Automation Action")),
			"v1 delete": ({}, lambda: v1.delete_doc("Automation Action", step.name)),
			"v2 delete": ({}, lambda: v2.delete_doc("Automation Action", step.name)),
			"client save": ({}, lambda: frappe.client.save(saved_step)),
		}
		before = self.get_steps()
		self.addCleanup(setattr, frappe.local, "form_dict", frappe.local.form_dict)
		frappe.set_user(self.commera_admin)
		for name, (data, send) in requests.items():
			with self.subTest(name):
				frappe.local.form_dict = frappe._dict(data)
				with self.assertRaises(frappe.PermissionError):
					send()
				self.assertEqual(self.get_steps(), before)

	def test_a_commera_admin_cannot_rename_merge_or_discard_a_flow(self):
		other = self.build_flow("Other").insert().name
		step = frappe.db.get_value("Automation Action", {"parent": other}, "name")
		frappe.set_user(self.commera_admin)
		requests = {
			"rename": lambda: frappe.client.rename_doc("Automation Flow", other, "renamed"),
			"merge": lambda: frappe.client.rename_doc("Automation Flow", other, self.flow_name, merge=True),
			"discard": lambda: frappe.get_doc("Automation Flow", other).discard(),
			# force skips the doctype's own rename setting.
			"rename step": lambda: frappe.get_doc("Automation Action", step).rename("renamed", force=True),
		}
		for name, send in requests.items():
			with self.subTest(name), self.assertRaises(frappe.PermissionError):
				send()
		self.assertEqual(frappe.db.get_value("Automation Flow", other, "docstatus"), 0)
		self.assertTrue(frappe.db.exists("Automation Action", step))

	def test_a_commera_admin_can_delete_a_flow(self):
		flow = self.build_flow("Unused").insert()
		frappe.set_user(self.commera_admin)
		automations.delete_automation(flow.name)
		self.assertFalse(frappe.db.exists("Automation Flow", flow.name))

	def get_steps(self) -> list[dict]:
		return frappe.get_all(
			"Automation Action",
			filters={"parent": self.flow_name},
			fields=["name", "step_key", "step_type", "action_type", "params"],
			order_by="idx",
		)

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

	def test_a_commera_admin_can_restore_a_deleted_recovery_flow(self):
		frappe.delete_doc("Automation Flow", self.flow_name)
		frappe.set_user(self.commera_admin)
		config = update_abandoned_checkout_flow_config(delay_hours=24)
		self.assertEqual(config["delay_hours"], 24)

	def test_a_commera_admin_can_open_settings_of_a_legacy_recovery_flow(self):
		flow = frappe.get_doc("Automation Flow", self.flow_name)
		_wait, if_row, send_row = flow.actions
		if_row.step_condition = LEGACY_TIMED_OUT_CONDITION
		send_row.branch = "If"
		flow.save()

		frappe.set_user(self.commera_admin)
		ensure_abandoned_checkout_flow()
		self.assertEqual(
			frappe.db.get_value("Automation Action", if_row.name, "step_condition"), EVENT_MATCHED_CONDITION
		)

	def test_a_commera_admin_can_switch_a_scheduled_flow_without_a_next_run(self):
		flow = self.build_flow("Scheduled")
		flow.update({"trigger_type": "Scheduled", "cron_expression": "0 0 * * *"})
		flow.insert()
		flow.db_set("next_run", None)

		frappe.set_user(self.commera_admin)
		self.assertTrue(automations.set_automation_enabled(flow.name, 1)["enabled"])

	def test_a_system_manager_can_write_a_flow(self):
		frappe.set_user(self.make_user("flow-manager@example.com", COMMERA_ADMIN, "System Manager"))
		flow = self.build_flow("Written by a System Manager").insert()
		flow.title = "Changed by a System Manager"
		flow.save()

	def test_role_permission_follows_the_users_roles(self):
		self.assertTrue(has_role_permission("Customer", "write", self.commera_admin))
		self.assertFalse(has_role_permission("Customer", "delete", self.commera_admin))
