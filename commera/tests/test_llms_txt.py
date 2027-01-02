from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase, UnitTestCase
from frappe.utils import get_url, md_to_html, set_request
from frappe.website.serve import get_response
from frappe.website.utils import delete_page_cache

from commera.discovery import llms_txt, seo
from commera.discovery.llms_txt import LlmsTxt, link
from commera.discovery.robots import (
	AI_SEARCH_CRAWLERS,
	AI_TRAINING_CRAWLERS,
	get_ai_crawler_rules,
	setup_robots_txt,
)
from commera.patches import clear_seeded_llms_txt
from commera.storefront.cache import bump_epochs, clear_all_storefront_caches
from commera.tests.test_localization import use_storefront_languages
from commera.tests.test_localization_urls import LocaleUrlTestCase
from commera.tests.test_market_prices import MarketPriceTestCase
from commera.tests.test_markets import UAE, make_market, use_markets
from commera.tests.test_seo import SitemapFixtureMixin

VALID_EAN_13 = "4006381333931"
VALID_EAN_8 = "96385074"


def set_notes(test, notes):
	frappe.db.set_single_value("Commera Settings", "llms_txt", notes)
	test.addCleanup(frappe.clear_document_cache, "Commera Settings", "Commera Settings")


class TestLlmsTxt(SitemapFixtureMixin, LocaleUrlTestCase):
	def test_the_index_lists_indexable_collections_only(self):
		index = LlmsTxt().get_index()
		self.assertIn(get_url(f"/products?category={self.category_slug}"), index)
		self.assertNotIn(self.noindex_category_slug, index)

	def test_the_index_starts_with_the_store_and_its_notes(self):
		set_notes(self, "Ships from Riyadh.")
		lines = LlmsTxt().get_index().splitlines()
		self.assertTrue(lines[0].startswith("# "))
		self.assertTrue(lines[2].startswith("> "))
		self.assertEqual(lines[4], "Ships from Riyadh.")

	def test_the_index_links_the_llms_txt_of_each_published_language(self):
		index = LlmsTxt().get_index()
		for prefix in ("", "/ar", "/fr"):
			self.assertIn(get_url(f"{prefix}/llms.txt"), index)
		self.assertNotIn(get_url("/de/llms.txt"), index)

	def test_the_index_lists_published_indexable_pages_with_a_route(self):
		shown = self.make_page("shown", published=1, noindex=0)
		hidden = [self.make_page("noindex", 1, 1), self.make_page("draft", 0, 0)]
		blank = self.make_page("blank", 1, 0)
		frappe.db.set_value("Shop Web Page", blank.name, "route", None)
		index = LlmsTxt().get_index()
		self.assertIn(f"- [{shown.name}]({get_url(f'/page/{shown.route}')})", index)
		for page in hidden:
			self.assertNotIn(page.route, index)
		self.assertNotIn(blank.name, index)
		self.assertNotIn("/page/None", index)

	def make_page(self, label, published, noindex):
		suffix = frappe.generate_hash(length=6)
		page = {"doctype": "Shop Web Page", "content": label, "published": published, "noindex": noindex}
		return frappe.get_doc(page).insert(ignore_permissions=True, set_name=f"LLM {label} {suffix}")

	def test_the_store_name_and_description_stay_on_their_lines(self):
		set_notes(self, "Ships from Riyadh.")
		details = frappe._dict(name="Mug\n# Shop", description="Tea\n\n## Mugs")
		with patch.object(llms_txt, "get_shop_details", return_value=details):
			lines = LlmsTxt().get_header().splitlines()
		self.assertEqual(lines[:4], ["# Mug \\# Shop", "", "> Tea \\#\\# Mugs", ""])

	def test_links_follow_the_request_language(self):
		self.open("/ar/llms.txt")
		self.assertIn(get_url("/ar/products"), LlmsTxt().get_index())

	def test_the_full_catalogue_lists_indexable_published_products(self):
		full = LlmsTxt().get_full()
		self.assertIn(get_url(f"/products/{self.published_route}"), full)
		self.assertNotIn(self.noindex_route, full)
		self.assertNotIn(self.unpublished_route, full)
		self.assertNotIn(get_url("/sitemap.xml"), full)

	def test_hidden_products_do_not_use_the_allowance(self):
		products, has_more = llms_txt.get_indexable_products(1)
		self.assertEqual([product["handle"] for product in products], [self.published_route])
		self.assertFalse(has_more)

	def test_a_capped_catalogue_says_so_and_points_to_the_sitemap(self):
		with patch.object(llms_txt, "FULL_CATALOGUE_LIMIT", 0):
			full = LlmsTxt().get_full()
		self.assertNotIn(self.published_route, full)
		self.assertIn(get_url("/sitemap.xml"), full)

	def test_a_published_review_rebuilds_the_cached_catalogue(self):
		frappe.flags.enable_storefront_cache_in_test = True
		self.addCleanup(frappe.flags.pop, "enable_storefront_cache_in_test", None)
		# The fixtures' writes mark the catalogue dirty for this request, which skips the cache.
		clear_all_storefront_caches()
		with patch.object(LlmsTxt, "get_products_section", side_effect=["before", "after"]):
			self.assertIn("before", LlmsTxt().get_full())
			self.assertIn("before", LlmsTxt().get_full())
			bump_epochs("reviews", immediate=True)
			self.assertIn("after", LlmsTxt().get_full())


class TestLlmsTxtMoney(IntegrationTestCase):
	def test_a_price_keeps_the_minor_units_of_its_currency(self):
		frappe.db.set_value("Currency", "KWD", "fraction_units", 1000)
		frappe.db.set_value("Currency", "SAR", "fraction_units", 100)
		frappe.clear_cache(doctype="Currency")
		self.assertEqual(llms_txt.money(1.234, "KWD"), "KWD 1.234")
		self.assertEqual(llms_txt.money(1234.5, "SAR"), "SAR 1,234.50")


class TestLlmsTxtLink(IntegrationTestCase):
	def test_brackets_in_a_title_do_not_end_the_link(self):
		self.assertTrue(link("Mug [blue]", "/products/mug").startswith("- [Mug \\[blue\\]]("))

	def test_a_title_cannot_inject_another_link(self):
		line = link("Mug \\](https://evil.example)", "/products/mug", "Cup](https://evil.example)")
		html = md_to_html(line)
		self.assertEqual(html.count("<a "), 1, html)
		self.assertIn(f'href="{get_url("/products/mug")}"', html)
		self.assertNotIn('href="https://evil.example', html)

	def test_a_line_break_in_a_field_stays_on_one_line(self):
		line = llms_txt.product_line(card(title="Mug\n## Cup", vendor="Acme\n- Evil"))
		self.assertEqual(len(line.splitlines()), 1)
		self.assertIn("[Mug \\#\\# Cup]", line)
		self.assertIn(": Acme - Evil, ", line)

	def test_handles_are_percent_encoded(self):
		line = llms_txt.product_line(card(handle="mug (blue)#1&a b"))
		self.assertIn(f"({get_url('/products/mug%20%28blue%29%231%26a%20b')})", line)

	def test_an_unpriced_product_is_not_sold_in_the_market(self):
		line = llms_txt.product_line(card(price=None, available=False))
		self.assertIn("Not sold in this market", line)
		self.assertNotIn("Sold out", line)

	def test_a_priced_product_shows_its_price_and_stock(self):
		frappe.db.set_value("Currency", "SAR", "fraction_units", 100)
		frappe.clear_cache(doctype="Currency")
		line = llms_txt.product_line(card(price=80, compare_at_price=100, available=False))
		self.assertIn(": SAR 80.00 (was SAR 100.00), Sold out", line)


def card(**fields):
	"""A product card of the SDK with the fields product_line reads."""
	values = {"title": "Mug", "handle": "mug", "vendor": None, "price": 10, "compare_at_price": None}
	values |= {"currency": "SAR", "available": True, "rating": {"count": 0, "average": 0}}
	return values | fields


class TestLlmsTxtMarkets(LocaleUrlTestCase):
	def setUp(self):
		super().setUp()
		use_markets(self)

	def test_a_one_language_store_with_markets_links_each_market(self):
		use_storefront_languages(self, "en", published=("en",))
		make_market("Gulf", [UAE], "en", handle="gulf")
		section = LlmsTxt().get_locales_section()
		self.assertIn(f"]({get_url('/llms.txt')}): ", section)
		self.assertIn(f"]({get_url('/en-ae/llms.txt')}): ", section)

	def test_each_language_of_a_market_has_a_link(self):
		use_storefront_languages(self, "en", published=("en", "ar"))
		make_market("Gulf", [UAE], "ar", ["en"], handle="gulf")
		section = LlmsTxt().get_locales_section()
		for prefix in ("", "/ar", "/ar-ae", "/en-ae"):
			self.assertIn(f"]({get_url(f'{prefix}/llms.txt')})", section)
		self.assertIn("- [Gulf (English)]", section)

	def test_a_one_language_store_without_markets_has_no_section(self):
		use_storefront_languages(self, "en", published=("en",))
		self.assertEqual(LlmsTxt().get_locales_section(), "")


class TestLlmsTxtInMarket(MarketPriceTestCase):
	def test_the_full_catalogue_prices_each_product_in_the_market(self):
		priced = self.make_market_variant("LLM", market_sale=300)
		unpriced = self.make_market_variant("LLM2")
		only_these = {"route": ("in", [priced, unpriced])}
		with self.in_market(), patch.object(llms_txt, "get_segment_filters", return_value=only_these):
			lines = LlmsTxt().get_full().splitlines()
		priced_line = next(line for line in lines if f"/en-ae/products/{priced})" in line)
		unpriced_line = next(line for line in lines if f"/en-ae/products/{unpriced})" in line)
		self.assertIn(llms_txt.money(300, self.currency), priced_line)
		self.assertIn("Not sold in this market", unpriced_line)
		self.assertNotIn("Sold out", unpriced_line)


class TestLlmsTxtPublicPrices(IntegrationTestCase):
	def test_wholesale_buyer_does_not_cache_wholesale_prices_into_public_catalogue(self):
		from commera.api.admin import b2b as admin_b2b
		from commera.api.storefront import wholesale as b2b_api
		from commera.customers.party import get_party
		from commera.discovery.og.generator import build_variant_card_context
		from commera.tests import test_cart_checkout

		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(frappe.clear_document_cache, "Commera Settings", "Commera Settings")
		settings = frappe.get_cached_doc("Commera Settings")
		self.default_price_list = settings.get_default_price_list()
		self.sale_price_list = settings.get_sale_price_list()
		self.warehouse = settings.ecommerce_warehouse
		self.company = settings.company or frappe.db.get_single_value("Global Defaults", "default_company")
		currency = frappe.db.get_value("Price List", self.default_price_list, "currency")
		wholesale_list = f"ZZ LLM Wholesale {frappe.generate_hash(length=6)}"
		frappe.get_doc(
			{
				"doctype": "Price List",
				"price_list_name": wholesale_list,
				"currency": currency,
				"selling": 1,
				"enabled": 1,
			}
		).insert(ignore_permissions=True)

		item = test_cart_checkout.TestCartCheckout.create_item(self, sale_rate=90.0, stock_qty=10.0)
		frappe.get_doc(
			{
				"doctype": "Item Price",
				"item_code": item,
				"price_list": wholesale_list,
				"price_list_rate": 60.0,
			}
		).insert(ignore_permissions=True)

		slug = f"zz-llm-b2b-{frappe.generate_hash(length=8)}"
		variant = frappe.get_doc(
			{
				"doctype": "Style Attribute Variant",
				"name": slug.upper(),
				"item_style": item,
				"attribute_value": "Red",
				"display_name": "ZZ LLM B2B Product",
				"route": slug,
				"is_published": 1,
			}
		)
		variant.db_insert()
		frappe.get_doc(
			{
				"doctype": "Color Size Item",
				"name": frappe.generate_hash(length=10),
				"parent": variant.name,
				"parenttype": "Style Attribute Variant",
				"parentfield": "sizes",
				"size": "Standard",
				"item_code": item,
			}
		).db_insert()

		frappe.db.set_single_value(
			"Commera Settings",
			{"b2b_enabled": 1, "b2b_default_price_list": wholesale_list},
		)
		frappe.clear_document_cache("Commera Settings", "Commera Settings")

		buyer = test_cart_checkout.TestCartCheckout.create_shopper(self)
		frappe.set_user(buyer)
		b2b_api.apply_for_b2b("Loom Studio", "Trade")
		customer = get_party().name
		frappe.set_user("Administrator")
		admin_b2b.save_customer_b2b(customer, "Approved")

		frappe.flags.enable_storefront_cache_in_test = True
		self.addCleanup(frappe.flags.pop, "enable_storefront_cache_in_test", None)
		clear_all_storefront_caches()
		only_this = {"route": slug}

		with patch.object(llms_txt, "get_segment_filters", return_value=only_this):
			frappe.set_user(buyer)
			buyer_full = LlmsTxt().get_full()
			og_context = build_variant_card_context(variant)

			frappe.set_user("Guest")
			guest_full = LlmsTxt().get_full()

		retail_price = llms_txt.money(90, currency)
		wholesale_price = llms_txt.money(60, currency)
		for output in (buyer_full, guest_full):
			self.assertIn(retail_price, output)
			self.assertNotIn(wholesale_price, output)
		self.assertIn("90.00", og_context["price"])
		self.assertNotIn("60.00", og_context["price"])


class TestAiCrawlerRules(IntegrationTestCase):
	def robots_for(self, policy):
		frappe.db.set_single_value("Website Settings", "robots_txt", "")
		frappe.db.set_single_value("Commera Settings", "ai_crawlers", policy)
		setup_robots_txt()
		return frappe.db.get_single_value("Website Settings", "robots_txt")

	def test_a_new_policy_replaces_the_cached_robots_page(self):
		self.robots_for("Allow all")
		self.assertNotIn("GPTBot", self.get_page())
		self.robots_for("Block AI training")
		self.assertIn("User-agent: GPTBot", self.get_page())

	def get_page(self):
		self.addCleanup(frappe.set_user, frappe.session.user)
		frappe.set_user("Guest")
		set_request(method="GET", path="/robots.txt")
		return get_response().get_data(as_text=True)

	def test_allow_all_adds_no_crawler_group(self):
		robots = self.robots_for("Allow all")
		self.assertNotIn("GPTBot", robots)
		self.assertIn(f"# llms.txt: {get_url('/llms.txt')}", robots)

	def test_blocking_training_keeps_ai_search(self):
		robots = self.robots_for("Block AI training")
		for crawler in AI_TRAINING_CRAWLERS:
			self.assertIn(f"User-agent: {crawler}\n", robots)
		for crawler in AI_SEARCH_CRAWLERS:
			self.assertNotIn(crawler, robots)

	def test_an_unknown_policy_blocks_nothing(self):
		frappe.db.set_single_value("Commera Settings", "ai_crawlers", "Block everyone")
		self.assertEqual(get_ai_crawler_rules(), "")

	def test_blocking_all_names_both_groups(self):
		robots = self.robots_for("Block all AI crawlers")
		for crawler in AI_TRAINING_CRAWLERS + AI_SEARCH_CRAWLERS:
			self.assertIn(f"User-agent: {crawler}\n", robots)
		self.assertIn(f"{AI_SEARCH_CRAWLERS[-1]}\nDisallow: /\n", robots)


class TestSaveAiCrawlerPolicy(IntegrationTestCase):
	def setUp(self):
		self.addCleanup(frappe.clear_document_cache, "Commera Settings", "Commera Settings")
		self.addCleanup(delete_page_cache, "robots.txt")
		self.addCleanup(frappe.clear_messages)
		frappe.db.set_single_value("Commera Settings", "ai_crawlers", "Allow all")
		frappe.clear_document_cache("Commera Settings", "Commera Settings")

	def save_policy(self, policy):
		settings = frappe.get_doc("Commera Settings")
		settings.ai_crawlers = policy
		settings.save(ignore_permissions=True)
		return frappe.db.get_single_value("Website Settings", "robots_txt")

	def test_saving_a_policy_rewrites_robots_txt(self):
		frappe.db.set_single_value("Website Settings", "robots_txt", "")
		self.assertIn("User-agent: GPTBot\n", self.save_policy("Block AI training"))

	def test_an_own_robots_txt_is_kept_with_a_warning(self):
		own = "User-agent: *\nDisallow: /secret\n"
		frappe.db.set_single_value("Website Settings", "robots_txt", own)
		frappe.clear_messages()
		self.assertEqual(self.save_policy("Block AI training"), own)
		messages = [frappe.parse_json(message)["message"] for message in frappe.message_log]
		self.assertTrue(any("own robots.txt" in message for message in messages), messages)


class TestGtin(UnitTestCase):
	def test_a_valid_check_digit_is_a_gtin(self):
		for code in (VALID_EAN_13, VALID_EAN_8, "036000291452", "10012345678902"):
			self.assertTrue(seo.is_gtin(code), code)

	def test_a_wrong_check_digit_or_length_is_not(self):
		# "²" passes str.isdigit() but not int(); Arabic-Indic digits are not GS1 digits.
		for code in ("4006381333932", "1234567", "ABC12345", "", "²3456789", "٤٠٠٦٣٨١٣٣٣٩٣١"):
			self.assertFalse(seo.is_gtin(code), code)


class TestProductGtin(IntegrationTestCase):
	def test_the_json_ld_takes_the_first_valid_barcode(self):
		item = frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": f"GTIN-{frappe.generate_hash(length=6)}",
				"item_group": "All Item Groups",
				"stock_uom": "Nos",
				"barcodes": [{"barcode": "SHELF-7"}, {"barcode": VALID_EAN_13}],
			}
		).insert(ignore_permissions=True)
		result = seo.build_product_json_ld({"display_name": "Mug"}, {"item_code": item.name}, images=[])
		self.assertEqual(result["gtin"], VALID_EAN_13)

	def test_a_padded_barcode_is_published_trimmed(self):
		item = frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": f"GTIN-{frappe.generate_hash(length=6)}",
				"item_group": "All Item Groups",
				"stock_uom": "Nos",
				"barcodes": [{"barcode": f" {VALID_EAN_13} "}],
			}
		).insert(ignore_permissions=True)
		self.assertEqual(seo.get_gtin(item.name), VALID_EAN_13)

	def test_the_selected_size_gives_the_gtin(self):
		size = frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": f"GTIN-{frappe.generate_hash(length=6)}",
				"item_group": "All Item Groups",
				"stock_uom": "Nos",
				"barcodes": [{"barcode": VALID_EAN_8}],
			}
		).insert(ignore_permissions=True)
		result = seo.build_product_json_ld(
			{"display_name": "Mug"}, {"item_code": "NO-SUCH-TEMPLATE"}, images=[], variant_item_code=size.name
		)
		self.assertEqual((result["sku"], result["gtin"]), ("NO-SUCH-TEMPLATE", VALID_EAN_8))

	def test_no_barcode_leaves_the_gtin_out(self):
		result = seo.build_product_json_ld({"display_name": "Mug"}, {"item_code": "NO-SUCH-ITEM"}, images=[])
		self.assertNotIn("gtin", result)


class TestClearSeededLlmsTxt(IntegrationTestCase):
	def test_the_seeded_default_is_cleared(self):
		set_notes(self, clear_seeded_llms_txt.OLD_DEFAULT.replace("\n", "\r\n"))
		clear_seeded_llms_txt.execute()
		self.assertFalse(frappe.db.get_single_value("Commera Settings", "llms_txt"))

	def test_a_merchant_text_is_kept(self):
		set_notes(self, "Ships from Riyadh.")
		clear_seeded_llms_txt.execute()
		self.assertEqual(frappe.db.get_single_value("Commera Settings", "llms_txt"), "Ships from Riyadh.")
