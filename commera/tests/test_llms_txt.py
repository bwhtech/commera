from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase, UnitTestCase
from frappe.utils import get_url, set_request
from frappe.website.serve import get_response

from commera import llms_txt, seo
from commera.llms_txt import LlmsTxt, link
from commera.migrate import AI_SEARCH_CRAWLERS, AI_TRAINING_CRAWLERS, setup_robots_txt
from commera.patches import clear_seeded_llms_txt
from commera.storefront_cache import bump_epochs, clear_all_storefront_caches
from commera.tests.test_localization_urls import LocaleUrlTestCase
from commera.tests.test_seo import SitemapFixtureMixin

VALID_EAN_13 = "4006381333931"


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


class TestLlmsTxtLink(UnitTestCase):
	def test_brackets_in_a_title_do_not_end_the_link(self):
		self.assertTrue(link("Mug [blue]", "/products/mug").startswith("- [Mug \\[blue\\]]("))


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

	def test_blocking_all_names_both_groups(self):
		robots = self.robots_for("Block all AI crawlers")
		for crawler in AI_TRAINING_CRAWLERS + AI_SEARCH_CRAWLERS:
			self.assertIn(f"User-agent: {crawler}\n", robots)
		self.assertIn(f"{AI_SEARCH_CRAWLERS[-1]}\nDisallow: /\n", robots)


class TestGtin(UnitTestCase):
	def test_a_valid_check_digit_is_a_gtin(self):
		for code in (VALID_EAN_13, "96385074", "036000291452", "10012345678902"):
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
