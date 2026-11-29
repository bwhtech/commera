import json
import re
from io import StringIO
from unittest.mock import patch
from urllib.parse import parse_qsl, urlsplit
from xml.etree import ElementTree

import frappe
from frappe.utils import get_url, set_request
from frappe.website.serve import get_response

from commera import storefront_cache
from commera.llms_txt import LlmsTxt
from commera.localization import pin_localization, resolve
from commera.localization.content import register
from commera.merchant_feed import FEED_PATH, GOOGLE_NAMESPACE, MerchantFeed, merchant_id
from commera.tests.test_llms_txt import VALID_EAN_13
from commera.tests.test_market_card_prices import CardPriceTestCase
from commera.tests.test_product_details import ProductDetailPriceTestCase

G = f"{{{GOOGLE_NAMESPACE}}}"
PRODUCT_FORM = re.compile(r"x-data='product_form\((.*?)\)'")
JSON_LD = re.compile(r'<script type="application/ld\+json">(.*?)</script>', re.DOTALL)
SCHEMA_AVAILABILITY = {
	"in_stock": "https://schema.org/InStock",
	"out_of_stock": "https://schema.org/OutOfStock",
}


class TestMerchantFeed(CardPriceTestCase):
	def feed(self):
		return ElementTree.fromstring(MerchantFeed().build())

	def items_of(self, variant_name):
		"""The feed's items of one product by item code: other tests' products share the site."""
		codes = set(frappe.get_all("Color Size Item", filters={"parent": variant_name}, pluck="item_code"))
		return {
			item.findtext(f"{G}id"): item
			for item in self.feed().iter("item")
			if item.findtext(f"{G}id") in {merchant_id(code) for code in codes}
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
		options = {
			option.findtext(f"{G}name"): option.findtext(f"{G}value")
			for option in items[item_codes["M"]].findall(f"{G}variant_option")
		}
		self.assertEqual(options["size"], "M")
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

	def test_a_gtin_or_brand_and_mpn_identifies_the_product(self):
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
		self.assertEqual(item.findtext(f"{G}identifier_exists"), "no")
		self.assertIsNone(item.find(f"{G}mpn"))

		manufacturer = frappe.get_doc(
			{"doctype": "Manufacturer", "short_name": f"Feed {self.suffix}"}
		).insert()
		frappe.get_doc(
			{
				"doctype": "Item Manufacturer",
				"item_code": item_codes["L"],
				"manufacturer": manufacturer.name,
				"manufacturer_part_no": "PART-L-123",
				"is_default": 1,
			}
		).insert()
		item = self.items_of(name)[item_codes["L"]]
		self.assertEqual(item.findtext(f"{G}mpn"), "PART-L-123")
		self.assertIsNone(item.find(f"{G}identifier_exists"))

		frappe.db.set_value("Item", style, "brand", None)
		item = self.items_of(name)[item_codes["L"]]
		self.assertEqual(item.findtext(f"{G}mpn"), "PART-L-123")
		self.assertEqual(item.findtext(f"{G}identifier_exists"), "no")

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
		self.assertIn(f'<rss version="2.0" xmlns:g="{GOOGLE_NAMESPACE}">', MerchantFeed().build())
		self.assertEqual(item.findtext("title"), "Tea & <Cups>")
		self.assertEqual(item.findtext("description"), "Soft & warm")
		self.assertTrue(item.findtext(f"{G}image_link").startswith("http"))

	def test_colours_and_sizes_share_a_group_after_a_route_edit(self):
		name, codes = self.make_product("GROUP", {"M": (80, None), "L": (90, None)})
		style = frappe.db.get_value("Style Attribute Variant", name, "item_style")
		other_code = self.make_item("OTHER-COLOUR")
		self.make_item_price(other_code, self.sale_price_list, 70)
		other = self.make_variant(other_code, f"other-colour-{self.suffix.lower()}")
		frappe.db.set_value("Style Attribute Variant", other.name, "item_style", style)
		before = self.items_of(name)[codes["M"]]
		frappe.db.set_value("Style Attribute Variant", name, "route", f"changed-{self.suffix.lower()}")
		items = [*self.items_of(name).values(), *self.items_of(other.name).values()]
		self.assertEqual(len(items), 3)
		self.assertEqual(
			{item.findtext(f"{G}item_group_id") for item in items}, {merchant_id(self.configurator)}
		)
		self.assertEqual({item.findtext(f"{G}item_group_title") for item in items}, {style})
		self.assertEqual(items[0].findtext(f"{G}item_group_id"), before.findtext(f"{G}item_group_id"))

	def test_long_item_and_group_ids_are_bounded_and_stable(self):
		name, codes = self.make_product("LONG-" + "x" * 60, {"M": (80, None)})
		long_group = "group-" + "y" * 60
		frappe.get_doc(
			{
				"doctype": "Style Attribute Configurator",
				"item_template": codes["M"],
				"item_attribute": "ZZ Test Attribute",
			}
		).insert(set_name=long_group)
		frappe.db.set_value("Style Attribute Variant", name, "configurator", long_group)
		item = self.items_of(name)[merchant_id(codes["M"])]
		self.assertEqual(item.findtext(f"{G}item_group_id"), merchant_id(long_group))
		for tag in ("id", "item_group_id"):
			self.assertLessEqual(len(item.findtext(f"{G}{tag}")), 50)
		self.assertEqual(
			self.items_of(name)[merchant_id(codes["M"])].findtext(f"{G}id"), item.findtext(f"{G}id")
		)
		self.assertNotEqual(merchant_id(codes["M"]), merchant_id(codes["M"] + "x"))
		self.assertNotEqual(merchant_id(codes["M"]), merchant_id(merchant_id(codes["M"])))
		self.assertEqual(merchant_id("SHORT-SKU"), "SHORT-SKU")

	def test_products_without_images_are_left_out(self):
		name, _codes = self.make_product("NOIMAGE", {"M": (80, None)})
		frappe.db.delete("Website Slideshow Item", {"parent": name})
		self.assertEqual(self.items_of(name), {})

	def test_nonpositive_prices_are_left_out(self):
		for rate in (0, -1, 0.001):
			with self.subTest(rate=rate):
				name, _codes = self.make_product(f"PRICE-{rate}", {"M": (rate, 100)})
				self.assertEqual(self.items_of(name), {})

	def test_items_are_serialized_before_the_next_item_is_built(self):
		name, _codes = self.make_product("INCREMENTAL", {"M": (80, None), "L": (90, None)})
		product = frappe.get_doc("Style Attribute Variant", name)
		output = StringIO()
		assert_in = self.assertIn

		class ObservedFeed(MerchantFeed):
			def get_items(self, batch, row):
				if row.name != product.name:
					return
				for index, item in enumerate(super().get_items(batch, row)):
					if index:
						assert_in("</item>", output.getvalue())
					yield item

		for fragment in ObservedFeed().iter_xml():
			output.write(fragment)
		self.assertEqual(len(list(ElementTree.fromstring(output.getvalue()).iter("item"))), 2)

	def test_cached_feed_uses_pricing_date_and_stays_out_of_worker_cache(self):
		_name, codes = self.make_product("DATED", {"M": (80, 100)})
		price = frappe.db.get_value(
			"Item Price", {"item_code": codes["M"], "price_list": self.sale_price_list}
		)
		frappe.db.set_value("Item Price", price, {"valid_from": "2030-01-02", "valid_upto": "2030-01-02"})
		frappe.flags.enable_storefront_cache_in_test = True
		self.addCleanup(frappe.flags.pop, "enable_storefront_cache_in_test", None)
		dirty = frappe.local._commera_sf_dirty_domains
		frappe.local._commera_sf_dirty_domains = set()
		self.addCleanup(setattr, frappe.local, "_commera_sf_dirty_domains", dirty)

		class CachedFeed(MerchantFeed):
			def build(self):
				raise AssertionError("The feed should come from Redis")

		for day, amount in (("2030-01-01", 100), ("2030-01-02", 80), ("2030-01-03", 100)):
			with (
				self.subTest(day=day),
				patch("commera.merchant_feed.nowdate", return_value=day),
				patch("commera.base_prices.nowdate", return_value=day),
			):
				xml = MerchantFeed().get_xml()
				frappe.local.cache.clear()
				self.assertEqual(CachedFeed().get_xml(), xml)
				item = next(
					item
					for item in ElementTree.fromstring(xml).iter("item")
					if item.findtext(f"{G}id") == codes["M"]
				)
				self.assertEqual(
					item.findtext(f"{G}sale_price") or item.findtext(f"{G}price"), self.money(amount)
				)
				self.assertFalse(any("<rss" in str(entry) for entry in storefront_cache._l1_api.values()))

	def test_a_single_size_links_the_page_and_one_size_among_others_picks_itself(self):
		single, _codes = self.make_product("SINGLE", {"M": (80, None)})
		mixed, codes = self.make_product("MIXED", {"M": (80, None), "One Size": (90, None)})
		route = frappe.db.get_value("Style Attribute Variant", single, "route")

		self.assertEqual(
			next(iter(self.items_of(single).values())).findtext("link"), get_url(f"/products/{route}")
		)
		item = self.items_of(mixed)[codes["One Size"]]
		self.assertTrue(item.findtext("link").endswith("?size=One+Size"))
		self.assertEqual(item.findtext(f"{G}size"), "One Size")

	def test_only_a_colour_axis_is_sent_as_the_colour(self):
		name, codes = self.make_product("AXIS", {"M": (80, None)})
		colour = frappe.db.get_value("Style Attribute Variant", name, "attribute_value")
		self.assertIsNone(self.items_of(name)[codes["M"]].find(f"{G}color"))

		frappe.db.set_value("Style Attribute Configurator", self.configurator, "item_attribute", "Color")
		item = self.items_of(name)[codes["M"]]
		self.assertEqual(item.findtext(f"{G}color"), colour)
		self.assertIn("color", {option.findtext(f"{G}name") for option in item.findall(f"{G}variant_option")})

	def test_the_cached_feed_keeps_each_host_and_scheme_apart(self):
		self.make_product("HOSTS", {"M": (80, None)})
		frappe.flags.enable_storefront_cache_in_test = True
		self.addCleanup(frappe.flags.pop, "enable_storefront_cache_in_test", None)
		dirty = frappe.local._commera_sf_dirty_domains
		frappe.local._commera_sf_dirty_domains = set()
		self.addCleanup(setattr, frappe.local, "_commera_sf_dirty_domains", dirty)
		self.addCleanup(setattr, frappe.local, "request", getattr(frappe.local, "request", None))

		for headers in (
			{"Host": "shop.example"},
			{"Host": "shop.example", "X-Forwarded-Proto": "https"},
			{"Host": "other.example"},
		):
			with self.subTest(headers=headers):
				set_request(method="GET", path=FEED_PATH, headers=headers)
				channel_link = ElementTree.fromstring(MerchantFeed().get_xml()).findtext("channel/link")
				self.assertTrue(channel_link.startswith(get_url()))
				self.assertTrue(
					channel_link.startswith(
						("https://" if "X-Forwarded-Proto" in headers else "http://") + headers["Host"]
					)
				)

	def test_llms_txt_links_the_feed(self):
		self.assertIn(get_url(FEED_PATH), LlmsTxt().get_index())

	def test_public_http_path_returns_the_feed(self):
		self.addCleanup(frappe.clear_document_cache, "Commera Settings", "Commera Settings")
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.db.set_single_value("Commera Settings", "storefront_published", 1)
		_name, codes = self.make_product("HTTP", {"M": (80, None)})
		frappe.set_user("Guest")
		set_request(method="GET", path=FEED_PATH)
		response = get_response()
		self.assertEqual(response.status_code, 200)
		self.assertIn("application/xml", response.content_type)
		feed = ElementTree.fromstring(response.get_data(as_text=True))
		self.assertIn(codes["M"], {item.findtext(f"{G}id") for item in feed.iter("item")})


class TestFeedMatchesLandingPage(CardPriceTestCase):
	"""Google checks each item's price and availability against its link, so every link must show them."""

	def setUp(self):
		super().setUp()
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(frappe.clear_document_cache, "Commera Settings", "Commera Settings")
		self.addCleanup(setattr, frappe.local, "form_dict", frappe._dict())
		frappe.db.set_single_value("Commera Settings", "storefront_published", 1)
		settings = frappe.get_doc("Shop Theme Settings")
		settings.active_theme = "Commera Standard"
		settings.save()
		self.addCleanup(frappe.clear_cache)

	def get_landing_page(self, link: str, sku: str) -> tuple[dict, str]:
		"""The page's JSON-LD offer for one SKU and the size it preselects, as a guest sees it."""
		url = urlsplit(link)
		frappe.set_user("Guest")
		set_request(method="GET", path=url.path, query_string=url.query)
		frappe.local.form_dict = frappe._dict(parse_qsl(url.query))
		response = get_response()
		frappe.set_user("Administrator")
		self.assertEqual(response.status_code, 200, link)
		html = response.get_data(as_text=True)
		product = next(
			block
			for block in (json.loads(script) for script in JSON_LD.findall(html))
			if block["@type"] in ("Product", "ProductGroup")
		)
		variants = product.get("hasVariant") or [product]
		offer = next(variant for variant in variants if variant["sku"] == sku)["offers"]
		return offer, json.loads(PRODUCT_FORM.search(html).group(1))["size"]

	def test_each_item_link_shows_the_item_price_sku_and_availability(self):
		name, codes = self.make_product("LANDING", {"M": (80, 100), "L": (None, 120), "One Size": (90, None)})
		sold_out = ProductDetailPriceTestCase.make_item(self, "SOLDOUT")
		self.make_item_price(sold_out, self.sale_price_list, 95)
		variant = frappe.get_doc("Style Attribute Variant", name)
		variant.append("sizes", {"size": "XL", "item_code": sold_out})
		variant.save(ignore_permissions=True)
		_single, single_codes = self.make_product("LANDING-ONE", {"M": (70, None)})

		feed = ElementTree.fromstring(MerchantFeed().build())
		items = [
			item
			for item in feed.iter("item")
			if item.findtext(f"{G}id") in {*codes.values(), *single_codes.values(), sold_out}
		]

		self.assertEqual(len(items), 5)
		self.assertEqual({item.findtext(f"{G}availability") for item in items}, {"in_stock", "out_of_stock"})
		for item in items:
			sku = item.findtext(f"{G}id")
			with self.subTest(sku=sku):
				link = item.findtext("link")
				offer, selected_size = self.get_landing_page(link, sku)
				# The page is fetched on the test request's host, not the site's.
				self.assertEqual(urlsplit(offer["url"])[2:], urlsplit(link)[2:])
				picked = dict(parse_qsl(urlsplit(link).query)).get("size")
				self.assertEqual(selected_size, picked or item.findtext(f"{G}size"))
				paid = item.findtext(f"{G}sale_price") or item.findtext(f"{G}price")
				self.assertEqual(f"{offer['price']} {offer['priceCurrency']}", paid)
				self.assertEqual(
					offer["availability"], SCHEMA_AVAILABILITY[item.findtext(f"{G}availability")]
				)
