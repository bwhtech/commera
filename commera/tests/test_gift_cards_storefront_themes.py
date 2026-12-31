# Copyright (c) 2026, company@bwhstudios.com and Contributors
# Real-DB storefront theme rendering tests for gift card pages, recipient form, and checkout UI (#947).

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils.data import add_days, flt, now_datetime, today
from frappe.website.serve import get_response_content
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request

from commera.discovery.robots import setup_robots_txt
from commera.gift_cards.accounting import ensure_gift_card_accounting
from commera.gift_cards.fulfillment import fulfill_order_gift_cards
from commera.gift_cards.ledger import issue as issue_gift_card
from commera.gift_cards.products import create_gift_card_product
from commera.localization.routing import localize_request
from commera.orders.shopper_view.order_detail import build_order_detail_view
from commera.orders.shopper_view.order_list import build_order_list_view
from commera.platform.store_config import get_store_company, get_store_currency
from commera.shop_themes.doctype.shop_theme.shop_theme import render_theme_context
from commera.shop_themes.doctype.shop_theme_settings.shop_theme_settings import (
	DEFAULT_ROUTES,
	clear_settings_cache,
	seed_default_routes,
)
from commera.shop_themes.theme_resolver import ThemePageRenderer, find_theme_page
from commera.tests import test_cart_checkout, test_plugin_events
from commera.tests.test_admin_orders import ensure_fiscal_year
from commera.tests.test_localization import use_storefront_languages

STARTER = "Commera Standard"
STARTER_DIR = os.path.join(frappe.get_app_path("commera"), "themes", "commera_standard")


class GiftCardThemeRenderBase(IntegrationTestCase):
	create_shopper = test_cart_checkout.TestCartCheckout.create_shopper
	create_item = test_cart_checkout.TestCartCheckout.create_item
	list_item = test_plugin_events.TestPluginEvents.list_item

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		ensure_fiscal_year()
		settings = frappe.get_cached_doc("Commera Settings")
		cls.company = get_store_company()
		cls.currency = get_store_currency(cls.company)
		cls.default_price_list = settings.get_default_price_list()
		cls.sale_price_list = settings.get_sale_price_list()
		cls.warehouse = settings.ecommerce_warehouse

	def setUp(self):
		self.theme_context = {
			"theme_name": STARTER,
			"theme_type": "Sections",
			"names": [STARTER],
			"dirs": [STARTER_DIR],
			"apps": {STARTER: "commera"},
			"settings_doctype": None,
		}
		self.saved_request = getattr(frappe.local, "request", None)
		self.saved_form_dict = frappe.local.form_dict
		self.saved_lang = frappe.local.lang
		self.addCleanup(self.restore_locals)
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(
			frappe.clear_document_cache, "Commera Gift Card Settings", "Commera Gift Card Settings"
		)
		self.addCleanup(frappe.clear_document_cache, "Commera Settings", "Commera Settings")
		frappe.set_user("Administrator")
		frappe.local.lang = "en"
		frappe.db.delete("Theme Layout", {"theme": STARTER})
		seed_default_routes()
		self.enable_gift_cards()

	def restore_locals(self):
		frappe.local.request = self.saved_request
		frappe.local.form_dict = self.saved_form_dict
		frappe.local.lang = self.saved_lang

	def enable_gift_cards(self, **overrides):
		accounts = ensure_gift_card_accounting(self.company)
		settings = frappe.get_doc("Commera Gift Card Settings")
		settings.enabled = 1
		settings.enable_public_balance_checker = 1
		settings.liability_account = accounts["liability_account"]
		settings.promotional_expense_account = accounts["promotional_expense_account"]
		settings.breakage_income_account = accounts["breakage_income_account"]
		settings.tax_exempt_item_tax_template = accounts["tax_exempt_item_tax_template"]
		settings.max_cards_per_order = 5
		settings.allow_gift_card_purchase_with_gift_card = 0
		settings.post_gl_on_manual_issue = 0
		for field, value in overrides.items():
			settings.set(field, value)
		settings.save(ignore_permissions=True)
		frappe.clear_document_cache("Commera Gift Card Settings", "Commera Gift Card Settings")
		return accounts

	def issue_card(self, value: float, **kwargs) -> tuple[str, str, str]:
		previous_user = frappe.session.user
		frappe.set_user("Administrator")
		try:
			result = issue_gift_card(
				initial_value=value,
				currency=self.currency,
				company=self.company,
				**kwargs,
			)
			name = result["gift_card"]["name"]
			token = frappe.db.get_value("Commera Gift Card", name, "public_token")
			return name, result["code"], token
		finally:
			frappe.set_user(previous_user)

	def render_route(self, path: str, *, theme_dirs: list[str] | None = None, **form):
		frappe.local.request = Request(EnvironBuilder(path=path).get_environ())
		frappe.local.form_dict = frappe._dict(form)
		frappe.local.request_cache.clear()
		theme_ctx = {**self.theme_context, "dirs": theme_dirs or [STARTER_DIR]}
		with render_theme_context(theme_ctx):
			localize_request()
			renderer = ThemePageRenderer(frappe.local.request.path.strip("/"))
			self.assertTrue(renderer.can_render(), f"ThemePageRenderer declined route {path!r}")
			response = renderer.render()
		return response


class TestGiftCardViewPageAndRouting(GiftCardThemeRenderBase):
	def test_default_routes_register_balance_before_token_and_account_wallet(self):
		patterns = [route["url_pattern"] for route in DEFAULT_ROUTES]
		self.assertIn(r"^gift-cards/balance$", patterns)
		self.assertIn(r"^gift-cards/(?P<token>[A-Za-z0-9_-]+)$", patterns)
		self.assertIn(r"^account/gift-cards$", patterns)
		self.assertLess(
			patterns.index(r"^gift-cards/balance$"),
			patterns.index(r"^gift-cards/(?P<token>[A-Za-z0-9_-]+)$"),
		)
		wallet_route = next(
			route for route in DEFAULT_ROUTES if route["url_pattern"] == r"^account/gift-cards$"
		)
		self.assertEqual(wallet_route["requires_auth"], 1)
		self.assertEqual(wallet_route["template_path"], "pages/account/gift_cards.html")

		with render_theme_context(self.theme_context):
			token_page = find_theme_page("gift-cards/abc123_XYZ", "en")
			self.assertIsNotNone(token_page)
			self.assertEqual(token_page[1], "pages/gift_card.html")

	def test_robots_txt_disallows_gift_card_paths(self):
		frappe.db.set_single_value("Website Settings", "robots_txt", "")
		setup_robots_txt()
		robots = frappe.db.get_single_value("Website Settings", "robots_txt") or ""
		self.assertIn("Disallow: /gift-cards/", robots)
		self.assertIn("Disallow: /*/gift-cards/", robots)

	def test_compiled_css_has_the_gift_card_font_and_invalid_field_styles(self):
		css_path = (
			Path(frappe.get_app_path("commera"))
			/ "public"
			/ "themes"
			/ "commera_standard"
			/ "tailwind.output.css"
		)
		css = css_path.read_text(encoding="utf-8")
		self.assertIn(".font-mono{", css)
		self.assertIn(".field[aria-invalid=true]", css)

	def test_hosted_gift_card_page_renders_live_card_qr_security_headers_and_print_controls(self):
		from commera.customers.party import get_party

		shopper = self.create_shopper()
		frappe.set_user(shopper)
		customer_doc = get_party(shopper)

		expires_on = add_days(today(), 180)
		card_name, formatted_code, token = self.issue_card(
			250.0,
			customer=customer_doc.name,
			send_to_recipient=1,
			recipient_name="Amina Noor",
			recipient_email="amina@example.com",
			recipient_message="Happy birthday!",
			expires_on=expires_on,
		)
		frappe.db.set_value("Commera Gift Card", card_name, "balance", 175.0)
		frappe.set_user("Guest")

		response = self.render_route(f"/gift-cards/{token}")
		html = response.get_data(as_text=True)

		self.assertEqual(response.status_code, 200)
		self.assertEqual(response.headers.get("Cache-Control"), "no-store")
		self.assertEqual(response.headers.get("X-Robots-Tag"), "noindex, nofollow")
		self.assertEqual(response.headers.get("Referrer-Policy"), "no-referrer")
		self.assertIn("Digital gift card", html)
		self.assertIn("<h1", html)
		self.assertIn(formatted_code, html)
		self.assertIn(f'data-code="{formatted_code}"', html)
		self.assertIn('dir="ltr"', html)
		self.assertIn("whitespace-nowrap", html)
		self.assertIn("sm:text-[1.75rem]", html)
		self.assertIn("tracking-[0.06em]", html)
		self.assertIn("<svg", html)
		self.assertEqual(html.count('aria-label="Gift card QR code"'), 1)
		self.assertIn("Amina Noor", html)
		self.assertIn('<bdi dir="auto">Happy birthday!</bdi>', html)
		self.assertNotIn('<p dir="auto"', html)
		self.assertIn(f"From <bdi>{customer_doc.customer_name}</bdi>", html)
		self.assertIn("175.00", html)
		self.assertIn("250.00", html)
		self.assertIn('role="progressbar"', html)
		self.assertNotIn("border-dashed", html)
		self.assertIn("window.print()", html)
		self.assertIn("Copy code", html)
		self.assertIn("min-h-11", html)
		self.assertIn("copy_error_label", html)
		self.assertIn("Shop now", html)
		self.assertNotIn("Check balance", html)
		self.assertNotIn("Check another balance", html)
		self.assertIn('href="/products" class="button-primary w-full sm:w-auto sm:min-w-48"', html)
		self.assertIn("Enter this code at checkout, or scan to copy it on another device.", html)
		self.assertLess(html.index("Shop now"), html.index('aria-label="Gift card QR code"'))
		self.assertNotIn("Add to Wallet", html)

		# Full-balance card omits redundant "of <initial_value>" and progress bar, and says "Never expires".
		_full_name, _full_code, full_token = self.issue_card(100.0)
		full_html = self.render_route(f"/gift-cards/{full_token}").get_data(as_text=True)
		self.assertNotIn("Initial value", full_html)
		self.assertNotIn('role="progressbar"', full_html)
		self.assertIn("Never expires", full_html)
		self.assertNotIn("No expiration date", full_html)

		# Long custom codes (>20 chars) allow clean hyphen breaks via <wbr> while preserving raw data-code.
		_long_name, long_code, long_token = self.issue_card(
			100.0, code=f"WELCOMESUMMER2026VIP{frappe.generate_hash(length=4).upper()}"
		)
		long_html = self.render_route(f"/gift-cards/{long_token}").get_data(as_text=True)
		self.assertIn(f'data-code="{long_code}"', long_html)
		self.assertIn("-<wbr>", long_html)
		self.assertIn("[overflow-wrap:anywhere]", long_html)
		self.assertIn("tracking-[0.03em]", long_html)

	def test_gift_card_and_pdp_use_configured_logo_or_store_monogram_without_bundled_mark(self):
		from commera.tests.test_branding import set_brand_settings

		self.addCleanup(set_brand_settings)
		set_brand_settings()
		frappe.db.set_single_value("Commera Settings", "store_name", "Velvet Loom")
		frappe.clear_document_cache("Commera Settings", "Commera Settings")

		_name, _code, token = self.issue_card(100.0)
		created = create_gift_card_product(
			title=f"ZZ Monogram Card {frappe.generate_hash(length=6)}",
			denominations=[50.0, 100.0, 250.0, 500.0],
			publish=1,
		)

		frappe.set_user("Guest")
		card_html = self.render_route(f"/gift-cards/{token}").get_data(as_text=True)
		pdp_html = self.render_route(f"/products/{created['handle']}").get_data(as_text=True)
		self.assertNotIn("commera-mark.svg", card_html)
		self.assertNotIn("commera-mark.svg", pdp_html)
		self.assertIn(">V</span>", card_html)
		self.assertIn(">V</span>", pdp_html)

		set_brand_settings(website={"banner_image": "/files/custom-shop-logo.png"})
		branded_card_html = self.render_route(f"/gift-cards/{token}").get_data(as_text=True)
		branded_pdp_html = self.render_route(f"/products/{created['handle']}").get_data(as_text=True)
		self.assertIn("/files/custom-shop-logo.png", branded_card_html)
		self.assertIn("/files/custom-shop-logo.png", branded_pdp_html)

	def test_theme_settings_style_the_gift_card_on_the_product_and_the_hosted_page(self):
		settings_doctype = "Commera Standard Settings"
		self.theme_context["settings_doctype"] = settings_doctype
		self.addCleanup(frappe.clear_document_cache, settings_doctype, settings_doctype)
		_name, _code, token = self.issue_card(100.0)
		created = create_gift_card_product(
			title=f"ZZ Styled Card {frappe.generate_hash(length=6)}", denominations=[50.0], publish=1
		)

		def render_with(**values):
			frappe.set_user("Administrator")
			settings = frappe.get_doc(settings_doctype)
			settings.update({"gift_card_color": None, "gift_card_text_color": None, **values})
			settings.save()
			frappe.set_user("Guest")
			return [
				self.render_route(route).get_data(as_text=True)
				for route in (f"/products/{created['handle']}", f"/gift-cards/{token}")
			]

		for html in render_with():
			self.assertNotIn("--theme-gift-card-color", html)
			self.assertNotIn("gift-card-auto-ink", html)

		for html in render_with(gift_card_color="#f6d9c9", gift_card_logo="/files/card-logo.png"):
			self.assertIn("--theme-gift-card-color: #f6d9c9;", html)
			self.assertIn("gift-card-auto-ink", html)
			self.assertIn("/files/card-logo.png", html)

		product_html, hosted_html = render_with(
			gift_card_color="#f6d9c9", gift_card_text_color="#3b1d12", gift_card_image="/files/card-art.webp"
		)
		for html in (product_html, hosted_html):
			self.assertIn("--theme-gift-card-text-color: #3b1d12;", html)
			self.assertNotIn("gift-card-auto-ink", html)
		self.assertIn('src="/files/card-art.webp"', product_html)

	def test_gift_card_emails_use_the_live_themes_card_colours(self):
		from commera.emails.notifications import render_customer_email
		from commera.gift_cards import emails

		settings_doctype = "Commera Standard Settings"
		self.addCleanup(frappe.clear_document_cache, settings_doctype, settings_doctype)

		def render_with(**values):
			settings = frappe.get_doc(settings_doctype)
			settings.update(
				{"brand_color": None, "gift_card_color": None, "gift_card_text_color": None, **values}
			)
			settings.save()
			args = {**emails.get_sample_gift_card_email_args(emails.EMAIL_RECEIVED), "language": "en"}
			return render_customer_email(emails.EMAIL_RECEIVED, args)["html"]

		with patch.object(emails, "resolve_active_theme", return_value=STARTER):
			self.assertIn("background-color:#171717;border-radius:16px", render_with())
			pale_html = render_with(brand_color="#0f5c3a", gift_card_color="#f6d9c9")
			self.assertIn("background-color:#f6d9c9;border-radius:16px", pale_html)
			self.assertIn("color:#000000", pale_html)
			green_html = render_with(brand_color="#0f5c3a")
			self.assertIn("background-color:#0f5c3a;border-radius:16px", green_html)
			self.assertNotIn("color:#000000", green_html)

	def test_hosted_gift_card_page_returns_404_with_private_headers_for_unknown_token(self):
		frappe.set_user("Guest")
		response = self.render_route("/gift-cards/no-such-token-99999")
		self.assertEqual(response.status_code, 404)
		self.assertEqual(response.headers.get("Cache-Control"), "no-store")
		self.assertEqual(response.headers.get("X-Robots-Tag"), "noindex, nofollow")
		self.assertEqual(response.headers.get("Referrer-Policy"), "no-referrer")

	def test_the_page_address_never_reaches_analytics_or_seo_tags(self):
		analytics = frappe.get_doc("Analytics Settings")
		analytics.update({"enable_first_party": 1, "enable_ga4": 1, "ga4_measurement_id": "G-ZZGIFTCARD"})
		analytics.append(
			"custom_tracking_scripts",
			{"title": "ZZ Tracker", "enabled": 1, "script": "<script>window.zz_tracker = 1</script>"},
		)
		analytics.flags.ignore_mandatory = True
		analytics.save(ignore_permissions=True)
		self.addCleanup(frappe.clear_document_cache, "Analytics Settings", "Analytics Settings")
		use_storefront_languages(self, "en", published=("en", "ar"))
		_name, _code, token = self.issue_card(100.0)
		trackers = ("googletagmanager", "G-ZZGIFTCARD", "zz_tracker", "page_view", "analytics.capture")
		frappe.set_user("Guest")

		# The same trackers do run on an ordinary page.
		balance_html = self.render_route("/gift-cards/balance").get_data(as_text=True)
		for tracker in trackers:
			self.assertIn(tracker, balance_html)

		response = self.render_route(f"/gift-cards/{token}")
		self.assertEqual(response.status_code, 200)
		html = response.get_data(as_text=True)
		for tracker in trackers:
			self.assertNotIn(tracker, html)
		# Holds every canonical, og:url, and alternate-language tag.
		self.assertNotIn(token, html.split("</head>")[0])

		fallback = Path(frappe.get_app_path("commera", "www", "gift_cards", "view.html")).read_text()
		for block in ("analytics_head", "analytics_events"):
			self.assertIn(f"{{% block {block} %}}{{% endblock %}}", fallback)

	def test_template_suffix_resolves_custom_template_and_safely_falls_back(self):
		card_name, formatted_code, token = self.issue_card(100.0)
		temp_theme = tempfile.mkdtemp(prefix="commera_gc_suffix_")
		self.addCleanup(shutil.rmtree, temp_theme)
		os.makedirs(os.path.join(temp_theme, "pages"), exist_ok=True)
		with open(os.path.join(temp_theme, "pages", "gift_card.birthday.html"), "w") as handle:
			handle.write("<div data-custom-suffix='birthday'>{{ gift_card.code }}</div>")

		frappe.db.set_value("Commera Gift Card", card_name, "template_suffix", "birthday")
		frappe.set_user("Guest")
		custom_response = self.render_route(f"/gift-cards/{token}", theme_dirs=[temp_theme, STARTER_DIR])
		self.assertEqual(custom_response.status_code, 200)
		self.assertIn("data-custom-suffix='birthday'", custom_response.get_data(as_text=True))
		self.assertIn(formatted_code, custom_response.get_data(as_text=True))

		for unsafe_or_missing in ("holiday", "../404", "birth/day"):
			frappe.set_user("Administrator")
			frappe.db.set_value("Commera Gift Card", card_name, "template_suffix", unsafe_or_missing)
			frappe.set_user("Guest")
			fallback = self.render_route(f"/gift-cards/{token}", theme_dirs=[temp_theme, STARTER_DIR])
			self.assertEqual(fallback.status_code, 200)
			body = fallback.get_data(as_text=True)
			self.assertNotIn("data-custom-suffix", body)
			self.assertIn(formatted_code, body)

	def test_hosted_gift_card_page_renders_arabic_rtl_with_ltr_code(self):
		use_storefront_languages(self, "en", published=("en", "ar"))
		_card_name, formatted_code, token = self.issue_card(150.0, recipient_name="ليلى")
		frappe.set_user("Guest")
		frappe.local.lang = "ar"

		response = self.render_route(f"/ar/gift-cards/{token}")
		html = response.get_data(as_text=True)

		self.assertEqual(response.status_code, 200)
		self.assertIn('lang="ar"', html)
		self.assertIn('dir="rtl"', html)
		self.assertIn(formatted_code, html)
		self.assertIn('dir="ltr"', html)
		self.assertIn('href="/ar/products"', html)

	def assert_non_redeemable_card_html(
		self, html: str, *, code: str, last_four: str, scheduled: bool = False
	):
		card_start = html.index('<article class="gift-card-print-sheet')
		card_html = html[card_start : html.index("</article>", card_start)]
		self.assertNotIn(code, html)
		self.assertNotIn("Copy code", card_html)
		self.assertNotIn("window.print()", card_html)
		self.assertNotIn('aria-label="Gift card QR code"', card_html)
		self.assertNotIn("Enter this code at checkout, or scan to copy it on another device.", card_html)
		self.assertNotIn("Add to Wallet", card_html)
		self.assertIn(f'•••• <span class="font-mono tabular">{last_four}</span>', card_html)
		self.assertIn("Gift card reference", card_html)
		self.assertIn('href="/products" class="button-secondary w-full sm:w-auto sm:min-w-48"', card_html)
		self.assertNotIn("button-primary", card_html)
		if scheduled:
			self.assertIn("Your code will appear here once activated.", card_html)
		else:
			self.assertNotIn("Your code will appear here", card_html)

	def test_hosted_gift_card_page_renders_status_banners_and_optional_pass_url(self):
		from commera.gift_cards.ledger import disable as disable_gift_card
		from commera.gift_cards.ledger import freeze as freeze_gift_card
		from commera.gift_cards.presentation import get_gift_card_status_presentation
		from commera.sdk import format as format_sdk
		from commera.sdk import gift_cards as gift_cards_sdk

		self.assertTrue(get_gift_card_status_presentation("Active")["redeemable"])
		for status in ("Exhausted", "Expired", "Frozen", "Disabled", "Scheduled", "Unknown"):
			self.assertFalse(get_gift_card_status_presentation(status)["redeemable"])
		self.assertEqual(
			get_gift_card_status_presentation("Scheduled")["banner"],
			"This gift card is scheduled for delivery and will activate once delivered.",
		)

		active_name, active_code, token = self.issue_card(100.0)
		active_last_four = active_code.replace("-", "")[-4:]
		real_view = gift_cards_sdk.get_card_view(token)
		frappe.set_user("Guest")
		with patch(
			"commera.sdk.gift_cards.get_card_view",
			return_value={**real_view, "pass_url": "https://wallet.example.com/gc.pkpass"},
		):
			html = self.render_route(f"/gift-cards/{token}").get_data(as_text=True)
		self.assertIn("Add to Wallet", html)
		self.assertIn("https://wallet.example.com/gc.pkpass", html)

		frappe.set_user("Administrator")
		freeze_gift_card(active_name, reason="Review")
		frozen_view = gift_cards_sdk.get_card_view(token)
		frappe.set_user("Guest")
		with patch(
			"commera.sdk.gift_cards.get_card_view",
			return_value={**frozen_view, "pass_url": "https://wallet.example.com/gc.pkpass"},
		):
			frozen_html = self.render_route(f"/gift-cards/{token}").get_data(as_text=True)
		self.assertIn("Frozen", frozen_html)
		self.assertIn("temporarily frozen", frozen_html)
		self.assert_non_redeemable_card_html(frozen_html, code=active_code, last_four=active_last_four)

		frappe.set_user("Administrator")
		disable_gift_card(active_name, reason="Closed")
		frappe.set_user("Guest")
		disabled_html = self.render_route(f"/gift-cards/{token}").get_data(as_text=True)
		self.assertIn("Disabled", disabled_html)
		self.assertIn("has been disabled", disabled_html)
		self.assertIn("bg-surface-gray-3 text-ink-gray-7", disabled_html)
		self.assertEqual(
			get_gift_card_status_presentation("Disabled")["tone"],
			"neutral",
		)
		self.assertNotIn("bg-surface-red-2 text-ink-red-8", disabled_html)
		self.assert_non_redeemable_card_html(disabled_html, code=active_code, last_four=active_last_four)

		frappe.set_user("Administrator")
		expired_name, expired_code, expired_token = self.issue_card(80.0)
		frappe.db.set_value("Commera Gift Card", expired_name, "expires_on", add_days(today(), -2))
		frappe.set_user("Guest")
		expired_html = self.render_route(f"/gift-cards/{expired_token}").get_data(as_text=True)
		self.assertIn("Expired", expired_html)
		self.assertIn("has expired", expired_html)
		self.assert_non_redeemable_card_html(
			expired_html, code=expired_code, last_four=expired_code.replace("-", "")[-4:]
		)

		frappe.set_user("Administrator")
		used_name, used_code, used_token = self.issue_card(60.0)
		frappe.db.set_value("Commera Gift Card", used_name, {"balance": 0.0, "status": "Exhausted"})
		frappe.set_user("Guest")
		used_html = self.render_route(f"/gift-cards/{used_token}").get_data(as_text=True)
		self.assertIn("Used", used_html)
		self.assertIn("fully used", used_html)
		self.assert_non_redeemable_card_html(
			used_html, code=used_code, last_four=used_code.replace("-", "")[-4:]
		)

		frappe.set_user("Administrator")
		sched_send_on = add_days(today(), 5)
		_sched_name, sched_code, sched_token = self.issue_card(
			50.0,
			send_to_recipient=1,
			recipient_email="later@example.com",
			send_on=sched_send_on,
		)
		expected_send_on = format_sdk.date(sched_send_on, "long")
		frappe.set_user("Guest")
		sched_html = self.render_route(f"/gift-cards/{sched_token}").get_data(as_text=True)
		self.assertIn("Scheduled", sched_html)
		self.assertIn(f"This gift card is scheduled for delivery on {expected_send_on}.", sched_html)
		self.assert_non_redeemable_card_html(
			sched_html,
			code=sched_code,
			last_four=sched_code.replace("-", "")[-4:],
			scheduled=True,
		)


class TestGiftCardBalanceCheckerAndAccountWallet(GiftCardThemeRenderBase):
	def test_balance_checker_page_renders_when_enabled_and_hides_form_when_disabled(self):
		use_storefront_languages(self, "en", published=("en", "ar"))
		frappe.set_user("Guest")

		with render_theme_context(self.theme_context):
			page = find_theme_page("gift-cards/balance", "en")
			self.assertIsNotNone(page)
			self.assertEqual(page[1], "pages/gift_card_balance.html")

		response = self.render_route("/gift-cards/balance")
		html = response.get_data(as_text=True)
		self.assertEqual(response.status_code, 200)
		self.assertIn('x-data="gift_card_balance_checker"', html)
		self.assertIn("mx-auto flex max-w-xl", html)
		self.assertIn("Enter your code to see its balance and expiration date.", html)
		self.assertIn("Check balance", html)
		self.assertIn("Checking…", html)
		self.assertIn("aria-busy:text-transparent", html)
		self.assertIn('autocapitalize="characters"', html)
		self.assertIn('enterkeyhint="go"', html)
		self.assertIn("formatted_expires_on", html)
		self.assertIn('data-template="Expires {0}"', html)
		self.assertIn('data-expired-template="Expired {0}"', html)
		self.assertIn(
			"format_expiry((result?.expired || result?.status === 'Expired') ? $el.dataset.expiredTemplate : $el.dataset.template)",
			html,
		)
		self.assertIn("Never expires", html)
		self.assertNotIn("No expiration date", html)
		self.assertIn("gc-balance-error", html)
		self.assertIn(":aria-invalid=", html)
		self.assertIn(":aria-describedby=", html)
		self.assertIn("is_stale_result", html)
		self.assertIn('x-show="is_stale_result"', html)
		self.assertNotIn("is_stale_result && !busy", html)
		self.assertNotIn("opacity-60", html)
		self.assertIn("Showing result for previous code", html)
		self.assertIn("min-h-11", html)
		self.assertIn("border-dashed border-outline-gray-3", html)
		self.assertIn("font-mono tabular", html)
		self.assertIn("inline-flex -my-2.5 min-h-11 items-center", html)
		self.assertIn("is_partially_spent", html)
		self.assertIn('dir="ltr"', html)

		arabic = self.render_route("/ar/gift-cards/balance")
		arabic_html = arabic.get_data(as_text=True)
		self.assertEqual(arabic.status_code, 200)
		self.assertIn('lang="ar"', arabic_html)
		self.assertIn('dir="rtl"', arabic_html)

		frappe.set_user("Administrator")
		self.enable_gift_cards(enable_public_balance_checker=0)
		frappe.set_user("Guest")
		disabled_response = self.render_route("/gift-cards/balance")
		disabled_html = disabled_response.get_data(as_text=True)
		self.assertEqual(disabled_response.status_code, 200)
		self.assertNotIn('x-data="gift_card_balance_checker"', disabled_html)
		self.assertIn("Gift card balance lookup is currently unavailable.", disabled_html)

	def test_account_gift_cards_redirects_guest_and_renders_shopper_wallet_and_nav_link(self):
		from commera.customers.party import get_party
		from commera.gift_cards.ledger import debit as debit_gift_card
		from commera.gift_cards.presentation import get_transaction_type_label

		self.assertEqual(get_transaction_type_label("Credit"), "Balance added")
		self.assertEqual(get_transaction_type_label("Debit"), "Balance deducted")
		self.assertEqual(get_transaction_type_label("Unredeemed balance"), "Unredeemed balance")

		frappe.set_user("Guest")
		with self.assertRaises(frappe.Redirect):
			self.render_route("/account/gift-cards")
		self.assertIn("/account/login", frappe.flags.redirect_location)
		self.assertIn("gift-cards", frappe.flags.redirect_location)

		shopper = self.create_shopper()
		frappe.set_user(shopper)
		customer = get_party(shopper).name
		expires_on = add_days(today(), 90)
		card_name, plaintext_code, token = self.issue_card(300.0, customer=customer, expires_on=expires_on)
		frappe.set_user("Administrator")
		debit_gift_card(card_name, 75.0, note="Test spend", post_gl=0)

		# Second card: full balance sent to self must hide redundant "of <initial>" and "For <self>".
		_self_name, self_code, _self_token = self.issue_card(
			150.0,
			customer=customer,
			send_to_recipient=1,
			recipient_name="Self Recipient Name",
			recipient_email=shopper,
		)

		frappe.set_user(shopper)
		response = self.render_route("/account/gift-cards")
		html = response.get_data(as_text=True)

		self.assertEqual(response.status_code, 200)
		self.assertIn("/account/gift-cards", html)
		self.assertIn('aria-current="page"', html)
		self.assertIn(f'•••• <span class="font-mono tabular">{plaintext_code[-4:]}</span>', html)
		self.assertNotIn(f"•••• •••• •••• {plaintext_code[-4:]}", html)
		self.assertNotIn(plaintext_code, html)
		self.assertIn("225.00", html)
		self.assertIn("300.00", html)
		self.assertIn(f'•••• <span class="font-mono tabular">{self_code[-4:]}</span>', html)
		self.assertNotIn("Self Recipient Name", html)
		self.assertEqual(html.count("of <bdi>"), 1)
		self.assertEqual(html.count('role="progressbar"'), 1)
		self.assertIn("Never expires", html)
		self.assertNotIn("No expiration date", html)
		self.assertIn("max-sm:min-h-11", html)
		self.assertIn("font-mono tabular", html)
		self.assertIn("Check balance", html)
		self.assertNotIn("Check another balance", html)
		self.assertIn("motion-reduce:transition-none", html)
		self.assertIn(f"/gift-cards/{token}", html)
		self.assertIn("Recent activity", html)
		self.assertIn("Balance deducted", html)

		# Empty wallet shows only a single Check balance link (no duplicate header button).
		empty_shopper = self.create_shopper()
		frappe.set_user(empty_shopper)
		empty_html = self.render_route("/account/gift-cards").get_data(as_text=True)
		self.assertEqual(empty_html.count("/gift-cards/balance"), 1)

		# Disabling gift cards hides the Gift cards nav link from the account shell.
		frappe.set_user("Administrator")
		self.enable_gift_cards(enabled=0)
		frappe.set_user(shopper)
		profile_html = self.render_route("/account/profile").get_data(as_text=True)
		self.assertNotIn("/account/gift-cards", profile_html)


class TestGiftCardProductAndRecipientSubtitles(GiftCardThemeRenderBase):
	def make_published_regular_product(self) -> str:
		item_code = self.create_item(sale_rate=80.0)
		self.list_item(item_code)
		parent = frappe.db.get_value("Color Size Item", {"item_code": item_code}, "parent")
		route = frappe.db.get_value("Style Attribute Variant", parent, "route")
		if not route:
			route = f"zz-regular-{frappe.generate_hash(length=6)}"
			frappe.db.set_value("Style Attribute Variant", parent, "route", route)
		return route

	def test_gift_card_pdp_renders_denominations_and_recipient_form_only_for_gift_cards(self):
		created = create_gift_card_product(
			title=f"ZZ Theme Gift Card {frappe.generate_hash(length=6)}",
			denominations=[50.0, 100.0, 250.0],
			publish=1,
		)
		gc_handle = created["handle"]
		regular_handle = self.make_published_regular_product()

		frappe.set_user("Guest")
		gc_response = self.render_route(f"/products/{gc_handle}")
		gc_html = gc_response.get_data(as_text=True)
		self.assertEqual(gc_response.status_code, 200)
		self.assertIn("aspect-[1.586/1]", gc_html)
		self.assertIn("lg:sticky lg:top-[calc(var(--header-height)+1.5rem)]", gc_html)
		self.assertIn("Delivered by email", gc_html)
		self.assertIn('x-ref="card_amount"', gc_html)
		self.assertIn("gift_note.message", gc_html)
		self.assertNotIn('x-html="money(price)"', gc_html)
		self.assertIn("<bdi>Amount</bdi></p>", gc_html)
		self.assertNotIn("<bdi>Denomination</bdi>", gc_html)
		self.assertIn("grid gap-2 grid-cols-3", gc_html)
		self.assertIn('x-data="gift_card_recipient_form"', gc_html)
		self.assertIn("Who is it for?", gc_html)
		self.assertIn('data-gift-choice="true"', gc_html)
		self.assertIn('data-gift-timing="true"', gc_html)
		self.assertIn('inputmode="email"', gc_html)
		self.assertIn('autocapitalize="none"', gc_html)
		recipient_form_html = gc_html[
			gc_html.index('id="gc-recipient-name"') : gc_html.index('id="gc-send-on"')
		]
		self.assertIn('autocomplete="off"', recipient_form_html)
		self.assertNotIn('autocomplete="email"', recipient_form_html)
		self.assertNotIn('autocomplete="name"', recipient_form_html)
		self.assertIn("h-auto min-h-24", gc_html)
		self.assertIn('x-show="remaining_chars <= 50"', gc_html)
		self.assertIn("gc-recipient-email-error", gc_html)
		self.assertIn("250", gc_html)
		self.assertIn('id="gc-calendar"', gc_html)
		self.assertIn("50", gc_html)
		self.assertIn("100", gc_html)
		self.assertIn('"is_gift_card": true', gc_html)
		self.assertNotIn("Shipping &amp; returns", gc_html)
		self.assertNotIn("Shipping & returns", gc_html)

		regular_response = self.render_route(f"/products/{regular_handle}")
		regular_html = regular_response.get_data(as_text=True)
		self.assertEqual(regular_response.status_code, 200)
		self.assertNotIn('x-data="gift_card_recipient_form"', regular_html)
		self.assertNotIn("Who is it for?", regular_html)
		self.assertNotIn('x-ref="card_amount"', regular_html)

	def test_recipient_summary_renders_across_cart_checkout_confirmation_and_order_detail(self):
		from commera.customers.party import get_party

		created = create_gift_card_product(
			title=f"ZZ Recipient Gift Card {frappe.generate_hash(length=6)}",
			denominations=[100.0],
			publish=1,
		)
		gc_item_code = created["variants"][0]["item_code"]
		send_on = add_days(today(), 10)
		recipient_attrs = {
			"send_to_recipient": "1",
			"recipient_name": "Maya Ali",
			"recipient_email": "maya@example.com",
			"recipient_message": "Enjoy!",
			"send_on": send_on,
			"timezone_offset": "-180",
		}

		shopper = self.create_shopper()
		frappe.set_user(shopper)
		customer = get_party(shopper).name

		cart_html = self.render_route("/cart").get_data(as_text=True)
		self.assertIn("recipient_summary(line.attributes)", cart_html)

		checkout_html = self.render_route("/cart/checkout").get_data(as_text=True)
		self.assertIn("recipient_summary(line.attributes)", checkout_html)

		frappe.set_user("Administrator")
		sales_order = frappe.get_doc(
			{
				"doctype": "Sales Order",
				"customer": customer,
				"company": self.company,
				"currency": self.currency,
				"order_type": "Shopping Cart",
				"delivery_date": add_days(today(), 3),
				"custom_ecommerce_payment_mode": "Gift Card",
				"items": [
					{
						"item_code": gc_item_code,
						"qty": 1,
						"rate": 100.0,
						"commera_is_gift_card": 1,
						"custom_line_attributes": frappe.as_json(recipient_attrs),
					}
				],
			}
		).insert(ignore_permissions=True)
		sales_order.submit()
		sales_order.db_set("owner", shopper, update_modified=False)

		frappe.set_user(shopper)
		confirmation_html = self.render_route(
			"/account/orders/confirmation", order_id=sales_order.name
		).get_data(as_text=True)
		self.assertIn("maya@example.com", confirmation_html)
		self.assertIn("Maya Ali", confirmation_html)
		self.assertIn("recipient_summary(line.attributes)", confirmation_html)

		detail_html = self.render_route("/account/orders/detail", order_id=sales_order.name).get_data(
			as_text=True
		)
		self.assertIn("For Maya Ali (maya@example.com)", detail_html)
		self.assertIn("Sends on", detail_html)
		self.assertNotIn("Preparing to ship", detail_html)
		self.assertNotIn("Delivery address", detail_html)
		self.assert_order_reads(sales_order.name, "Order placed")

		with self.set_user("Administrator"):
			fulfill_order_gift_cards(sales_order.name, require_paid=False)
		self.assert_order_reads(sales_order.name, "Scheduled")

		card = frappe.get_doc("Commera Gift Card", {"sales_order": sales_order.name})
		card.db_set({"status": "Active", "notification_sent_at": now_datetime()})
		self.assert_order_reads(sales_order.name, "Sent")
		card.db_set("notification_delivery_state", "queued")
		self.assert_order_reads(sales_order.name, "Confirmed")
		card.db_set("notification_delivery_state", "failed")
		self.assert_order_reads(sales_order.name, "Not sent")
		card.db_set("status", "Disabled")
		self.assert_order_reads(sales_order.name, "Disabled")

	def assert_order_reads(self, order_name: str, label: str):
		view = build_order_detail_view(order_name)
		self.assertEqual(view["badge"]["label"], label)
		self.assertEqual(view["stepper"], [])
		listed = next(row for row in build_order_list_view()["orders"] if row["name"] == order_name)
		self.assertEqual(listed["badge"]["label"], label)
		self.assertNotIn("hip", listed["next_step"])


class TestGiftCardUnifiedCheckoutAndOrderBreakdown(GiftCardThemeRenderBase):
	def test_cart_and_checkout_render_unified_code_input_chips_digital_skip_and_zero_due_copy(self):
		frappe.set_user("Guest")

		for path in ("/cart", "/cart/checkout"):
			with self.subTest(path):
				html = self.render_route(path).get_data(as_text=True)
				self.assertIn("Discount code or gift card", html)
				self.assertIn('placeholder="Code or gift card"', html)
				self.assertIn('autocapitalize="characters"', html)
				self.assertIn('enterkeyhint="go"', html)
				self.assertIn("applied_gift_cards", html)
				self.assertIn("py-1.5 sm:py-1", html)
				self.assertIn('•••• <span class="font-mono tabular"', html)
				self.assertIn('x-html="signed_money(-card.amount)"', html)
				self.assertNotIn('x-show="applied_gift_cards.length > 1" dir="ltr"', html)
				self.assertIn("remove_gift_card(card.gift_card)", html)
				self.assertIn("Remove gift card ending in {0}", html)
				self.assertIn("size-11", html)
				self.assertIn("dropped_gift_cards", html)
				self.assertIn("Gift card applied", html)
				self.assertIn("Gift cards applied", html)
				self.assertIn("Amount due", html)

		checkout_html = self.render_route("/cart/checkout").get_data(as_text=True)
		self.assertIn("p-4 sm:p-6", checkout_html)
		self.assertIn(
			'<bdi dir="ltr">•••• <span class="font-mono tabular" x-text="applied_gift_card_last4"></span></bdi>',
			checkout_html,
		)
		self.assertIn("{0} gift cards applied", checkout_html)
		self.assertIn("summary_open = true; $nextTick(() => $refs.summary_toggle?.focus())", checkout_html)
		self.assertIn('x-ref="summary_toggle"', checkout_html)
		self.assertIn("is_digital_only", checkout_html)
		self.assertIn("Billing details", checkout_html)
		self.assertIn("covered_by_gift_card", checkout_html)
		self.assertIn("Covered by gift card.", checkout_html)
		self.assertIn("No payment required.", checkout_html)
		self.assertIn("Add discount or gift card", checkout_html)
		self.assertEqual(checkout_html.count('@click="open_code_input()"'), 1)

	def test_split_tender_order_renders_gift_card_and_gateway_breakdown_on_confirmation_and_detail(self):
		from commera.customers.party import get_party
		from commera.gift_cards.codes import mask_gift_card_code

		shopper = self.create_shopper()
		frappe.set_user(shopper)
		customer = get_party(shopper).name

		card_name, plaintext_code, _token = self.issue_card(100.0)
		last_four = plaintext_code[-4:]
		masked = mask_gift_card_code(last_four)
		item_code = self.create_item(sale_rate=250.0)

		frappe.set_user("Administrator")
		allocation = [
			{
				"gift_card": card_name,
				"masked_code": masked,
				"last_characters": last_four,
				"amount": 100.0,
				"balance": 100.0,
				"remaining_balance": 0.0,
				"currency": self.currency,
			}
		]
		sales_order = frappe.get_doc(
			{
				"doctype": "Sales Order",
				"customer": customer,
				"company": self.company,
				"currency": self.currency,
				"order_type": "Shopping Cart",
				"delivery_date": add_days(today(), 3),
				"custom_ecommerce_payment_mode": "COD",
				"commera_gift_card_amount": 100.0,
				"commera_gift_card_allocations": frappe.as_json(allocation),
				"items": [{"item_code": item_code, "qty": 1, "rate": 250.0}],
			}
		).insert(ignore_permissions=True)
		sales_order.submit()
		sales_order.db_set("owner", shopper, update_modified=False)

		frappe.set_user(shopper)
		confirmation_html = self.render_route(
			"/account/orders/confirmation", order_id=sales_order.name
		).get_data(as_text=True)
		self.assertIn(last_four, confirmation_html)
		self.assertIn("applied_gift_cards", confirmation_html)
		self.assertIn('"gift_card_amount": 100.0', confirmation_html)
		self.assertNotIn(plaintext_code, confirmation_html)
		self.assertIn("Gift card", confirmation_html)

		detail_html = self.render_route("/account/orders/detail", order_id=sales_order.name).get_data(
			as_text=True
		)
		self.assertIn(masked, detail_html)
		self.assertNotIn(plaintext_code, detail_html)
		self.assertIn("Gift card", detail_html)
		self.assertIn("100.00", detail_html)

	def test_older_checkout_charges_the_amount_due_and_can_remove_the_card(self):
		from commera.checkout.quotation import get_cart_quotation
		from commera.sdk import cart as cart_sdk
		from commera.sdk import checkout as checkout_sdk
		from commera.tests.test_sdk_checkout import BILLING_ADDRESS

		frappe.db.set_single_value("Commera Settings", "shipping_rule", None)
		frappe.clear_document_cache("Commera Settings", "Commera Settings")
		item = self.create_item(sale_rate=100.0)
		self.list_item(item)
		card, code, _token = self.issue_card(60.0)
		frappe.set_user(self.create_shopper())
		cart_sdk.add_lines([{"item_code": item, "qty": 1}])
		cart_sdk.apply_code(code, kind="gift_card")
		checkout_sdk.set_addresses(BILLING_ADDRESS)
		quotation = get_cart_quotation()
		amount_due = flt(quotation.grand_total - 60.0, quotation.precision("grand_total"))
		self.assertGreaterEqual(amount_due, 40.0)

		frappe.db.set_single_value("Shop Theme Settings", "active_theme", "Shop Base Theme")
		clear_settings_cache()
		frappe.local.request = Request(EnvironBuilder(path="/cart/checkout").get_environ())
		frappe.local.form_dict = frappe._dict()
		frappe.local.request_cache.clear()
		localize_request()
		html = get_response_content(frappe.local.request.path)

		self.assertIn(f"checkout_total: {amount_due},", html)
		self.assertIn("this.charge_summary.amount_due ?? this.charge_summary.total) === 0", html)
		self.assertIn("this.checkout_total = summary.amount_due ?? summary.total;", html)
		self.assertRegex(html, rf'"gift_card": "{card}"')
		self.assertNotIn(code, html)
		for text in ("Order total", "Gift card applied", "Amount due", "data-gift-card-row"):
			self.assertIn(text, html)
		self.assertIn('@click="remove_gift_card(card.gift_card)"', html)
		self.assertIn("window.commera.cart.remove_gift_card(gift_card_id)", html)
