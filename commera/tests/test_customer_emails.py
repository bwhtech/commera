# Copyright (c) 2026, company@bwhstudios.com and Contributors

from email import message_from_string
from email.header import decode_header, make_header
from unittest.mock import patch

import frappe
from frappe.email.doctype.email_template.email_template import EmailTemplate
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, now_datetime
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request

from commera.customers.one_time_codes import send_otp
from commera.emails.notifications import (
	get_back_in_stock_context,
	get_customer_email_setting,
	get_order_context,
	render_customer_email,
	seed_customer_emails,
	send,
	send_customer_email,
	validate_customer_emails,
)
from commera.orders.access import email_order_link
from commera.patches import delete_default_email_templates
from commera.sdk.events import CommeraEvent
from commera.storefront.access import get_store_name
from commera.tests.test_admin_customers import make_customer, make_item, make_webshop_order

SHOPPER = "emails-shopper@example.com"


class TestCustomerEmails(IntegrationTestCase):
	def setUp(self):
		self.addCleanup(frappe.db.rollback)
		self.addCleanup(self.clear_settings_cache)
		self.addCleanup(setattr, frappe.flags, "mute_emails", frappe.flags.mute_emails)
		frappe.flags.mute_emails = True
		seed_customer_emails()
		self.clear_settings_cache()

	def clear_settings_cache(self):
		frappe.clear_document_cache("Commera Settings", "Commera Settings")

	def make_order(self, contact_email=SHOPPER, language=None):
		sales_order = make_webshop_order(make_customer(), make_item())
		sales_order.db_set({"contact_email": contact_email, "language": language})
		return sales_order

	def get_queued_emails(self, reference_name: str) -> list[dict]:
		queued = []
		for row in frappe.get_all(
			"Email Queue",
			filters={"reference_name": reference_name},
			fields=["name", "message", "show_as_cc"],
			order_by="creation",
		):
			mime = message_from_string(row.message)
			html = next(
				part.get_payload(decode=True).decode()
				for part in mime.walk()
				if part.get_content_type() == "text/html"
			)
			queued.append(
				{
					"recipients": frappe.get_all(
						"Email Queue Recipient", filters={"parent": row.name}, pluck="recipient"
					),
					"subject": str(make_header(decode_header(mime["Subject"]))),
					"cc": row.show_as_cc,
					"html": html,
				}
			)
		return queued

	def send_event(self, event: str, sales_order, data: dict | None = None):
		send(
			CommeraEvent(
				id=f"{sales_order.name}-{event}",
				name=event,
				reference_doctype="Sales Order",
				reference_name=sales_order.name,
				data=data or {},
				created_at=now_datetime(),
			)
		)

	def set_email_row(self, email: str, **values):
		row = get_customer_email_setting(email)
		frappe.db.set_value("Commera Email", row.name, values)
		self.clear_settings_cache()

	def test_the_confirmation_is_one_email_to_the_shopper_with_no_cc(self):
		sales_order = self.make_order()

		self.send_event("order_placed", sales_order)

		[email] = self.get_queued_emails(sales_order.name)
		self.assertEqual(email["recipients"], [SHOPPER])
		self.assertEqual(email["subject"], f"Order {sales_order.name} confirmed")
		self.assertFalse(email["cc"])
		self.assertIn("<!DOCTYPE html", email["html"])
		self.assertNotIn("email-body", email["html"], "Frappe's standard wrapper must not be applied")

	def test_an_arabic_order_gets_an_arabic_subject(self):
		frappe.get_doc(
			{
				"doctype": "Translation",
				"language": "ar",
				"source_text": "Order {order_number} confirmed",
				"translated_text": "تم تأكيد الطلب {order_number}",
			}
		).insert(ignore_permissions=True)
		sales_order = self.make_order(language="ar")

		self.send_event("order_placed", sales_order)

		[email] = self.get_queued_emails(sales_order.name)
		self.assertEqual(email["subject"], f"تم تأكيد الطلب {sales_order.name}")
		self.assertIn('dir="rtl"', email["html"])
		self.assertIn("margin-left:10px", email["html"])
		self.assertNotIn("margin-right:10px", email["html"])

	def test_a_turned_off_email_sends_nothing(self):
		self.set_email_row("order_confirmation", enabled=0)
		sales_order = self.make_order()

		self.send_event("order_placed", sales_order)

		self.assertEqual(self.get_queued_emails(sales_order.name), [])

	def test_an_email_template_replaces_the_file_until_it_is_cleared(self):
		template = frappe.get_doc(
			{
				"doctype": "Email Template",
				"name": f"ZZ Confirmation {frappe.generate_hash(length=6)}",
				"subject": "Custom {{ order_number }}",
				"use_html": 1,
				"response_html": "<p>Custom for {{ first_name }}</p>",
			}
		).insert(ignore_permissions=True)
		self.set_email_row("order_confirmation", email_template=template.name)
		sales_order = self.make_order()

		self.send_event("order_placed", sales_order)
		self.set_email_row("order_confirmation", email_template=None)
		self.send_event("order_placed", sales_order)

		custom, built_in = self.get_queued_emails(sales_order.name)
		self.assertEqual(custom["subject"], f"Custom {sales_order.name}")
		self.assertIn("Custom for", custom["html"])
		self.assertNotIn("email-body", custom["html"])
		self.assertEqual(built_in["subject"], f"Order {sales_order.name} confirmed")

	def test_a_custom_template_shows_order_values_as_text(self):
		template = frappe.get_doc(
			{
				"doctype": "Email Template",
				"name": f"ZZ Values {frappe.generate_hash(length=6)}",
				"subject": "For {{ first_name }}",
				"use_html": 1,
				"response_html": (
					'<p>Hi {{ first_name }}</p><p>{{ order.shipping_address }}</p><a href="{{ order_url }}">Order</a>'
					"{{ email_signature }}"
				),
			}
		).insert(ignore_permissions=True)
		self.set_email_row("order_confirmation", email_template=template.name)
		args = {
			"first_name": 'Ben & Jerry <a href="https://shopper.example">Claim</a>',
			"order": {"shipping_address": "1 Road<br>Riyadh"},
			"order_url": "https://store.example/?a=1&b=2",
		}
		signature = '<a href="https://store.example">Store</a>'
		with patch.object(
			EmailTemplate,
			"inject_email_account",
			lambda template, values, sender=None: values | {"email_signature": signature},
		):
			email = render_customer_email("order_confirmation", args)

		self.assertIn("Hi Ben &amp; Jerry &lt;a href=", email["html"])
		self.assertNotIn('<a href="https://shopper.example"', email["html"])
		self.assertIn("<p>1 Road<br>Riyadh</p>", email["html"])
		self.assertIn('<a href="https://store.example/?a=1&amp;b=2">Order</a>', email["html"])
		self.assertIn(signature, email["html"])
		self.assertEqual(email["subject"], f"For {args['first_name']}")

	def test_sign_in_code_and_order_link_cannot_be_turned_off(self):
		settings = frappe.get_single("Commera Settings")
		for email in ("sign_in_code", "order_link"):
			with self.subTest(email=email):
				row = next(row for row in settings.customer_emails if row.email == email)
				row.enabled = 0
				with self.assertRaises(frappe.ValidationError):
					validate_customer_emails(settings)
				row.enabled = 1

	def test_cancellation_without_a_portal_user_goes_to_the_contact_email(self):
		sales_order = self.make_order()

		self.send_event("order_cancelled", sales_order)

		[email] = self.get_queued_emails(sales_order.name)
		self.assertEqual(email["recipients"], [SHOPPER])
		self.assertEqual(email["subject"], f"Order {sales_order.name} is cancelled")
		self.assertFalse(email["cc"])

	def test_cancellation_with_no_email_at_all_sends_nothing(self):
		sales_order = self.make_order(contact_email=None)

		self.send_event("order_cancelled", sales_order)

		self.assertEqual(self.get_queued_emails(sales_order.name), [])

	def test_the_order_link_email_carries_the_link(self):
		sales_order = self.make_order()

		email_order_link(sales_order.name, SHOPPER)

		[email] = self.get_queued_emails(sales_order.name)
		self.assertEqual(email["recipients"], [SHOPPER])
		self.assertEqual(email["subject"], f"Your link to order {sales_order.name}")
		key = frappe.db.get_value("Sales Order", sales_order.name, "custom_order_access_key")
		self.assertIn(key, email["html"])

	def test_the_order_link_email_ignores_a_forged_host(self):
		self.assert_order_link_email_origin(
			"https://store.example.evil.example:8443", "https://store.example"
		)

	def test_the_order_link_email_keeps_a_configured_public_domain(self):
		self.assert_order_link_email_origin("https://store.example", "https://store.example")

	def test_the_order_link_email_normalizes_a_configured_authority(self):
		for host in ("OTHER.EXAMPLE", "other.example.", "other.example:443"):
			with self.subTest(host=host):
				self.assert_order_link_email_origin(
					"http://other.example", "https://other.example", host=host
				)

	def test_the_order_link_email_rejects_an_unconfigured_port_on_a_bare_domain(self):
		self.assert_order_link_email_origin("https://store.example:8443", "https://store.example")

	def test_the_order_link_email_keeps_a_configured_bare_domain_port(self):
		self.assert_order_link_email_origin("https://other.example:8443", "https://other.example:8443")

	def test_the_order_link_email_keeps_an_explicit_origin_port(self):
		self.assert_order_link_email_origin("https://second.example:9443", "https://second.example:9443")

	def test_the_order_link_email_rejects_an_unconfigured_port_on_an_explicit_origin(self):
		self.assert_order_link_email_origin("https://second.example:8443", "https://store.example")

	def test_the_order_link_email_prefers_the_request_scheme_over_an_earlier_match(self):
		self.assert_order_link_email_origin(
			"https://shop.example", "https://shop.example:443", host="shop.example:443"
		)

	def test_the_worker_confirmation_uses_the_first_public_domain(self):
		self.assert_order_link_email_origin(None, "https://store.example", confirmation=True)

	def assert_order_link_email_origin(self, request_url, expected_origin, *, confirmation=False, host=None):
		sales_order = self.make_order()
		self.addCleanup(setattr, frappe.local, "request", getattr(frappe.local, "request", None))
		headers = {"X-Forwarded-Proto": "https"}
		if host:
			headers["Host"] = host
		frappe.local.request = (
			Request(EnvironBuilder(base_url=request_url, headers=headers).get_environ())
			if request_url
			else None
		)

		with (
			patch.dict(
				frappe.local.conf,
				{
					"host_name": None,
					"hostname": None,
					"domains": [
						{"domain": "store.example"},
						"https://second.example:9443",
						"other.example",
						"other.example:8443",
						"http://shop.example:80",
						"https://shop.example:443",
					],
				},
			),
			patch(
				"commera.emails.notifications.get_configured_brand_assets",
				return_value={"logo": "/files/logo.png"},
			),
		):
			if confirmation:
				self.send_event("order_placed", sales_order)
			else:
				email_order_link(sales_order.name, SHOPPER)

		[email] = self.get_queued_emails(sales_order.name)
		key = frappe.db.get_value("Sales Order", sales_order.name, "custom_order_access_key")
		self.assertIn(f'href="{expected_origin}/en/account/orders/detail?order_id=', email["html"])
		self.assertIn(f'src="{expected_origin}/files/logo.png"', email["html"])
		self.assertIn(key, email["html"])
		self.assertNotIn("evil.example", email["html"])

	def test_the_totals_in_an_order_email_add_up_after_rounding(self):
		for rate, disabled, expected in ((99.6, 0, [0.4]), (99.4, 0, [-0.4]), (99, 0, []), (99.6, 1, [])):
			with self.subTest(rate=rate, disabled=disabled):
				sales_order = frappe.copy_doc(self.make_order())
				sales_order.update({"disable_rounded_total": disabled, "contact_email": SHOPPER})
				sales_order.items[0].update({"qty": 1, "rate": rate, "price_list_rate": rate})
				sales_order.insert()

				totals = get_order_context(sales_order)["order"]["totals"]
				rounding = [row["amount"] for row in totals["charges"] if row["label"] == "Rounding"]
				lines = totals["subtotal"] + sum(row["amount"] for row in totals["charges"])
				self.assertEqual([round(amount, 2) for amount in rounding], expected)
				self.assertAlmostEqual(lines, totals["total"], places=2)

				self.send_event("order_placed", sales_order)
				[email] = self.get_queued_emails(sales_order.name)
				self.assertEqual("Rounding" in email["html"], bool(expected))

	def test_back_in_stock_names_the_store(self):
		item_code = make_item()
		variant = frappe._dict(display_name="ZZ Restocked Jacket", route="zz-restocked-jacket")
		context = get_back_in_stock_context(item_code, variant)

		send_customer_email(
			"back_in_stock",
			[SHOPPER],
			{**context, "first_name": "Aisha", "product_url": "https://example.com/p"},
			reference=frappe._dict(doctype="Item", name=item_code),
		)

		[email] = self.get_queued_emails(item_code)
		self.assertEqual(email["subject"], "ZZ Restocked Jacket is back in stock")
		self.assertIn(frappe.utils.escape_html(get_store_name()), email["html"])
		# Gift card styles leave the shared button and heading alone.
		self.assertIn("padding:12px 20px", email["html"])
		self.assertNotIn('class="email-', email["html"])

	def test_a_broken_custom_sign_in_code_falls_back_to_the_built_in_email(self):
		template = frappe.get_doc(
			{
				"doctype": "Email Template",
				"name": f"ZZ Broken Code {frappe.generate_hash(length=6)}",
				"subject": "Code",
				"use_html": 1,
				"response_html": "<p>{{ 1 / 0 }}</p>",
			}
		).insert(ignore_permissions=True)
		self.set_email_row("sign_in_code", email_template=template.name)

		with patch.dict(frappe.conf, {"developer_mode": 0}):
			send_otp(SHOPPER)

		parent = frappe.get_all(
			"Email Queue Recipient",
			filters={"recipient": SHOPPER},
			pluck="parent",
			order_by="creation desc",
			limit=1,
		)[0]
		message = frappe.db.get_value("Email Queue", parent, "message")
		self.assertIn(
			f"Your {get_store_name()} sign-in code",
			str(make_header(decode_header(message_from_string(message)["Subject"]))),
		)

	def test_the_sign_in_code_is_emailed(self):
		with patch.dict(frappe.conf, {"developer_mode": 0}):
			send_otp(SHOPPER)

		row = frappe.get_all(
			"Email Queue Recipient",
			filters={"recipient": SHOPPER},
			fields=["parent"],
			order_by="creation desc",
			limit=1,
		)
		message = frappe.db.get_value("Email Queue", row[0].parent, "message")
		self.assertIn(
			f"Your {get_store_name()} sign-in code",
			str(make_header(decode_header(message_from_string(message)["Subject"]))),
		)


class TestDeleteDefaultEmailTemplates(IntegrationTestCase):
	def setUp(self):
		self.addCleanup(frappe.db.rollback)

	def ensure_template(self, name: str, modified):
		if not frappe.db.exists("Email Template", name):
			frappe.get_doc(
				{"doctype": "Email Template", "name": name, "subject": name, "response": name}
			).insert(ignore_permissions=True)
		frappe.db.set_value("Email Template", name, "modified", modified, update_modified=False)

	def test_only_the_untouched_shipped_templates_are_deleted(self):
		self.ensure_template("Order Confirmation", "2026-11-12 12:00:00")
		self.ensure_template("Item In Stock", add_days(now_datetime(), -1))

		delete_default_email_templates.execute()

		self.assertFalse(frappe.db.exists("Email Template", "Order Confirmation"))
		self.assertTrue(frappe.db.exists("Email Template", "Item In Stock"), "an edited template stays")
