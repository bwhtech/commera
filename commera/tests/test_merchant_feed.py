from xml.etree import ElementTree

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import get_url

from commera.llms_txt import LlmsTxt
from commera.localization import pin_localization, resolve
from commera.localization.content import register
from commera.merchant_feed import FEED_PATH, GOOGLE_NAMESPACE, MerchantFeed
from commera.storefront_access import PrivateStorefrontPage, is_storefront_path
from commera.tests.test_llms_txt import VALID_EAN_13
from commera.tests.test_market_card_prices import CardPriceTestCase
from commera.tests.test_product_details import ProductDetailPriceTestCase

G = f"{{{GOOGLE_NAMESPACE}}}"


class TestMerchantFeed(CardPriceTestCase):
	def feed(self):
		return ElementTree.fromstring(MerchantFeed().build())

	def items_of(self, variant_name):
		"""The feed's items of one product by item code: other tests' products share the site."""
		route = frappe.db.get_value("Style Attribute Variant", variant_name, "route")
		return {
			item.findtext(f"{G}id"): item
			for item in self.feed().iter("item")
			if item.findtext(f"{G}item_group_id") == route
		}

	def money(self, amount, currency=None):
		return f"{amount:.2f} {currency or self.store_currency}"

	def test_each_priced_size_is_one_item(self):
		name, item_codes = self.make_product("SIZES", {"M": (80, 100), "L": (None, 120)})
		unpriced = self.make_item("SIZES-XL")
		variant = frappe.get_doc("Style Attribute Variant", name)
		variant.append("sizes", {"size": "XL", "item_code": unpriced})
		variant.save(ignore_permissions=True)

		items = self.items_of(name)

		self.assertEqual(set(items), {item_codes["M"], item_codes["L"]})
		self.assertEqual(
			items[item_codes["M"]].findtext("link"), get_url(f"/products/{variant.route}?size=M")
		)
		self.assertEqual(items[item_codes["M"]].findtext(f"{G}size"), "M")
		self.assertEqual(items[item_codes["M"]].findtext(f"{G}condition"), "new")

	def test_a_compare_at_price_is_the_price_and_the_rate_paid_the_sale_price(self):
		name, item_codes = self.make_product("SALE", {"M": (80, 100), "L": (None, 120)})

		items = self.items_of(name)

		on_sale, full_price = items[item_codes["M"]], items[item_codes["L"]]
		self.assertEqual(on_sale.findtext(f"{G}price"), self.money(100))
		self.assertEqual(on_sale.findtext(f"{G}sale_price"), self.money(80))
		self.assertEqual(full_price.findtext(f"{G}price"), self.money(120))
		self.assertIsNone(full_price.find(f"{G}sale_price"))

	def test_a_market_feed_has_its_prices_currency_and_urls(self):
		route = self.make_market_variant("GULF", market_sale=300, market_compare_at=400)
		name = frappe.db.get_value("Style Attribute Variant", {"route": route})

		with self.in_market():
			item = next(iter(self.items_of(name).values()))

		self.assertEqual(item.findtext(f"{G}price"), self.money(400, self.currency))
		self.assertEqual(item.findtext(f"{G}sale_price"), self.money(300, self.currency))
		self.assertTrue(item.findtext("link").startswith(get_url(f"/en-ae/products/{route}")))

	def test_a_language_feed_has_its_text_and_urls(self):
		name, _item_codes = self.make_product("ARABIC", {"M": (80, None)})
		register("Style Attribute Variant", name, "display_name", "ar", "قميص")

		with pin_localization(resolve("/ar/")[0]):
			item = next(iter(self.items_of(name).values()))
			language = self.feed().findtext("channel/language")

		self.assertEqual(item.findtext("title"), "قميص")
		self.assertTrue(item.findtext("link").startswith(get_url("/ar/products/")))
		self.assertEqual(language, "ar")

	def test_a_size_without_stock_is_out_of_stock(self):
		# A stock item with no stock: MarketPriceTestCase.make_item makes untracked ones.
		stocked = ProductDetailPriceTestCase.make_item(self, "STOCKED")
		self.make_item_price(stocked, self.sale_price_list, 80)
		name = self.make_variant(stocked, f"feed-test-stocked-{self.suffix.lower()}").name
		in_stock, _item_codes = self.make_product("UNLIMITED", {"M": (80, None)})

		self.assertEqual(
			next(iter(self.items_of(name).values())).findtext(f"{G}availability"), "out_of_stock"
		)
		self.assertEqual(
			next(iter(self.items_of(in_stock).values())).findtext(f"{G}availability"), "in_stock"
		)

	def test_a_gtin_or_a_brand_identifies_the_product(self):
		name, item_codes = self.make_product("IDS", {"M": (80, None), "L": (90, None)})
		item = frappe.get_doc("Item", item_codes["M"])
		item.append("barcodes", {"barcode": VALID_EAN_13})
		item.save()

		items = self.items_of(name)
		self.assertEqual(items[item_codes["M"]].findtext(f"{G}gtin"), VALID_EAN_13)
		self.assertIsNone(items[item_codes["M"]].find(f"{G}identifier_exists"))
		self.assertEqual(items[item_codes["L"]].findtext(f"{G}identifier_exists"), "no")

		brand = frappe.get_doc({"doctype": "Brand", "brand": f"Feed {self.suffix}"}).insert()
		# The brand is the product's, from the Item it is styled on.
		style = frappe.db.get_value("Style Attribute Variant", name, "item_style")
		frappe.db.set_value("Item", style, "brand", brand.name)
		item = self.items_of(name)[item_codes["L"]]
		self.assertEqual(item.findtext(f"{G}brand"), brand.name)
		self.assertIsNone(item.find(f"{G}identifier_exists"))

	def test_unpublished_and_noindex_products_are_left_out(self):
		noindex, _item_codes = self.make_product("NOINDEX", {"M": (80, None)})
		unpublished, _item_codes = self.make_product("UNPUBLISHED", {"M": (80, None)})
		frappe.db.set_value("Style Attribute Variant", noindex, "noindex", 1)
		frappe.db.set_value("Style Attribute Variant", unpublished, "is_published", 0)

		self.assertEqual(self.items_of(noindex), {})
		self.assertEqual(self.items_of(unpublished), {})

	def test_the_feed_is_rss_with_escaped_text(self):
		name, _item_codes = self.make_product("ESCAPE", {"M": (80, None)})
		frappe.db.set_value("Style Attribute Variant", name, "display_name", "Tea & <Cups>\x0b")
		frappe.db.set_value(
			"Item",
			frappe.db.get_value("Style Attribute Variant", name, "item_style"),
			"description",
			"<p>Soft &amp; warm</p>",
		)

		feed = self.feed()
		item = next(iter(self.items_of(name).values()))

		self.assertEqual((feed.tag, feed.get("version")), ("rss", "2.0"))
		self.assertEqual(item.findtext("title"), "Tea & <Cups>")
		self.assertEqual(item.findtext("description"), "Soft & warm")
		self.assertTrue(item.findtext(f"{G}image_link").startswith("http"))

	def test_llms_txt_links_the_feed(self):
		self.assertIn(get_url(FEED_PATH), LlmsTxt().get_index())


class TestPrivateStoreHidesTheFeed(IntegrationTestCase):
	def test_a_private_store_hides_the_feed(self):
		self.addCleanup(frappe.clear_document_cache, "Commera Settings", "Commera Settings")
		frappe.db.set_single_value("Commera Settings", "storefront_published", 0)
		frappe.set_user("Guest")
		self.addCleanup(frappe.set_user, "Administrator")

		self.assertTrue(is_storefront_path(FEED_PATH))
		self.assertTrue(PrivateStorefrontPage(FEED_PATH.lstrip("/")).can_render())
