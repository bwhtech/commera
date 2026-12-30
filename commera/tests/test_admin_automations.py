# Copyright (c) 2026, company@bwhstudios.com and Contributors

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_to_date, now_datetime

from commera.abandoned_checkout.tracker import ABANDONED_CHECKOUT_DOCTYPE
from commera.api.admin import automations
from commera.automation.compat import FRAPPE_CHECKS_FLOW_AUTHORS
from commera.automation.reference_flows import (
	EVENT_MATCHED_CONDITION,
	LEGACY_TIMED_OUT_CONDITION,
	ensure_abandoned_checkout_flow,
	find_abandoned_checkout_flow_name,
	get_abandoned_checkout_flow_config,
	update_abandoned_checkout_flow_config,
)
from commera.emails.notifications import seed_customer_emails
from commera.platform.roles import COMMERA_ADMIN, add_commera_roles
from commera.www.commera import get_boot


class TestAdminAutomations(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		self.created_flows: list[str] = []
		self.created_runs: list[str] = []
		self.addCleanup(self.cleanup_records)
		self.addCleanup(frappe.clear_document_cache, "Commera Settings", "Commera Settings")
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("Administrator")
		add_commera_roles()
		seed_customer_emails()
		ensure_abandoned_checkout_flow()

	def cleanup_records(self):
		frappe.set_user("Administrator")
		for name in self.created_runs:
			if frappe.db.exists("Automation Run", name):
				frappe.delete_doc("Automation Run", name, force=True, ignore_permissions=True)
		for name in self.created_flows:
			if frappe.db.exists("Automation Flow", name):
				frappe.delete_doc("Automation Flow", name, force=True, ignore_permissions=True)
		flow_name = find_abandoned_checkout_flow_name()
		if flow_name:
			frappe.db.set_value(
				"Automation Flow",
				flow_name,
				{"enabled": 0, "disabled_reason": None},
				update_modified=False,
			)

	def make_user(self, email: str, roles: list[str]) -> str:
		if not frappe.db.exists("User", email):
			user = frappe.get_doc(
				{
					"doctype": "User",
					"email": email,
					"first_name": "Automation Test",
					"send_welcome_email": 0,
					"roles": [{"role": role} for role in roles],
				}
			).insert(ignore_permissions=True)
			return user.name
		return email

	def make_flow(
		self,
		title: str,
		*,
		document_type: str = "Sales Order",
		trigger_type: str = "Manual",
		enabled: int = 0,
		disabled_reason: str | None = None,
		action_count: int = 1,
	):
		actions = [
			{
				"step_type": "Action",
				"step_key": f"step_{idx + 1}",
				"action_type": "SetFieldValue",
				"params": '{"field": "title", "value": "Test"}',
			}
			for idx in range(action_count)
		]
		flow = frappe.get_doc(
			{
				"doctype": "Automation Flow",
				"title": title,
				"document_type": document_type,
				"trigger_type": trigger_type,
				"enabled": enabled,
				"run_as": "Automation User",
				"automation_user": "Administrator",
				"actions": actions,
			}
		).insert(ignore_permissions=True)
		self.created_flows.append(flow.name)
		if disabled_reason:
			frappe.db.set_value(
				"Automation Flow",
				flow.name,
				"disabled_reason",
				disabled_reason,
				update_modified=False,
			)
		return flow

	def make_run(self, flow_name: str, *, status: str = "Success", offset_minutes: int = 0):
		started = add_to_date(now_datetime(), minutes=offset_minutes)
		run = frappe.get_doc(
			{
				"doctype": "Automation Run",
				"automation": flow_name,
				"status": status,
				"reference_doctype": "Sales Order",
				"reference_name": f"SO-TEST-{abs(offset_minutes)}",
				"started_at": started,
				"error_summary": "Action failed" if status == "Failed" else "",
			}
		).insert(ignore_permissions=True, ignore_links=True)
		frappe.db.set_value("Automation Run", run.name, "creation", started, update_modified=False)
		self.created_runs.append(run.name)
		return run

	def test_get_automations_lists_tabs_search_sort_conditions_and_stats(self):
		alpha = self.make_flow("Alpha Order Flow", trigger_type="Doc Created", enabled=1, action_count=2)
		paused = self.make_flow(
			"Beta Paused Flow",
			trigger_type="Manual",
			enabled=0,
			disabled_reason="Too many consecutive failures",
			action_count=1,
		)
		self.make_run(alpha.name, status="Success", offset_minutes=-10)
		self.make_run(alpha.name, status="Failed", offset_minutes=-2)

		all_result = automations.get_automations(tab="all", sort_by="title", sort_order="asc")
		by_name = {row["name"]: row for row in all_result["automations"]}
		self.assertIn(alpha.name, by_name)
		self.assertIn(paused.name, by_name)
		self.assertEqual(by_name[alpha.name]["step_count"], 2)
		self.assertEqual(by_name[alpha.name]["run_count"], 2)
		self.assertEqual(by_name[alpha.name]["failed_count"], 1)
		self.assertEqual(by_name[alpha.name]["last_run_status"], "Failed")
		self.assertTrue(by_name[alpha.name]["enabled"])

		default_flow = find_abandoned_checkout_flow_name()
		self.assertTrue(by_name[default_flow]["is_abandoned_checkout_default"])
		self.assertEqual(by_name[default_flow]["step_count"], 2)
		self.assertGreaterEqual(all_result["tab_counts"]["enabled"], 1)
		self.assertGreaterEqual(all_result["tab_counts"]["paused"], 1)

		enabled_names = {row["name"] for row in automations.get_automations(tab="enabled")["automations"]}
		self.assertIn(alpha.name, enabled_names)
		self.assertNotIn(paused.name, enabled_names)

		paused_names = {row["name"] for row in automations.get_automations(tab="paused")["automations"]}
		self.assertIn(paused.name, paused_names)
		self.assertNotIn(alpha.name, paused_names)

		searched = automations.get_automations(search="Alpha Order")
		self.assertEqual([row["name"] for row in searched["automations"]], [alpha.name])

		filtered = automations.get_automations(conditions=[["trigger_type", "=", "Manual"]])
		filtered_names = {row["name"] for row in filtered["automations"]}
		self.assertIn(paused.name, filtered_names)
		self.assertNotIn(alpha.name, filtered_names)

	def test_set_automation_enabled_clears_disabled_reason_and_syncs_abandoned_checkout(self):
		flow_name = find_abandoned_checkout_flow_name()
		frappe.db.set_value(
			"Automation Flow",
			flow_name,
			{"enabled": 0, "disabled_reason": "Circuit breaker tripped"},
			update_modified=False,
		)

		enabled_row = automations.set_automation_enabled(flow_name, 1)
		self.assertTrue(enabled_row["enabled"])
		self.assertIsNone(enabled_row["disabled_reason"])
		self.assertEqual(self.abandoned_checkout_email_enabled(), 1)

		disabled_row = automations.set_automation_enabled(flow_name, 0)
		self.assertFalse(disabled_row["enabled"])
		self.assertEqual(self.abandoned_checkout_email_enabled(), 0)

	def test_direct_flow_save_syncs_abandoned_checkout_email_for_commera_admin(self):
		# On Frappe 16 only a System Manager may save a flow directly, see check_flow_author.
		roles = [COMMERA_ADMIN] if FRAPPE_CHECKS_FLOW_AUTHORS else [COMMERA_ADMIN, "System Manager"]
		admin_email = self.make_user("automation-admin@example.com", roles)
		flow_name = find_abandoned_checkout_flow_name()
		frappe.set_user(admin_email)

		flow = frappe.get_doc("Automation Flow", flow_name)
		flow.enabled = 1
		flow.save()
		self.assertEqual(self.abandoned_checkout_email_enabled(), 1)

		flow.reload()
		flow.enabled = 0
		flow.save()
		self.assertEqual(self.abandoned_checkout_email_enabled(), 0)

	def test_delete_automation_and_get_automation_runs(self):
		flow = self.make_flow("Flow With Runs", action_count=1)
		older = self.make_run(flow.name, status="Success", offset_minutes=-30)
		newer = self.make_run(flow.name, status="Failed", offset_minutes=-5)

		page_one = automations.get_automation_runs(flow.name, start=0, page_length=1)
		self.assertEqual(page_one["total"], 2)
		self.assertEqual([run["name"] for run in page_one["runs"]], [newer.name])
		self.assertEqual(page_one["runs"][0]["error_summary"], "Action failed")

		page_two = automations.get_automation_runs(flow.name, start=1, page_length=1)
		self.assertEqual([run["name"] for run in page_two["runs"]], [older.name])

		with self.assertRaises(frappe.LinkExistsError):
			automations.delete_automation(flow.name)

		unused = self.make_flow("Disposable Flow", action_count=1)
		deleted = automations.delete_automation(unused.name)
		self.assertEqual(deleted, {"name": unused.name})
		self.assertFalse(frappe.db.exists("Automation Flow", unused.name))

	def test_search_automation_doctypes_filters_curated_list_and_permissions(self):
		admin_email = self.make_user("automation-search-admin@example.com", [COMMERA_ADMIN])
		frappe.set_user(admin_email)

		read_results = automations.search_automation_doctypes(
			"DocType", "Abandoned", "name", 0, 20, {"ptype": "read"}
		)
		self.assertIn([ABANDONED_CHECKOUT_DOCTYPE], read_results)

		non_store = automations.search_automation_doctypes(
			"DocType", "User", "name", 0, 20, {"ptype": "read"}
		)
		self.assertEqual(non_store, [])

		create_results = automations.search_automation_doctypes(
			"DocType", "", "name", 0, 50, {"ptype": "create"}
		)
		for row in create_results:
			self.assertTrue(frappe.has_permission(row[0], ptype="create"))

	def test_unprivileged_user_cannot_access_automations_api(self):
		shopper = self.make_user("automation-shopper@example.com", ["Website Manager"])
		flow_name = find_abandoned_checkout_flow_name()
		frappe.set_user(shopper)

		with self.assertRaises(frappe.PermissionError):
			automations.get_automations()
		with self.assertRaises(frappe.PermissionError):
			automations.set_automation_enabled(flow_name, 1)
		with self.assertRaises(frappe.PermissionError):
			automations.delete_automation(flow_name)
		with self.assertRaises(frappe.PermissionError):
			automations.get_automation_runs(flow_name)
		with self.assertRaises(frappe.PermissionError):
			automations.search_automation_doctypes("DocType", "", "name", 0, 20, {})

	def test_ensure_flow_upgrades_legacy_wait_outcome_branch_for_builder(self):
		flow_name = find_abandoned_checkout_flow_name()
		flow = frappe.get_doc("Automation Flow", flow_name)
		flow.actions[1].step_condition = LEGACY_TIMED_OUT_CONDITION
		flow.actions[2].branch = "If"
		flow.save(ignore_permissions=True)

		ensure_abandoned_checkout_flow()
		flow.reload()
		self.assertEqual(flow.actions[1].step_condition, EVENT_MATCHED_CONDITION)
		self.assertEqual(flow.actions[2].branch, "Else")

	def test_get_recovery_config_returns_missing_state_without_inserting_on_get(self):
		flow_name = find_abandoned_checkout_flow_name()
		frappe.delete_doc("Automation Flow", flow_name, force=True, ignore_permissions=True)
		self.assertIsNone(find_abandoned_checkout_flow_name())

		config = get_abandoned_checkout_flow_config()
		self.assertIsNone(config["flow_name"])
		self.assertFalse(config["enabled"])
		self.assertIsNone(find_abandoned_checkout_flow_name())

		recreated = update_abandoned_checkout_flow_config(enabled=True)
		self.assertTrue(recreated["flow_name"])
		self.assertTrue(recreated["enabled"])
		self.assertTrue(frappe.db.exists("Automation Flow", recreated["flow_name"]))

	def test_run_counts_and_stats_respect_row_level_permissions(self):
		flow = self.make_flow("Scoped Runs Flow", action_count=1)
		admin_run = self.make_run(flow.name, status="Failed", offset_minutes=-5)
		admin_email = self.make_user("automation-scoped-admin@example.com", [COMMERA_ADMIN])
		own_run = self.make_run(flow.name, status="Success", offset_minutes=-10)
		frappe.db.set_value("Automation Run", own_run.name, "owner", admin_email, update_modified=False)

		perm_name = frappe.db.get_value(
			"Custom DocPerm", {"parent": "Automation Run", "role": COMMERA_ADMIN}, "name"
		)
		self.assertTrue(perm_name)
		original_if_owner = frappe.db.get_value("Custom DocPerm", perm_name, "if_owner")
		frappe.db.set_value("Custom DocPerm", perm_name, "if_owner", 1, update_modified=False)
		frappe.clear_cache(doctype="Automation Run")
		self.addCleanup(frappe.clear_cache, doctype="Automation Run")
		self.addCleanup(
			frappe.db.set_value,
			"Custom DocPerm",
			perm_name,
			"if_owner",
			original_if_owner,
			update_modified=False,
		)
		frappe.set_user(admin_email)
		runs_result = automations.get_automation_runs(flow.name)
		self.assertEqual(runs_result["automation"], flow.name)
		self.assertEqual(runs_result["total"], 1)
		self.assertEqual([r["name"] for r in runs_result["runs"]], [own_run.name])
		self.assertNotIn(admin_run.name, [r["name"] for r in runs_result["runs"]])

		list_result = automations.get_automations(search="Scoped Runs Flow")
		row = list_result["automations"][0]
		self.assertEqual(row["run_count"], 1)
		self.assertEqual(row["failed_count"], 0)
		self.assertEqual(row["last_run_status"], "Success")

	def test_boot_reports_system_manager_role_for_automation_editor(self):
		frappe.set_user("Administrator")
		self.assertTrue(get_boot()["is_system_manager"])

		admin_email = self.make_user("automation-boot-admin@example.com", [COMMERA_ADMIN])
		frappe.set_user(admin_email)
		self.assertFalse(get_boot()["is_system_manager"])

	def abandoned_checkout_email_enabled(self) -> int:
		row = frappe.db.get_value(
			"Commera Email",
			{"parent": "Commera Settings", "parenttype": "Commera Settings", "email": "abandoned_checkout"},
			"enabled",
		)
		return int(row or 0)
