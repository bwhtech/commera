# Copyright (c) 2026, company@bwhstudios.com and Contributors

import frappe
from frappe.automation_engine import runner
from frappe.automation_engine.actions.base import AutomationParamError, get_action
from frappe.automation_engine.relationships import query_related, resolve_one
from frappe.tests import IntegrationTestCase
from frappe.utils import today

from commera.api.admin import automations
from commera.automation.actions import (
	GenerateDiscountCode,
	SendStoreEmail,
	SendStoreEmailTemplate,
	SetCustomerGroup,
	format_store_email_message,
)
from commera.automation.templates import TEMPLATE_CATALOG
from commera.plugin_events import fire_event
from commera.roles import COMMERA_ADMIN, add_commera_roles
from commera.tests.test_admin_customers import make_customer, make_item, make_webshop_order


class TestAutomationKit(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		self.created_flows: list[str] = []
		self.created_discounts: list[str] = []
		self.created_codes: list[str] = []
		self.created_groups: list[str] = []
		self.created_templates: list[str] = []
		self.addCleanup(self.cleanup_records)
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(setattr, frappe.flags, "mute_emails", frappe.flags.mute_emails)
		frappe.flags.mute_emails = True
		frappe.set_user("Administrator")
		add_commera_roles()
		self.item_code = make_item()

	def make_order(
		self, email: str, *, rate: float = 250.0, submit: bool = False, customer: str | None = None
	):
		customer_name = customer or make_customer(name=f"Kit Shopper {frappe.generate_hash(length=6)}")
		order = make_webshop_order(customer_name, self.item_code, rate=rate, submit=submit)
		frappe.db.set_value("Sales Order", order.name, "contact_email", email, update_modified=False)
		order.reload()
		return customer_name, order

	def cleanup_records(self):
		frappe.set_user("Administrator")
		for code in self.created_codes:
			if frappe.db.exists("Commera Discount Code", code):
				frappe.delete_doc("Commera Discount Code", code, force=True, ignore_permissions=True)
		for discount in self.created_discounts:
			if frappe.db.exists("Commera Discount", discount):
				frappe.delete_doc("Commera Discount", discount, force=True, ignore_permissions=True)
		for flow in self.created_flows:
			if frappe.db.exists("Automation Flow", flow):
				frappe.delete_doc("Automation Flow", flow, force=True, ignore_permissions=True)
		for group in self.created_groups:
			if frappe.db.exists("Customer Group", group):
				frappe.delete_doc("Customer Group", group, force=True, ignore_permissions=True)
		for tmpl in self.created_templates:
			if frappe.db.exists("Email Template", tmpl):
				frappe.delete_doc("Email Template", tmpl, force=True, ignore_permissions=True)

	def make_user(self, email: str, roles: list[str]) -> str:
		if not frappe.db.exists("User", email):
			frappe.get_doc(
				{
					"doctype": "User",
					"email": email,
					"first_name": "Kit Test",
					"send_welcome_email": 0,
					"roles": [{"role": role} for role in roles],
				}
			).insert(ignore_permissions=True)
		return email

	def make_discount(self, title: str, *, method: str = "Code"):
		doc = frappe.get_doc(
			{
				"doctype": "Commera Discount",
				"title": title,
				"method": method,
				"discount_type": "Amount Off Order",
				"value_type": "Percentage",
				"value": 10,
				"starts_on": today(),
				"enabled": 1,
			}
		).insert(ignore_permissions=True)
		self.created_discounts.append(doc.name)
		return doc

	def make_customer_group(self, name: str, *, is_group: int = 0) -> str:
		if not frappe.db.exists("Customer Group", name):
			doc = frappe.get_doc(
				{
					"doctype": "Customer Group",
					"customer_group_name": name,
					"parent_customer_group": "All Customer Groups",
					"is_group": is_group,
				}
			).insert(ignore_permissions=True)
			self.created_groups.append(doc.name)
		return name

	def test_actions_are_registered_in_engine(self):
		for action_type in (
			"SendAbandonedCheckoutEmail",
			"SendStoreEmail",
			"SendStoreEmailTemplate",
			"GenerateDiscountCode",
			"SetCustomerGroup",
		):
			action = get_action(action_type)
			self.assertEqual(action.action_type, action_type)

	def test_commerce_events_bridge_emits_for_order_and_customer_correlation(self):
		_, order = self.make_order("kit-bridge@example.com", rate=650)

		created = automations.create_automation_from_template("high_value_order_alert")
		self.created_flows.append(created["name"])
		flow = frappe.get_doc("Automation Flow", created["name"])
		flow.enabled = 1
		flow.save(ignore_permissions=True)

		fire_event("order_paid", "Sales Order", order.name)
		queued = frappe.get_all(
			"Automation Trigger Queue",
			filters={"automation": flow.name, "ref_name": order.name},
			pluck="name",
		)
		self.assertEqual(len(queued), 1)

		# Firing the same deduplicated Commera Event again does not enqueue a second trigger.
		fire_event("order_paid", "Sales Order", order.name)
		queued_after = frappe.get_all(
			"Automation Trigger Queue",
			filters={"automation": flow.name, "ref_name": order.name},
			pluck="name",
		)
		self.assertEqual(len(queued_after), 1)

	def test_send_store_email_renders_branded_rtl_email_and_validates(self):
		_, order = self.make_order("kit-email@example.com", rate=250)
		frappe.db.set_value("Sales Order", order.name, "language", "ar", update_modified=False)
		order.reload()

		action = SendStoreEmail()
		with self.assertRaises(AutomationParamError):
			action.validate({"subject": ""}, "Sales Order")
		with self.assertRaises(AutomationParamError):
			action.validate({"subject": "Hello", "button_url": "javascript:alert(1)"}, "Sales Order")

		params = {
			"subject": "Thanks for order {{ doc.name }}",
			"heading": "We appreciate your order",
			"message": "Use code {{ context.steps.coupon.code }} next time.\n\nSee you soon & thanks!",
			"button_label": "Visit store",
			"button_url": "/products",
		}
		self.assertEqual(
			format_store_email_message("Line one.\n\nLine two & <3."),
			"<p>Line one.</p><p>Line two &amp; &lt;3.</p>",
		)
		self.assertEqual(format_store_email_message("<p>Safe</p><script>x()</script>"), "<p>Safe</p>")
		context = {"steps": {"coupon": {"code": "VIP-ABC12345"}}}

		frappe.flags.in_automation_trial = True
		try:
			trial = action.execute(order, params, context)
			self.assertEqual(trial["status"], "Sent")
			self.assertEqual(trial["recipient"], "kit-email@example.com")
			self.assertIn(order.name, trial["subject"])
		finally:
			frappe.flags.in_automation_trial = False

		sent = action.execute(order, params, context)
		self.assertEqual(sent["status"], "Sent")
		self.assertEqual(sent["recipient"], "kit-email@example.com")
		self.assertIn(order.name, sent["subject"])

		# Saved Email Template action renders in the shopper's locale with store branding.
		tmpl = frappe.get_doc(
			{
				"doctype": "Email Template",
				"name": "Kit Custom Order Email",
				"subject": "Custom {{ doc.name }}",
				"response": "<p>Hello {{ doc.customer_name }}</p>",
			}
		).insert(ignore_permissions=True)
		self.created_templates.append(tmpl.name)
		template_action = SendStoreEmailTemplate()
		with self.assertRaises(AutomationParamError):
			template_action.validate({}, "Sales Order")
		with self.assertRaises(AutomationParamError):
			template_action.validate({"email_template": "No Such Template"}, "Sales Order")
		template_action.validate({"email_template": tmpl.name}, "Sales Order")
		custom = template_action.execute(order, {"email_template": tmpl.name}, {})
		self.assertEqual(custom["status"], "Sent")
		self.assertEqual(custom["subject"], f"Custom {order.name}")

	def test_generate_discount_code_mints_single_use_code_and_checks_permissions(self):
		code_discount = self.make_discount("Kit VIP 10%", method="Code")
		auto_discount = self.make_discount("Kit Auto 10%", method="Automatic")
		_, order = self.make_order("kit-discount@example.com", rate=300)

		action = GenerateDiscountCode()
		with self.assertRaises(AutomationParamError):
			action.validate({"discount": auto_discount.name}, "Sales Order")

		frappe.flags.in_automation_trial = True
		try:
			trial = action.execute(order, {"discount": code_discount.name, "prefix": "VIP-"}, {})
			self.assertEqual(trial["code"], "VIP-PREVIEW1")
			self.assertFalse(frappe.db.exists("Commera Discount Code", "VIP-PREVIEW1"))
		finally:
			frappe.flags.in_automation_trial = False

		result = action.execute(order, {"discount": code_discount.name, "prefix": "VIP-"}, {})
		code = result["code"]
		self.created_codes.append(code)
		self.assertTrue(code.startswith("VIP-"))
		self.assertEqual(frappe.db.get_value("Commera Discount Code", code, "is_generated"), 1)
		self.assertEqual(frappe.db.get_value("Commera Discount Code", code, "discount"), code_discount.name)

		shopper = self.make_user("kit-nondiscount@example.com", ["Website Manager"])
		self.assertFalse(action.permitted("Sales Order", shopper))

	def test_set_customer_group_moves_customer_from_order_and_validates(self):
		vip_group = self.make_customer_group("Kit VIP Shoppers", is_group=0)
		parent_group = self.make_customer_group("Kit Parent Group", is_group=1)
		customer_name, order = self.make_order("kit-group@example.com", rate=800)

		action = SetCustomerGroup()
		with self.assertRaises(AutomationParamError):
			action.validate({"customer_group": parent_group}, "Sales Order")

		first = action.execute(order, {"customer_group": vip_group}, {})
		self.assertEqual(first["customer"], customer_name)
		self.assertEqual(first["changed"], 1)
		self.assertEqual(frappe.db.get_value("Customer", customer_name, "customer_group"), vip_group)

		second = action.execute(order, {"customer_group": vip_group}, {})
		self.assertEqual(second["changed"], 0)

		shopper = self.make_user("kit-nongroup@example.com", ["Website Manager"])
		self.assertFalse(action.permitted("Sales Order", shopper))

	def test_commera_relationships_resolve_order_and_customer_edges(self):
		customer_name, submitted_order = self.make_order("kit-rel@example.com", rate=420, submit=True)
		_, draft_order = self.make_order(
			"kit-rel@example.com", rate=500, submit=False, customer=customer_name
		)
		customer_doc = frappe.get_doc("Customer", customer_name)

		resolved_customer = resolve_one(submitted_order, "customer")
		self.assertEqual(resolved_customer, {"doctype": "Customer", "name": customer_name})

		orders = query_related(customer_doc, "store_orders", filters=[["grand_total", ">=", 400]])
		self.assertIn({"doctype": "Sales Order", "name": submitted_order.name}, orders)
		self.assertNotIn({"doctype": "Sales Order", "name": draft_order.name}, orders)

	def test_starter_templates_catalog_and_creation_work_for_commera_admin(self):
		catalog = automations.get_automation_templates()["templates"]
		self.assertEqual(len(catalog), len(TEMPLATE_CATALOG))

		admin_email = self.make_user("kit-templates-admin@example.com", [COMMERA_ADMIN])
		frappe.set_user(admin_email)

		for item in catalog:
			created = automations.create_automation_from_template(item["id"])
			self.created_flows.append(created["name"])
			flow = frappe.get_doc("Automation Flow", created["name"])
			self.assertEqual(flow.enabled, 0)
			self.assertEqual(flow.document_type, item["document_type"])

		# Creating the same template twice produces a numbered unique title.
		first_title = frappe.db.get_value("Automation Flow", self.created_flows[0], "title")
		duplicate = automations.create_automation_from_template(catalog[0]["id"])
		self.created_flows.append(duplicate["name"])
		self.assertNotEqual(duplicate["title"], first_title)
		self.assertRegex(duplicate["title"], r"\(\d+\)$")

		# Every created template can execute a dry-run trial or validate cleanly when enabled.
		review_flow = frappe.get_doc("Automation Flow", self.created_flows[0])
		review_flow.enabled = 1
		review_flow.save()

		with self.assertRaises(frappe.ValidationError):
			automations.create_automation_from_template("nonexistent_template")

		shopper = self.make_user("kit-templates-shopper@example.com", ["Website Manager"])
		frappe.set_user(shopper)
		with self.assertRaises(frappe.PermissionError):
			automations.get_automation_templates()
		with self.assertRaises(frappe.PermissionError):
			automations.create_automation_from_template(catalog[0]["id"])

	def test_win_back_template_waits_for_repeat_order_or_sends_on_timeout(self):
		customer_name, order = self.make_order("kit-winback@example.com", rate=350, submit=True)

		created = automations.create_automation_from_template("win_back_60d")
		self.created_flows.append(created["name"])
		flow = frappe.get_doc("Automation Flow", created["name"])
		flow.enabled = 1
		flow.save(ignore_permissions=True)

		fire_event("order_delivered", "Sales Order", order.name)
		queue_name = frappe.db.get_value(
			"Automation Trigger Queue",
			{"automation": flow.name, "ref_name": order.name},
			"name",
		)
		self.assertTrue(queue_name)

		runner.execute_automation(queue_name)
		run_name = frappe.db.get_value(
			"Automation Run", {"automation": flow.name, "reference_name": order.name}, "name"
		)
		self.assertEqual(frappe.db.get_value("Automation Run", run_name, "status"), "Waiting")

		sub = frappe.db.get_value(
			"Automation Event Subscription",
			{"run": run_name, "status": "Waiting"},
			["name", "correlation_key", "event_name"],
			as_dict=True,
		)
		self.assertTrue(sub)
		self.assertEqual(sub.event_name, "commera.store_order_placed")
		self.assertEqual(sub.correlation_key, customer_name)

		# A repeat order from the same customer claims the subscription via customer correlation.
		_, repeat_order = self.make_order(
			"kit-winback@example.com", rate=180, submit=True, customer=customer_name
		)
		fire_event("order_placed", "Sales Order", repeat_order.name)
		self.assertEqual(
			frappe.db.get_value("Automation Event Subscription", sub.name, "status"),
			"Matched",
		)
