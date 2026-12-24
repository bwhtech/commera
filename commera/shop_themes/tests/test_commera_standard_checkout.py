import frappe
from frappe.tests import IntegrationTestCase

from commera.abandoned_checkout.recovery import sign_unsubscribe_token
from commera.shop_themes.tests import test_commera_standard_catalog
from commera.tests import test_cart_checkout
from commera.tests.test_localization import use_storefront_languages
from commera.tests.test_markets import UAE, make_market, use_markets


class IntegrationTestCommeraStandardCheckout(IntegrationTestCase):
	setUp = test_commera_standard_catalog.IntegrationTestCommeraStandardCatalog.setUp
	restore_locals = test_commera_standard_catalog.IntegrationTestCommeraStandardCatalog.restore_locals
	render = test_commera_standard_catalog.IntegrationTestCommeraStandardCatalog.render
	create_shopper = test_cart_checkout.TestCartCheckout.create_shopper

	def test_the_address_book_keeps_its_market_picker_and_default_checkbox(self):
		use_storefront_languages(self, "en", published=("en", "ar"))
		use_markets(self)
		make_market("Gulf", [UAE], "ar", ["en"], handle="gulf")
		frappe.set_user(self.create_shopper())
		self.addCleanup(frappe.set_user, "Administrator")

		status, html = self.render("pages/account/address.html", "/account/address")
		self.assertEqual(status, 200)
		self.assertIn('x-model="form.address_line1"', html)
		self.assertIn('@change="choose_country($event)"', html)
		self.assertIn('x-model="form.is_primary_address"', html)

	def test_the_checkout_offers_the_address_form_and_the_order_summary(self):
		frappe.set_user("Guest")
		self.addCleanup(frappe.set_user, "Administrator")

		status, html = self.render("pages/cart/checkout.html", "/en/cart/checkout")

		self.assertEqual(status, 200)
		self.assertIn("x-data='checkout(", html)
		self.assertIn('x-model="forms.shipping.address_line1"', html)
		self.assertIn('x-model="forms.billing.address_line1"', html)
		self.assertIn('x-data="order_summary"', html)
		self.assertIn("summary?.tax_summary?.added", html)
		self.assertIn("noindex", html)

	def test_the_checkout_lists_plugin_fees_once_and_the_cart_still_lists_them(self):
		frappe.set_user("Guest")
		self.addCleanup(frappe.set_user, "Administrator")

		_status, checkout_html = self.render("pages/cart/checkout.html", "/en/cart/checkout")
		_status, cart_html = self.render("pages/cart/cart.html", "/en/cart")

		self.assertEqual(checkout_html.count("plugin_fees"), 1)
		self.assertIn("summary?.plugin_fees", checkout_html)
		self.assertIn("cart?.plugin_fees", cart_html)

	def test_a_guest_signs_in_back_to_the_confirmation_in_their_language(self):
		from urllib.parse import parse_qs, urlsplit

		from werkzeug.test import EnvironBuilder
		from werkzeug.wrappers import Request

		from commera.localization.routing import localize_request
		from commera.themes.commera_standard.pages.account.orders import confirmation

		use_storefront_languages(self, "en", published=("en", "ar"))
		frappe.set_user("Guest")
		self.addCleanup(frappe.set_user, "Administrator")
		query = "reference_id=cs_test_0001&payment_mode=COD"
		frappe.local.request = Request(
			EnvironBuilder(path="/ar/account/orders/confirmation", query_string=query).get_environ()
		)
		localize_request()

		context = confirmation.get_context(frappe._dict())

		return_to = parse_qs(urlsplit(context.login_url).query)["redirect-to"][0]
		self.assertEqual(return_to, f"/ar/account/orders/confirmation?{query}")

	def test_a_signed_in_shopper_back_from_the_checkout_handoff_goes_on_to_checkout(self):
		use_storefront_languages(self, "en", published=("en", "ar"))
		frappe.set_user(self.create_shopper())
		self.addCleanup(frappe.set_user, "Administrator")

		with self.assertRaises(frappe.Redirect):
			self.render("pages/cart/cart.html", "/ar/cart", checkout="1", discount="ZZSAVE")

		self.assertEqual(frappe.flags.redirect_location, "/ar/cart/checkout?discount=ZZSAVE")

	def test_a_guest_on_the_cart_page_stays_on_it(self):
		frappe.set_user("Guest")
		self.addCleanup(frappe.set_user, "Administrator")

		status, _html = self.render("pages/cart/cart.html", "/en/cart", checkout="1")

		self.assertEqual(status, 200)

	def test_the_confirmation_page_completes_the_payment_in_the_browser(self):
		status, html = self.render(
			"pages/account/orders/confirmation.html", "/en/account/orders/confirmation"
		)

		self.assertEqual(status, 200)
		self.assertIn("x-data='order_confirmation(", html)
		self.assertIn("noindex", html)

	def test_an_unavailable_line_names_the_country_and_blocks_checkout(self):
		use_storefront_languages(self, "en", published=("en", "ar"))
		use_markets(self)
		make_market("Gulf", [UAE], "ar", ["en"], handle="gulf")
		frappe.set_user("Guest")
		self.addCleanup(frappe.set_user, "Administrator")

		for template, path in (
			("pages/cart/cart.html", "/en-ae/cart"),
			("pages/cart/checkout.html", "/en-ae/cart/checkout"),
		):
			with self.subTest(path):
				status, html = self.render(template, path)

				self.assertEqual(status, 200)
				self.assertIn('x-show="line.available === false"', html)
				self.assertIn("Not available in United Arab Emirates", html)
				self.assertIn("Remove the items not available in United Arab Emirates to check out.", html)
				self.assertIn(':disabled="$store.cart.busy || $store.cart.has_unavailable"', html)
				self.assertIn("removed_codes", html)

		self.assertIn('@click="$store.cart.remove(line)"', html)
		self.assertIn("delivery_unavailable || needs_payment_method || $store.cart.has_unavailable", html)
		self.assertIn("No payment required.", html)

	def test_the_checkout_asks_for_the_mpesa_phone_when_the_method_collects_one(self):
		frappe.set_user("Guest")
		self.addCleanup(frappe.set_user, "Administrator")

		_status, html = self.render("pages/cart/checkout.html", "/en/cart/checkout")

		self.assertIn('x-show="!needs_shipping_option && collects_phone"', html)
		self.assertIn("M-Pesa phone number", html)
		self.assertIn(
			'type="tel" inputmode="numeric" autocomplete="tel-national" dir="ltr" x-model="payment_phone"',
			html,
		)
		self.assertIn(
			"We send a payment prompt to this phone. Enter your M-Pesa PIN on that phone to pay.", html
		)
		self.assertIn('aria-describedby="payment-phone-hint payment-error"', html)
		self.assertIn("|| is_payment_phone_missing", html)

	def test_the_confirmation_names_the_phone_and_offers_a_new_prompt(self):
		_status, html = self.render(
			"pages/account/orders/confirmation.html", "/en/account/orders/confirmation"
		)

		self.assertIn("Check your phone", html)
		self.assertIn(
			'<bdi dir="ltr" class="tabular whitespace-nowrap text-ink-gray-9" x-text="payment.phone">', html
		)
		self.assertIn('x-html="money(payment.amount)"', html)
		self.assertIn("Wrong number? Wait for this prompt to end, then change the number.", html)
		self.assertIn("This page updates by itself.", html)
		self.assertIn('x-text="payment.message"', html)
		self.assertIn('x-text="payment.detail"', html)
		self.assertIn('@click="send_new_prompt()"', html)
		self.assertIn('@submit.prevent="send_new_prompt(new_phone)"', html)
		self.assertIn("Change number", html)
		self.assertRegex(html, r'href="[^"]*/cart/checkout"[^>]*>Choose another payment method</a>')
		self.assertIn('id="resend-error" x-show="resend.error" x-text="resend.error" role="alert"', html)
		self.assertIn('x-text="payment?.receipt"', html)
		self.assertIn("M-Pesa sends the receipt number to your phone by SMS.", html)
		self.assertNotIn("gateway === 'M-Pesa'", html)

	def test_abandoned_checkout_unsubscribe_and_recover_render_in_standard_theme(self):
		frappe.set_user("Guest")
		self.addCleanup(frappe.set_user, "Administrator")

		email = "standard-theme@example.com"
		token = sign_unsubscribe_token(email)
		status, unsub_html = self.render(
			"pages/abandoned_checkout_unsubscribe.html",
			"/en/abandoned-checkout-unsubscribe",
			email=email,
			token=token,
		)
		self.assertEqual(status, 200)
		self.assertIn("Unsubscribe from checkout reminders", unsub_html)
		self.assertIn(email, unsub_html)
		self.assertIn("confirm_abandoned_checkout_unsubscribe", unsub_html)
		self.assertIn("button-primary", unsub_html)
		self.assertIn("noindex", unsub_html)

		status, recover_html = self.render(
			"pages/cart/recover.html",
			"/en/cart/recover",
			token="sample-recovery-token",
			utm_source="commera",
		)
		self.assertEqual(status, 200)
		self.assertIn("Restoring your cart", recover_html)
		self.assertIn("restore_abandoned_checkout", recover_html)
		self.assertIn('name="utm_source" value="commera"', recover_html)
		self.assertIn("button-primary", recover_html)
		self.assertIn("noindex", recover_html)
