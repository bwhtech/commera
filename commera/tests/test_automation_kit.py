# Copyright (c) 2026, company@bwhstudios.com and Contributors

from unittest import skipUnless
from unittest.mock import patch

import frappe
from frappe.automation_engine import runner
from frappe.automation_engine.actions.base import AutomationParamError, get_action
from frappe.automation_engine.relationships import query_related, resolve_one
from frappe.tests import IntegrationTestCase
from frappe.utils import add_to_date, now_datetime, today

from commera.abandoned_checkout.recovery import unsubscribe_recovery_email
from commera.api.admin import automations
from commera.automation.actions import (
	GenerateDiscountCode,
	IssueGiftCard,
	SendStoreEmail,
	SendStoreEmailTemplate,
	SetCustomerGroup,
	format_store_email_message,
	render_store_email,
	render_store_email_template,
	validate_button_url,
)
from commera.automation.compat import FRAPPE_CHECKS_FLOW_AUTHORS
from commera.automation.templates import TEMPLATE_CATALOG
from commera.events.outbox import fire_event
from commera.platform.roles import COMMERA_ADMIN, add_commera_roles
from commera.sdk.shop import subscribe_to_newsletter
from commera.tests import get_test_configurator
from commera.tests.test_admin_customers import make_customer, make_item, make_webshop_order


class TestAutomationKit(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		self.created_flows: list[str] = []
		self.created_discounts: list[str] = []
		self.created_codes: list[str] = []
		self.created_groups: list[str] = []
		self.created_templates: list[str] = []
		self.created_oos: list[str] = []
		self.created_reviews: list[str] = []
		self.created_variants: list[str] = []
		self.created_quotations: list[str] = []
		self.created_perms: list[str] = []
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
		for oos in self.created_oos:
			if frappe.db.exists("OOS Notify Subscription", oos):
				frappe.delete_doc("OOS Notify Subscription", oos, force=True, ignore_permissions=True)
		for review in self.created_reviews:
			if frappe.db.exists("Product Review", review):
				frappe.delete_doc("Product Review", review, force=True, ignore_permissions=True)
		for variant in self.created_variants:
			if frappe.db.exists("Style Attribute Variant", variant):
				frappe.delete_doc("Style Attribute Variant", variant, force=True, ignore_permissions=True)
		for quotation in self.created_quotations:
			if frappe.db.exists("Quotation", quotation):
				qdoc = frappe.get_doc("Quotation", quotation)
				if qdoc.docstatus == 1:
					qdoc.cancel()
				frappe.delete_doc("Quotation", quotation, force=True, ignore_permissions=True)
		if self.created_perms:
			for perm in self.created_perms:
				if frappe.db.exists("Custom DocPerm", perm):
					frappe.delete_doc("Custom DocPerm", perm, force=True, ignore_permissions=True)
			add_commera_roles()
			frappe.clear_cache()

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
			"SendQuoteReminder",
			"GenerateDiscountCode",
			"IssueGiftCard",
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
		for bad_url in (
			"javascript:alert(1)",
			"/javascript:alert(1)",
			"/data:text/html,<script>x()</script>",
			"/mailto:test@example.com",
			"//evil.example/phish",
			"https://[",
			"/bad\\path",
			"/bad\npath",
		):
			with self.assertRaises(AutomationParamError, msg=bad_url):
				validate_button_url(bad_url)
		self.assertTrue(validate_button_url("/products").endswith("/products"))
		self.assertEqual(validate_button_url("https://example.com/shop"), "https://example.com/shop")

		# Shopper-supplied HTML inside a plain-text message is escaped instead of turning into markup.
		frappe.db.set_value(
			"Sales Order",
			order.name,
			"customer_name",
			'<a href="https://evil.test">Claim</a>',
			update_modified=False,
		)
		order.reload()
		_, rendered_plain = render_store_email(
			order,
			{"subject": "Hello", "message": "Hi {{ doc.customer_name }}"},
			{},
			{"name": "Store"},
		)
		self.assertNotIn("<a href=", rendered_plain["args"]["message_html"])
		self.assertIn("&lt;a href=", rendered_plain["args"]["message_html"])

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

		# Saved Email Template uses response_ (respecting use_html), restricted rendering, and sanitization.
		tmpl = frappe.get_doc(
			{
				"doctype": "Email Template",
				"name": "Kit Custom Order Email",
				"subject": "Custom {{ doc.name }}",
				"use_html": 1,
				"response": "<p>Stale plain text</p>",
				"response_html": "<p>HTML {{ doc.name }}</p><script>x()</script>",
			}
		).insert(ignore_permissions=True)
		self.created_templates.append(tmpl.name)
		template_action = SendStoreEmailTemplate()
		with self.assertRaises(AutomationParamError):
			template_action.validate({}, "Sales Order")
		with self.assertRaises(AutomationParamError):
			template_action.validate({"email_template": "No Such Template"}, "Sales Order")
		template_action.validate({"email_template": tmpl.name}, "Sales Order")
		rendered_subject, rendered_kwargs = render_store_email_template(
			order, {"email_template": tmpl.name}, {}, {"name": "Store"}
		)
		self.assertEqual(rendered_subject, f"Custom {order.name}")
		self.assertIn(f"HTML {order.name}", rendered_kwargs["message"])
		self.assertNotIn("Stale plain text", rendered_kwargs["message"])
		self.assertNotIn("<script>", rendered_kwargs["message"])
		custom = template_action.execute(order, {"email_template": tmpl.name}, {})
		self.assertEqual(custom["status"], "Sent")
		self.assertEqual(custom["subject"], f"Custom {order.name}")

		# Marketing audience on SendStoreEmailTemplate checks consent, appends storefront unsubscribe, and honors opt-out.
		tpl_email = f"kit-tpl-mkt-{frappe.generate_hash(length=6)}@example.com"
		_, tpl_order = self.make_order(tpl_email, rate=200)
		self.assertEqual(
			template_action.execute(
				tpl_order, {"email_template": tmpl.name, "audience": "Email Subscribers"}, {}
			)["status"],
			"Skipped",
		)
		subscribe_to_newsletter(tpl_email)
		with patch("frappe.sendmail") as mock_sendmail:
			sent_tpl = template_action.execute(
				tpl_order, {"email_template": tmpl.name, "audience": "Email Subscribers"}, {}
			)
			self.assertEqual(sent_tpl["status"], "Sent")
			mock_sendmail.assert_called_once()
			body = mock_sendmail.call_args.kwargs["message"]
			self.assertIn("abandoned-checkout-unsubscribe", body)
			self.assertFalse(mock_sendmail.call_args.kwargs["add_unsubscribe_link"])

		# An HTML comment mentioning unsubscribe_url cannot suppress the clickable opt-out anchor.
		comment_tmpl = frappe.get_doc(
			{
				"doctype": "Email Template",
				"name": f"Kit Comment Unsub {frappe.generate_hash(length=6)}",
				"subject": "Promo",
				"use_html": 1,
				"response_html": "<p>Sale</p><!-- {{ unsubscribe_url }} -->",
			}
		).insert(ignore_permissions=True)
		self.created_templates.append(comment_tmpl.name)
		with patch("frappe.sendmail") as mock_comment_mail:
			template_action.execute(
				tpl_order, {"email_template": comment_tmpl.name, "audience": "Email Subscribers"}, {}
			)
			comment_body = mock_comment_mail.call_args.kwargs["message"]
			self.assertIn('<a href="', comment_body)
			self.assertIn("abandoned-checkout-unsubscribe", comment_body)

		# A real anchor pointing to unsubscribe_url is preserved without appending a duplicate footer.
		anchor_tmpl = frappe.get_doc(
			{
				"doctype": "Email Template",
				"name": f"Kit Anchor Unsub {frappe.generate_hash(length=6)}",
				"subject": "Promo",
				"use_html": 1,
				"response_html": '<p>Sale</p><a href="{{ unsubscribe_url }}">Opt out</a>',
			}
		).insert(ignore_permissions=True)
		self.created_templates.append(anchor_tmpl.name)
		with patch("frappe.sendmail") as mock_anchor_mail:
			template_action.execute(
				tpl_order, {"email_template": anchor_tmpl.name, "audience": "Email Subscribers"}, {}
			)
			anchor_body = mock_anchor_mail.call_args.kwargs["message"]
			self.assertEqual(anchor_body.count("abandoned-checkout-unsubscribe"), 1)

		unsubscribe_recovery_email(tpl_email)
		self.assertEqual(
			template_action.execute(
				tpl_order, {"email_template": tmpl.name, "audience": "Email Subscribers"}, {}
			)["status"],
			"Skipped",
		)

	def test_a_store_email_keeps_the_merchants_html_and_shows_shopper_values_as_text(self):
		_, order = self.make_order("kit-values@example.com")
		order.customer_name = 'Ben & Jerry\'s <a href="https://shopper.example">Claim</a><img src="/x.png">'
		# Frappe stores rich text already escaped.
		order.shipping_address = 'B &amp; J Road<br><b style="color:red">Riyadh</b>'
		body = (
			'<p>Hi {{ doc.customer_name }}, <a href="https://store.example">shop again</a></p>'
			"<p>{{ doc.shipping_address }}</p>"
		)
		template = frappe.get_doc(
			{
				"doctype": "Email Template",
				"name": f"Kit Values {frappe.generate_hash(length=6)}",
				"subject": "For {{ doc.name }}",
				"use_html": 1,
				"response_html": body,
			}
		).insert(ignore_permissions=True)
		self.created_templates.append(template.name)

		_, message = render_store_email(order, {"subject": "Hello", "message": body}, {}, {"name": "Store"})
		_, from_template = render_store_email_template(
			order, {"email_template": template.name}, {}, {"name": "Store"}
		)

		for html in (message["args"]["message_html"], from_template["message"]):
			self.assertIn("Hi Ben &amp; Jerry", html)
			self.assertIn("&lt;a href=", html)
			self.assertNotIn('<a href="https://shopper.example"', html)
			self.assertNotIn("<img", html)
			self.assertIn('<a href="https://store.example"', html)
			self.assertIn("<p>B &amp; J Road<br><b>Riyadh</b></p>", html)

	def test_a_store_email_without_values_is_sent_as_written(self):
		_, order = self.make_order("kit-plain-html@example.com")
		_, message = render_store_email(
			order, {"subject": "Hello", "message": "<p>Ben &amp; Jerry</p>"}, {}, {"name": "Store"}
		)
		self.assertEqual(message["args"]["message_html"], "<p>Ben &amp; Jerry</p>")

	@skipUnless(FRAPPE_CHECKS_FLOW_AUTHORS, "Frappe 16 trusts every flow, see check_flow_author")
	def test_an_untrusted_flow_cannot_reach_frappe_db_in_an_email_template(self):
		_, order = self.make_order("kit-untrusted@example.com", rate=250)
		admin_email = self.make_user("kit-untrusted-tpl@example.com", [COMMERA_ADMIN])
		unsafe_tmpl = frappe.get_doc(
			{
				"doctype": "Email Template",
				"name": "Kit Unsafe Template",
				"subject": "Hi",
				"use_html": 1,
				"response_html": "{{ frappe.db.get_value('User', 'Administrator', 'email') }}",
			}
		).insert(ignore_permissions=True)
		self.created_templates.append(unsafe_tmpl.name)
		untrusted_rule = frappe._dict(owner=admin_email, modified_by=admin_email)
		with self.assertRaises(frappe.ValidationError):
			render_store_email_template(
				order, {"email_template": unsafe_tmpl.name}, {"rule": untrusted_rule}, {"name": "Store"}
			)

	def test_generate_discount_code_mints_single_use_code(self):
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

	@skipUnless(FRAPPE_CHECKS_FLOW_AUTHORS, "Frappe 16 does not ask an action who may use it")
	def test_actions_are_not_offered_without_permission_on_what_they_change(self):
		shopper = self.make_user("kit-shopper@example.com", ["Website Manager"])
		for action in (GenerateDiscountCode(), IssueGiftCard(), SetCustomerGroup()):
			with self.subTest(action.action_type):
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
		self.assertTrue(automations.set_automation_enabled(self.created_flows[0], 1)["enabled"])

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

	def test_win_back_suppresses_repeat_order_before_wait_and_checks_consent(self):
		# Order 2 placed before the worker starts WaitForEvent must still suppress win-back on timeout.
		email = f"kit-winback-race-{frappe.generate_hash(length=6)}@example.com"
		subscribe_to_newsletter(email)
		customer_name, order1 = self.make_order(email, rate=300, submit=True)

		created = automations.create_automation_from_template("win_back_60d")
		self.created_flows.append(created["name"])
		flow = frappe.get_doc("Automation Flow", created["name"])
		flow.enabled = 1
		flow.save(ignore_permissions=True)

		fire_event("order_delivered", "Sales Order", order1.name)
		queue_name = frappe.db.get_value(
			"Automation Trigger Queue", {"automation": flow.name, "ref_name": order1.name}, "name"
		)
		# Place a newer store order before the worker executes WaitForEvent.
		_, _order2 = self.make_order(email, rate=220, submit=True, customer=customer_name)

		runner.execute_automation(queue_name)
		run_name = frappe.db.get_value(
			"Automation Run", {"automation": flow.name, "reference_name": order1.name}, "name"
		)
		sub = frappe.db.get_value(
			"Automation Event Subscription",
			{"run": run_name, "status": "Waiting"},
			["name", "resume_queue"],
			as_dict=True,
		)
		frappe.db.set_value(
			"Automation Event Subscription",
			sub.name,
			"expires_at",
			add_to_date(now_datetime(), minutes=-5),
			update_modified=False,
		)
		runner.execute_automation(sub.resume_queue)

		run = frappe.get_doc("Automation Run", run_name)
		email_steps = [s for s in run.steps if s.step_key == "send_win_back_email"]
		self.assertEqual(len(email_steps), 1)
		self.assertEqual(email_steps[0].status, "Skipped")

		# Without a repeat order, marketing audience checks consent and unsubscribe state.
		unsub_email = f"kit-winback-unsub-{frappe.generate_hash(length=6)}@example.com"
		_, solo_order = self.make_order(unsub_email, rate=250, submit=True)
		action = SendStoreEmail()
		skipped = action.execute(solo_order, {"subject": "Come back", "audience": "Email Subscribers"}, {})
		self.assertEqual(skipped["status"], "Skipped")

		subscribe_to_newsletter(unsub_email)
		sent = action.execute(solo_order, {"subject": "Come back", "audience": "Email Subscribers"}, {})
		self.assertEqual(sent["status"], "Sent")

		unsubscribe_recovery_email(unsub_email)
		suppressed = action.execute(solo_order, {"subject": "Come back", "audience": "Email Subscribers"}, {})
		self.assertEqual(suppressed["status"], "Skipped")

	def test_event_bridge_isolates_failures_and_forwards_refund_payload(self):
		_, order = self.make_order("kit-isolated@example.com", rate=400, submit=True)
		created = automations.create_automation_from_template("high_value_order_alert")
		self.created_flows.append(created["name"])
		flow = frappe.get_doc("Automation Flow", created["name"])
		flow.enabled = 1
		flow.save(ignore_permissions=True)

		prior_msgs = len(frappe.local.message_log or [])

		def fail_emit(*_args, **_kwargs):
			frappe.local.message_log.append('{"message": "stale cache"}')
			raise frappe.ValidationError("stale cache")

		with (
			patch(
				"commera.events.outbox.get_event_handlers", return_value=["commera.events.webhooks.deliver"]
			),
			patch("frappe.automation_engine.emit", side_effect=fail_emit),
			patch("commera.events.outbox.enqueue_app_deliveries") as mock_enqueue,
		):
			fire_event("order_paid", "Sales Order", order.name)
			mock_enqueue.assert_called_once()

		self.assertTrue(frappe.db.exists("Commera Event", f"{order.name}-order_paid"))
		self.assertEqual(len(frappe.local.message_log or []), prior_msgs)

		# Bridge init failures (such as is_enabled raising) also leave existing plugin deliveries intact.
		_, order_init_fail = self.make_order("kit-init-fail@example.com", rate=300, submit=True)
		with (
			patch(
				"commera.events.outbox.get_event_handlers", return_value=["commera.events.webhooks.deliver"]
			),
			patch("frappe.automation_engine.is_enabled", side_effect=RuntimeError("settings unavailable")),
			patch("commera.events.outbox.enqueue_app_deliveries") as mock_enqueue_init,
		):
			fire_event("order_paid", "Sales Order", order_init_fail.name)
			mock_enqueue_init.assert_called_once()
		self.assertTrue(frappe.db.exists("Commera Event", f"{order_init_fail.name}-order_paid"))

		# When no flow or subscription watches an event, the bridge exits without calling emit.
		with patch("frappe.automation_engine.emit") as mock_emit:
			fire_event("order_cancelled", "Sales Order", order.name)
			mock_emit.assert_not_called()

		# Refund bridge forwards event_key, payment_entry, and amount to automation_engine.emit.
		refund_flow = frappe.get_doc(
			{
				"doctype": "Automation Flow",
				"title": f"Refund Spy {frappe.generate_hash(length=6)}",
				"document_type": "Sales Order",
				"trigger_type": "Custom Event",
				"custom_event": "commera.order_refunded",
				"enabled": 1,
				"run_as": "Automation User",
				"automation_user": "Administrator",
				"actions": [
					{
						"idx": 1,
						"step_key": "notify_refund",
						"step_type": "Action",
						"action_type": "SendNotification",
						"target": "trigger",
						"params": frappe.as_json(
							{
								"channel": "Email",
								"recipients": ["Administrator"],
								"subject": "Refunded {{ doc.name }}",
								"message": "Refund processed",
							}
						),
					}
				],
			}
		).insert(ignore_permissions=True)
		self.created_flows.append(refund_flow.name)
		with patch("frappe.automation_engine.emit") as mock_emit:
			fire_event(
				"order_refunded",
				"Sales Order",
				order.name,
				data={"payment_entry": "ACC-PAY-0001", "amount": 75.5},
				key="ACC-PAY-0001",
			)
			mock_emit.assert_called_once()
			emitted_payload = mock_emit.call_args.kwargs["payload"]
			self.assertEqual(emitted_payload["event_key"], f"{order.name}-order_refunded-ACC-PAY-0001")
			self.assertEqual(emitted_payload["payment_entry"], "ACC-PAY-0001")
			self.assertEqual(emitted_payload["amount"], 75.5)

	def test_send_store_email_resolves_oos_subscription_user(self):
		shopper_email = self.make_user(f"kit-oos-{frappe.generate_hash(length=6)}@example.com", ["Customer"])
		oos = frappe.get_doc(
			{"doctype": "OOS Notify Subscription", "user": shopper_email, "item": self.item_code}
		).insert(ignore_permissions=True)
		self.created_oos.append(oos.name)

		result = SendStoreEmail().execute(
			oos, {"subject": "Back in stock!", "message": "Your item is available again."}, {}
		)
		self.assertEqual(result["status"], "Sent")
		self.assertEqual(result["recipient"], shopper_email)

	def test_row_level_permissions_on_discount_and_email_template(self):
		owner_user = self.make_user(
			f"kit-owner-{frappe.generate_hash(length=6)}@example.com", [COMMERA_ADMIN]
		)
		other_user = self.make_user(
			f"kit-other-{frappe.generate_hash(length=6)}@example.com", [COMMERA_ADMIN]
		)
		frappe.set_user(owner_user)
		owned_discount = self.make_discount(f"Owned Discount {frappe.generate_hash(length=4)}", method="Code")
		frappe.db.set_value(
			"Commera Discount", owned_discount.name, "owner", owner_user, update_modified=False
		)
		owned_tmpl = frappe.get_doc(
			{
				"doctype": "Email Template",
				"name": f"Kit Owned Template {frappe.generate_hash(length=6)}",
				"subject": "Private",
				"response": "<p>Secret</p>",
			}
		).insert(ignore_permissions=True)
		frappe.db.set_value("Email Template", owned_tmpl.name, "owner", owner_user, update_modified=False)
		self.created_templates.append(owned_tmpl.name)

		frappe.set_user("Administrator")
		existing = frappe.get_all(
			"Custom DocPerm", filters={"parent": "Commera Discount", "role": COMMERA_ADMIN}, pluck="name"
		)
		for name in existing:
			frappe.delete_doc("Custom DocPerm", name, force=True, ignore_permissions=True)
		perm = frappe.get_doc(
			{
				"doctype": "Custom DocPerm",
				"parent": "Commera Discount",
				"parenttype": "DocType",
				"parentfield": "permissions",
				"role": COMMERA_ADMIN,
				"read": 1,
				"write": 1,
				"if_owner": 1,
			}
		).insert(ignore_permissions=True)
		self.created_perms.append(perm.name)

		# Restrict other_user to a single Email Template via User Permission to test row-level read access.
		allowed_tmpl = frappe.get_doc(
			{
				"doctype": "Email Template",
				"name": f"Kit Allowed Template {frappe.generate_hash(length=6)}",
				"subject": "Public",
				"response": "<p>Allowed</p>",
			}
		).insert(ignore_permissions=True)
		self.created_templates.append(allowed_tmpl.name)
		user_perm = frappe.get_doc(
			{
				"doctype": "User Permission",
				"user": other_user,
				"allow": "Email Template",
				"for_value": allowed_tmpl.name,
			}
		).insert(ignore_permissions=True)
		self.addCleanup(
			lambda name=user_perm.name: (
				frappe.db.exists("User Permission", name)
				and frappe.delete_doc("User Permission", name, force=True, ignore_permissions=True)
			)
		)
		frappe.clear_cache()

		_, order = self.make_order("kit-perm-target@example.com", rate=200)
		frappe.set_user(other_user)
		if FRAPPE_CHECKS_FLOW_AUTHORS:
			with self.assertRaises(AutomationParamError):
				GenerateDiscountCode().check_permission(
					{"discount": owned_discount.name}, "Sales Order", other_user
				)
			with self.assertRaises(AutomationParamError):
				SendStoreEmailTemplate().check_permission(
					{"email_template": owned_tmpl.name}, "Sales Order", other_user
				)
		frappe.flags.in_automation_trial = True
		try:
			with self.assertRaises(frappe.PermissionError):
				GenerateDiscountCode().execute(order, {"discount": owned_discount.name}, {})
		finally:
			frappe.flags.in_automation_trial = False
		with self.assertRaises(frappe.PermissionError):
			GenerateDiscountCode().execute(order, {"discount": owned_discount.name}, {})
		with self.assertRaises(frappe.PermissionError):
			SendStoreEmailTemplate().execute(order, {"email_template": owned_tmpl.name}, {})

	def test_high_value_alert_runs_cleanly_as_commera_admin(self):
		admin_email = self.make_user(
			f"kit-hv-admin-{frappe.generate_hash(length=6)}@example.com", [COMMERA_ADMIN]
		)
		frappe.set_user(admin_email)
		created = automations.create_automation_from_template("high_value_order_alert")
		self.created_flows.append(created["name"])
		automations.set_automation_enabled(created["name"], 1)
		flow = frappe.get_doc("Automation Flow", created["name"])

		frappe.set_user("Administrator")
		_, order = self.make_order("kit-hv-shopper@example.com", rate=750, submit=True)
		fire_event("order_paid", "Sales Order", order.name)
		queue_name = frappe.db.get_value(
			"Automation Trigger Queue", {"automation": flow.name, "ref_name": order.name}, "name"
		)
		self.assertTrue(queue_name)
		runner.execute_automation(queue_name)
		run_status = frappe.db.get_value(
			"Automation Run", {"automation": flow.name, "reference_name": order.name}, "status"
		)
		self.assertEqual(run_status, "Success")

	def test_auto_publish_review_revalidates_before_publishing_and_quote_follow_up_ignores_erp_quotations(
		self,
	):
		created_review_flow = automations.create_automation_from_template("auto_publish_five_star")
		self.created_flows.append(created_review_flow["name"])
		review_flow = frappe.get_doc("Automation Flow", created_review_flow["name"])
		self.assertEqual(review_flow.revalidate_on_run, 1)
		review_flow.enabled = 1
		review_flow.save(ignore_permissions=True)

		# Create a 5-star verified review, then lower rating to 1 before the worker executes.
		suffix = frappe.generate_hash(length=6).lower()
		variant = frappe.new_doc("Style Attribute Variant")
		variant.configurator = get_test_configurator()
		variant.item_style = self.item_code
		variant.item_group = frappe.db.get_value("Item", self.item_code, "item_group")
		variant.attribute_value = f"Kit {suffix}"
		variant.display_name = f"Kit Display {suffix}"
		variant.route = f"kit-review-{suffix}"
		variant.append("images", {"image": "/assets/kit-review.jpg"})
		variant.append("sizes", {"size": "M", "item_code": self.item_code})
		variant.is_published = 1
		variant.insert(ignore_permissions=True)
		self.created_variants.append(variant.name)

		review = frappe.get_doc(
			{
				"doctype": "Product Review",
				"variant": variant.name,
				"item_style": self.item_code,
				"rating": 5,
				"verified_purchase": 1,
				"is_published": 0,
				"review_title": "Great",
			}
		).insert(ignore_permissions=True)
		self.created_reviews.append(review.name)
		queue_name = frappe.db.get_value(
			"Automation Trigger Queue",
			{"automation": review_flow.name, "ref_name": review.name},
			"name",
		)
		self.assertTrue(queue_name)
		frappe.db.set_value("Product Review", review.name, "rating", 1, update_modified=False)
		runner.execute_automation(queue_name)
		self.assertEqual(frappe.db.get_value("Product Review", review.name, "is_published"), 0)

		created_quote_flow = automations.create_automation_from_template("b2b_quote_followup")
		self.created_flows.append(created_quote_flow["name"])
		quote_flow = frappe.get_doc("Automation Flow", created_quote_flow["name"])
		quote_flow.enabled = 1
		quote_flow.save(ignore_permissions=True)

		customer_name = make_customer(name=f"Kit Quote {suffix}")
		company = frappe.defaults.get_global_default("company")
		for order_type in ("Shopping Cart", "Sales"):
			quote = frappe.get_doc(
				{
					"doctype": "Quotation",
					"quotation_to": "Customer",
					"party_name": customer_name,
					"company": company,
					"order_type": order_type,
					"items": [{"item_code": self.item_code, "qty": 1, "rate": 100}],
				}
			)
			quote.insert(ignore_permissions=True)
			quote.submit()
			self.created_quotations.append(quote.name)
			queued = frappe.db.exists(
				"Automation Trigger Queue", {"automation": quote_flow.name, "ref_name": quote.name}
			)
			self.assertFalse(queued, f"order_type={order_type}")
