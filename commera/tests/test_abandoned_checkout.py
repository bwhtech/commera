# Copyright (c) 2026, company@bwhstudios.com and Contributors

import quopri
import re
from urllib.parse import parse_qs, urlsplit

import frappe
from frappe.auth import CookieManager
from frappe.automation_engine import runner
from frappe.translate import print_language
from frappe.utils import add_to_date, now_datetime
from frappe.website.page_renderers.template_page import TemplatePage
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request

from commera.abandoned_checkout.recovery import (
	ABANDONED_RECOVERY_EMAIL_GROUP,
	AUDIENCE_ANYONE,
	AUDIENCE_SUBSCRIBERS,
	NEWSLETTER_EMAIL_GROUP,
	get_live_recovery_items,
	get_suppression_reason,
	restore_checkout_cart,
	sign_unsubscribe_token,
	unsubscribe_recovery_email,
	verify_unsubscribe_token,
)
from commera.abandoned_checkout.tracker import (
	ABANDONED_CHECKOUT_DOCTYPE,
	build_checkout_snapshot,
	mark_checkout_recovered,
	record_checkout_activity,
	sweep_abandoned_checkouts,
)
from commera.api.admin import abandoned_checkouts, customer_emails
from commera.automation.reference_flows import (
	ensure_abandoned_checkout_flow,
	get_abandoned_checkout_flow_config,
	update_abandoned_checkout_flow_config,
)
from commera.checkout.guest import GUEST_CART_COOKIE
from commera.commera.doctype.commera_cart.commera_cart import get_session_cart
from commera.emails.notifications import (
	get_abandoned_checkout_context,
	render_customer_email,
	seed_customer_emails,
	send_abandoned_checkout_email,
)
from commera.platform.roles import COMMERA_ADMIN, add_commera_roles
from commera.shop_themes.doctype.shop_theme_settings.shop_theme_settings import DEFAULT_ROUTES
from commera.tests.test_admin_customers import make_customer, make_webshop_order
from commera.tests.test_product_details import ProductDetailPriceTestCase


class TestAbandonedCheckout(ProductDetailPriceTestCase):
	def setUp(self):
		super().setUp()
		self.addCleanup(self.reset_seeded_flow)
		self.addCleanup(frappe.clear_document_cache, "Commera Settings", "Commera Settings")
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(setattr, frappe.flags, "mute_emails", frappe.flags.mute_emails)
		frappe.flags.mute_emails = True
		frappe.set_user("Administrator")
		add_commera_roles()
		seed_customer_emails()
		self.medium = self.make_stocked_item("M", stock_qty=5, default_rate=100, sale_rate=80)
		self.large = self.make_stocked_item("L", stock_qty=0, default_rate=100)
		self.small = self.make_stocked_item("S", stock_qty=2, default_rate=100)
		self.variant = self.make_sized_variant({"M": self.medium, "L": self.large, "S": self.small})
		self.reset_seeded_flow()
		self.flow_name = get_abandoned_checkout_flow_config()["flow_name"]

	def reset_seeded_flow(self):
		frappe.set_user("Administrator")
		existing = frappe.get_all(
			"Automation Flow",
			filters={"document_type": ABANDONED_CHECKOUT_DOCTYPE},
			pluck="name",
		)
		for name in existing:
			frappe.delete_doc("Automation Flow", name, force=True, ignore_permissions=True)
		ensure_abandoned_checkout_flow()

	def make_stocked_item(
		self, label: str, stock_qty: int, default_rate: float, sale_rate: float | None = None
	):
		item_code = self.make_item(label)
		self.make_item_price(item_code, self.default_price_list, default_rate)
		if sale_rate is not None:
			self.make_item_price(item_code, self.sale_price_list, sale_rate)
		if stock_qty:
			frappe.get_doc(
				{
					"doctype": "Bin",
					"item_code": item_code,
					"warehouse": self.warehouse,
					"actual_qty": stock_qty,
				}
			).insert(ignore_permissions=True)
		return item_code

	def make_sized_variant(self, item_code_by_size: dict[str, str]):
		variant = frappe.new_doc("Style Attribute Variant")
		variant.configurator = self.configurator
		variant.item_style = self.medium
		variant.item_group = self.item_group
		variant.attribute_value = f"Val {frappe.generate_hash(length=6)}"
		variant.display_name = f"Recovery {self.suffix}"
		variant.route = f"recovery-test-{self.suffix.lower()}"
		variant.append("images", {"image": "/assets/recovery-front.jpg"})
		for size, item_code in item_code_by_size.items():
			variant.append("sizes", {"size": size, "item_code": item_code})
		variant.is_published = 1
		variant.insert(ignore_permissions=True)
		return variant

	def make_cart_with_item(self, item_code: str, qty: int = 1, cart_key: str | None = None):
		cart = frappe.new_doc("Commera Cart")
		cart.cart_key = cart_key or frappe.generate_hash(length=24)
		cart.append("lines", {"item_code": item_code, "qty": qty, "selected": 1})
		cart.insert(ignore_permissions=True)
		return cart

	def make_abandoned_checkout(self, email: str, item_code: str | None = None, qty: int = 1):
		cart = self.make_cart_with_item(item_code or self.medium, qty=qty)
		name = record_checkout_activity(
			email=email,
			cart=cart,
			cart_key=cart.cart_key,
			customer_name="Amina Hassan",
		)
		checkout = frappe.get_doc(ABANDONED_CHECKOUT_DOCTYPE, name)
		checkout.db_set("last_activity_at", add_to_date(now_datetime(), minutes=-20), update_modified=False)
		sweep_abandoned_checkouts()
		checkout.reload()
		return checkout

	def subscribe_to_newsletter(self, email: str):
		if not frappe.db.exists("Email Group", NEWSLETTER_EMAIL_GROUP):
			frappe.get_doc({"doctype": "Email Group", "title": NEWSLETTER_EMAIL_GROUP}).insert(
				ignore_permissions=True
			)
		if not frappe.db.exists(
			"Email Group Member", {"email_group": NEWSLETTER_EMAIL_GROUP, "email": email}
		):
			frappe.get_doc(
				{
					"doctype": "Email Group Member",
					"email_group": NEWSLETTER_EMAIL_GROUP,
					"email": email,
					"unsubscribed": 0,
				}
			).insert(ignore_permissions=True)

	def make_user_with_roles(self, *roles: str) -> str:
		email = f"merchant-{frappe.generate_hash(length=6)}@example.com"
		user = frappe.get_doc(
			{
				"doctype": "User",
				"email": email,
				"first_name": "Merchant",
				"enabled": 1,
				"user_type": "System User",
				"send_welcome_email": 0,
			}
		).insert(ignore_permissions=True)
		user.add_roles(*roles)
		return user.name

	def setup_guest_request(self, cookie_token: str | None = None):
		if hasattr(frappe.local, "request"):
			self.addCleanup(setattr, frappe.local, "request", frappe.local.request)
		else:
			self.addCleanup(delattr, frappe.local, "request")
		if hasattr(frappe.local, "cookie_manager"):
			self.addCleanup(setattr, frappe.local, "cookie_manager", frappe.local.cookie_manager)
		else:
			self.addCleanup(delattr, frappe.local, "cookie_manager")
		headers = {"Cookie": f"{GUEST_CART_COOKIE}={cookie_token}"} if cookie_token else {}
		frappe.local.request = Request(EnvironBuilder(path="/cart/recover", headers=headers).get_environ())
		frappe.local.request_ip = "127.0.0.1"
		frappe.local.cookie_manager = CookieManager()
		frappe.set_user("Guest")

	def test_seeded_flow_starts_disabled_and_syncs_with_settings_and_emails(self):
		initial = abandoned_checkouts.get_recovery_settings()
		self.assertFalse(initial["enabled"])
		self.assertEqual(initial["delay_hours"], 10)
		self.assertEqual(initial["audience"], AUDIENCE_SUBSCRIBERS)
		self.assertFalse(initial["is_customized"])

		updated = abandoned_checkouts.save_recovery_settings(
			enabled=True, delay_hours=6, audience=AUDIENCE_ANYONE
		)
		self.assertTrue(updated["enabled"])
		self.assertEqual(updated["delay_hours"], 6)
		self.assertEqual(updated["audience"], AUDIENCE_ANYONE)

		email_row = next(
			row for row in customer_emails.get_customer_emails() if row["email"] == "abandoned_checkout"
		)
		self.assertTrue(email_row["enabled"])

		customer_emails.set_email_enabled("abandoned_checkout", False)
		self.assertFalse(abandoned_checkouts.get_recovery_settings()["enabled"])

	def test_a_search_counts_only_the_checkouts_it_lists(self):
		marker = frappe.generate_hash(length=8)
		self.make_abandoned_checkout(f"zz-found-{marker}@example.com")
		self.make_abandoned_checkout(f"zz-other-{frappe.generate_hash(length=8)}@example.com")

		page = abandoned_checkouts.get_abandoned_checkouts(status="All", search=f"found-{marker}")

		self.assertEqual(len(page["items"]), 1)
		self.assertEqual(page["total"], 1)

	def test_commera_admin_can_save_the_seeded_automation_flow(self):
		commera_admin = self.make_user_with_roles(COMMERA_ADMIN)
		frappe.set_user(commera_admin)

		# Commera Admin has Automation Flow write permission and Commera Abandoned Checkout write permission.
		updated = update_abandoned_checkout_flow_config(
			enabled=True, delay_hours=24, audience=AUDIENCE_ANYONE
		)
		self.assertTrue(updated["enabled"])
		self.assertEqual(updated["delay_hours"], 24)
		self.assertEqual(updated["audience"], AUDIENCE_ANYONE)

		# Settings write requires System Manager / Website Manager, matching CheckoutSettings.
		with self.assertRaises(frappe.PermissionError):
			abandoned_checkouts.save_recovery_settings(enabled=False)

	def test_customized_flow_is_detected_and_protected(self):
		flow = frappe.get_doc("Automation Flow", self.flow_name)
		flow.append(
			"actions",
			{"step_key": "extra_wait", "step_type": "Wait", "params": '{"value": 1, "unit": "Hours"}'},
		)
		flow.save()

		config = abandoned_checkouts.get_recovery_settings()
		self.assertTrue(config["is_customized"])
		with self.assertRaises(frappe.ValidationError):
			abandoned_checkouts.save_recovery_settings(delay_hours=1)
		toggled = abandoned_checkouts.save_recovery_settings(enabled=True)
		self.assertTrue(toggled["enabled"])

	def test_inactivity_sweep_waits_ten_minutes_and_skips_emptied_cart(self):
		cart = self.make_cart_with_item(self.medium)
		name = record_checkout_activity(email="idle@example.com", cart=cart, cart_key=cart.cart_key)

		sweep_abandoned_checkouts()
		self.assertEqual(frappe.db.get_value(ABANDONED_CHECKOUT_DOCTYPE, name, "status"), "In Progress")

		cart.lines = []
		cart.save(ignore_permissions=True)
		frappe.db.set_value(
			ABANDONED_CHECKOUT_DOCTYPE,
			name,
			"last_activity_at",
			add_to_date(now_datetime(), minutes=-15),
			update_modified=False,
		)
		sweep_abandoned_checkouts()
		self.assertEqual(frappe.db.get_value(ABANDONED_CHECKOUT_DOCTYPE, name, "status"), "Expired")

	def test_automation_flow_waits_for_order_times_out_and_sends_email(self):
		abandoned_checkouts.save_recovery_settings(enabled=True, delay_hours=1, audience=AUDIENCE_ANYONE)
		email = f"timeout-{frappe.generate_hash(length=6)}@example.com"
		checkout = self.make_abandoned_checkout(email)
		self.assertEqual(checkout.status, "Abandoned")

		queue_rows = frappe.get_all(
			"Automation Trigger Queue",
			filters={"automation": self.flow_name, "ref_name": checkout.name},
			pluck="name",
		)
		self.assertEqual(len(queue_rows), 1)
		runner.execute_automation(queue_rows[0])

		subscription = frappe.db.get_value(
			"Automation Event Subscription",
			{"correlation_key": checkout.name, "status": "Waiting"},
			["name", "resume_queue"],
			as_dict=True,
		)
		self.assertIsNotNone(subscription)

		frappe.db.set_value(
			"Automation Trigger Queue",
			subscription.resume_queue,
			"run_after",
			add_to_date(now_datetime(), minutes=-1),
			update_modified=False,
		)
		runner.execute_automation(subscription.resume_queue)

		checkout.reload()
		self.assertEqual(checkout.recovery_email_status, "Sent")
		self.assertIsNotNone(checkout.recovery_email_sent_at)
		self.assertEqual(
			frappe.db.get_value("Automation Event Subscription", subscription.name, "status"),
			"Timed Out",
		)
		sent_queue = frappe.get_all(
			"Email Queue",
			filters={"reference_doctype": ABANDONED_CHECKOUT_DOCTYPE, "reference_name": checkout.name},
			fields=["message"],
			limit=1,
		)
		self.assertEqual(len(sent_queue), 1)
		decoded_message = quopri.decodestring(sent_queue[0].message.encode()).decode("utf-8", errors="ignore")
		self.assertIn("/cart/recover?token=", decoded_message)
		self.assertIn("/abandoned-checkout-unsubscribe?", decoded_message)

	def test_order_placed_claims_wait_subscription_and_suppresses_email(self):
		abandoned_checkouts.save_recovery_settings(enabled=True, delay_hours=1, audience=AUDIENCE_ANYONE)
		email = f"bought-{frappe.generate_hash(length=6)}@example.com"
		checkout = self.make_abandoned_checkout(email)

		queue_row = frappe.db.get_value(
			"Automation Trigger Queue",
			{"automation": self.flow_name, "ref_name": checkout.name},
			"name",
		)
		runner.execute_automation(queue_row)
		subscription = frappe.db.get_value(
			"Automation Event Subscription",
			{"correlation_key": checkout.name, "status": "Waiting"},
			["name", "resume_queue"],
			as_dict=True,
		)
		self.assertIsNotNone(subscription)

		sales_order = make_webshop_order(make_customer(), self.medium)
		sales_order.db_set("contact_email", email, update_modified=False)
		mark_checkout_recovered(sales_order)

		self.assertEqual(
			frappe.db.get_value("Automation Event Subscription", subscription.name, "status"),
			"Matched",
		)
		runner.execute_automation(subscription.resume_queue)

		checkout.reload()
		self.assertEqual(checkout.status, "Recovered")
		self.assertEqual(checkout.recovered_order, sales_order.name)
		self.assertEqual(checkout.recovery_email_status, "Not Sent")

	def test_renewed_checkout_activity_cancels_pending_wait(self):
		abandoned_checkouts.save_recovery_settings(enabled=True, delay_hours=1, audience=AUDIENCE_ANYONE)
		email = f"reedit-{frappe.generate_hash(length=6)}@example.com"
		checkout = self.make_abandoned_checkout(email)
		queue_row = frappe.db.get_value(
			"Automation Trigger Queue",
			{"automation": self.flow_name, "ref_name": checkout.name},
			"name",
		)
		runner.execute_automation(queue_row)
		sub_name = frappe.db.get_value(
			"Automation Event Subscription", {"correlation_key": checkout.name}, "name"
		)

		cart = frappe.get_doc("Commera Cart", checkout.cart)
		record_checkout_activity(email=email, cart=cart, cart_key=cart.cart_key)

		checkout.reload()
		self.assertEqual(checkout.status, "In Progress")
		self.assertEqual(
			frappe.db.get_value("Automation Event Subscription", sub_name, "status"), "Cancelled"
		)

	def test_suppression_rules_cover_subscribers_unsubscribe_duplicate_and_oos(self):
		abandoned_checkouts.save_recovery_settings(enabled=True, audience=AUDIENCE_SUBSCRIBERS)
		email = f"guard-{frappe.generate_hash(length=6)}@example.com"
		checkout = self.make_abandoned_checkout(email)

		# Not a Newsletter subscriber yet.
		self.assertIn("not subscribed", get_suppression_reason(checkout, AUDIENCE_SUBSCRIBERS))

		self.subscribe_to_newsletter(email)
		self.assertIsNone(get_suppression_reason(checkout, AUDIENCE_SUBSCRIBERS))

		# Unsubscribe opt-out via Email Group Member.
		unsubscribe_recovery_email(email)
		self.assertIn("unsubscribed", get_suppression_reason(checkout, AUDIENCE_ANYONE))
		frappe.db.delete(
			"Email Group Member", {"email_group": ABANDONED_RECOVERY_EMAIL_GROUP, "email": email}
		)

		# Send once, then verify duplicate send is suppressed on a second checkout within 24h.
		sent = send_abandoned_checkout_email(checkout, audience=AUDIENCE_SUBSCRIBERS)
		self.assertEqual(sent["status"], "Sent")
		second = self.make_abandoned_checkout(email)
		self.assertNotEqual(second.name, checkout.name)
		self.assertIn("recently", get_suppression_reason(second, AUDIENCE_SUBSCRIBERS))

		# Out-of-stock item checkout is suppressed when stock drops before send.
		oos_checkout = self.make_abandoned_checkout(
			f"oos-{frappe.generate_hash(length=6)}@example.com", item_code=self.small, qty=1
		)
		frappe.db.set_value("Bin", {"item_code": self.small, "warehouse": self.warehouse}, "actual_qty", 0)
		self.assertIn("stock", get_suppression_reason(oos_checkout, AUDIENCE_ANYONE))

	def test_recovery_link_restores_cart_idempotently_and_caps_at_stock(self):
		email = f"restore-{frappe.generate_hash(length=6)}@example.com"
		checkout = self.make_abandoned_checkout(email, item_code=self.small, qty=2)
		checkout.db_set("discount_codes", "EXPIRED-CODE-404", update_modified=False)
		# Lower stock to 1 before shopper clicks the recovery link.
		frappe.db.set_value("Bin", {"item_code": self.small, "warehouse": self.warehouse}, "actual_qty", 1)

		self.setup_guest_request()
		redirect_url = restore_checkout_cart(checkout.recovery_token, {"utm_source": "commera"})
		parsed = urlsplit(redirect_url)
		params = parse_qs(parsed.query)
		self.assertTrue(parsed.path.endswith("/cart/checkout"))
		self.assertEqual(params["checkout[email]"], [email])
		self.assertEqual(params["utm_source"], ["commera"])

		cookie_token = frappe.local.cookie_manager.cookies[GUEST_CART_COOKIE]["value"]
		self.setup_guest_request(cookie_token=cookie_token)
		cart = get_session_cart(for_update=False)
		self.assertEqual(len(cart.lines), 1)
		self.assertEqual(cart.lines[0].item_code, self.small)
		self.assertEqual(cart.lines[0].qty, 1)

		# Clicking the recovery link a second time must not double quantities.
		restore_checkout_cart(checkout.recovery_token)
		cart.reload()
		self.assertEqual(cart.lines[0].qty, 1)
		self.assertEqual(frappe.db.get_value(ABANDONED_CHECKOUT_DOCTYPE, checkout.name, "recovery_clicks"), 2)

	def test_a_promotions_free_item_is_never_snapshot_as_a_paid_line(self):
		quotation = frappe.new_doc("Quotation")
		quotation.currency = "INR"
		quotation.append("items", {"item_code": self.medium, "qty": 2, "rate": 80, "amount": 160})
		quotation.append("items", {"item_code": self.medium, "qty": 1, "rate": 0, "is_free_item": 1})

		snapshot = build_checkout_snapshot(None, quotation)

		self.assertEqual([(line["item_code"], line["qty"]) for line in snapshot["lines"]], [(self.medium, 2)])

	def test_recovery_prices_a_checkout_in_its_own_markets_currency(self):
		from commera.platform.store_config import get_store_currency
		from commera.tests.test_localization import use_storefront_languages
		from commera.tests.test_market_prices import get_other_currency, make_price_list
		from commera.tests.test_markets import UAE, make_market, use_markets

		use_storefront_languages(self, "en", published=("en", "ar"))
		use_markets(self)
		market_currency = get_other_currency()
		market_sale = make_price_list("Recovery Gulf Sale", market_currency)
		make_market("Gulf", [UAE], "ar", ["en"], handle="gulf", sale_price_list=market_sale)
		self.make_item_price(self.medium, market_sale, 300)
		checkout = self.make_abandoned_checkout("gulf.shopper@example.com", qty=2)

		checkout.db_set("market", "gulf")
		_items, total, currency = get_live_recovery_items(checkout)
		self.assertEqual((total, currency), (600, market_currency))

		# A deleted market falls back to the primary market's prices.
		checkout.db_set("market", "gone")
		_items, total, currency = get_live_recovery_items(checkout)
		self.assertEqual((total, currency), (160, get_store_currency()))

	def test_unsubscribe_token_verifies_and_rejects_tampering(self):
		email = "shopper@example.com"
		token = sign_unsubscribe_token(email)
		self.assertTrue(verify_unsubscribe_token(email, token))
		self.assertFalse(verify_unsubscribe_token("other@example.com", token))
		self.assertFalse(verify_unsubscribe_token(email, token + "x"))

	def test_preview_and_rtl_arabic_email_render_without_orders(self):
		preview = customer_emails.get_email_preview("abandoned_checkout")
		self.assertFalse(preview["needs_order"])
		self.assertIn("<html", preview["html"])

		checkout = self.make_abandoned_checkout("rtl@example.com")
		checkout.db_set("language", "ar", update_modified=False)
		with print_language("ar"):
			context = get_abandoned_checkout_context(checkout)
			rendered = render_customer_email("abandoned_checkout", {**context, "language": "ar"})
		self.assertIn('dir="rtl"', rendered["html"])
		self.assertIn("أكمل عملية الشراء", rendered["html"])

	def test_permalink_route_regex_excludes_cart_recover(self):
		permalink_pattern = next(
			row["url_pattern"]
			for row in DEFAULT_ROUTES
			if row["template_path"] == "pages/cart/permalink.html"
		)
		self.assertIsNone(re.match(permalink_pattern, "cart/recover"))
		self.assertIsNotNone(re.match(permalink_pattern, "cart/SKU-1:2"))

	def test_storefront_unsubscribe_and_recover_controllers_resolve(self):
		email = "verify-controller@example.com"
		token = sign_unsubscribe_token(email)
		previous_form_dict = getattr(frappe.local, "form_dict", None)
		self.addCleanup(setattr, frappe.local, "form_dict", previous_form_dict or frappe._dict())

		frappe.local.form_dict = frappe._dict(email=email, token=token)
		unsubscribe_page = TemplatePage("abandoned-checkout-unsubscribe")
		self.assertTrue(unsubscribe_page.can_render())
		unsubscribe_page.init_context()
		unsubscribe_page.set_pymodule()
		unsubscribe_page.update_context()
		self.assertEqual(unsubscribe_page.pymodule_name, "commera.www.abandoned_checkout_unsubscribe")
		self.assertTrue(unsubscribe_page.context.valid)
		self.assertEqual(unsubscribe_page.context.shop_url, "/")

		frappe.local.form_dict = frappe._dict(token="abc123", utm_source="commera")
		recover_page = TemplatePage("cart/recover")
		self.assertTrue(recover_page.can_render())
		recover_page.init_context()
		recover_page.set_pymodule()
		recover_page.update_context()
		self.assertEqual(recover_page.pymodule_name, "commera.www.cart.recover")
		self.assertEqual(recover_page.context.token, "abc123")
		self.assertEqual(recover_page.context.forwarded_params, {"utm_source": "commera"})
		self.assertEqual(recover_page.context.cart_url, "/cart")
