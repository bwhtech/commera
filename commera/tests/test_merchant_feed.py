import json
import re
from io import StringIO
from unittest.mock import patch
from urllib.parse import parse_qsl, urlsplit
from xml.etree import ElementTree

import frappe
from frappe.utils import get_url, set_request
from frappe.website.serve import get_response

from commera.discovery.llms_txt import LlmsTxt
from commera.discovery.merchant_feed import FEED_PATH, GOOGLE_NAMESPACE, MerchantFeed, merchant_id
from commera.localization import pin_localization, resolve
from commera.localization.content import register
from commera.localization.market_prices import MarketPrices
from commera.storefront import cache as storefront_cache
from commera.tests.test_llms_txt import VALID_EAN_13
from commera.tests.test_market_card_prices import CardPriceTestCase
from commera.tests.test_market_prices import make_price_list
from commera.tests.test_product_details import ProductDetailPriceTestCase

G = f"{{{GOOGLE_NAMESPACE}}}"
PRODUCT_FORM = re.compile(r"x-data='product_form\((.*?)\)'")
JSON_LD = re.compile(r'<script type="application/ld\+json">(.*?)</script>', re.DOTALL)
SCHEMA_AVAILABILITY = {
	"in_stock": "https://schema.org/InStock",
	"out_of_stock": "https://schema.org/OutOfStock",
}


class TestMerchantFeed(CardPriceTestCase):
	def feed(self, feed=None):
		return ElementTree.fromstring((feed or MerchantFeed()).build())

	def items_of(self, variant_name, feed=None):
		"""The feed's items of one product by item code: other tests' products share the site."""
		codes = set(frappe.get_all("Color Size Item", filters={"parent": variant_name}, pluck="item_code"))
		return {
			item.findtext(f"{G}id"): item
			for item in self.feed(feed).iter("item")
			if item.findtext(f"{G}id") in {merchant_id(code) for code in codes}
		}

	def make_configurator(self, item_code, name=None):
		configurator = frappe.get_doc(
			{
				"doctype": "Style Attribute Configurator",
				"item_template": item_code,
				"item_attribute": "ZZ Test Attribute",
			}
		)
		return configurator.insert(set_name=name).name

	def use_own_style(self, variant_name, label):
		"""An Item of its own to style the product on: a fixture style may be shared."""
		style = self.make_item(label)
		frappe.db.set_value("Style Attribute Variant", variant_name, "item_style", style)
		return style

	def use_feed_cache(self):
		frappe.flags.enable_storefront_cache_in_test = True
		self.addCleanup(frappe.flags.pop, "enable_storefront_cache_in_test", None)
		dirty = frappe.local._commera_sf_dirty_domains
		frappe.local._commera_sf_dirty_domains = set()
		self.addCleanup(setattr, frappe.local, "_commera_sf_dirty_domains", dirty)

	def options_of(self, item):
		return {
			option.findtext(f"{G}name"): option.findtext(f"{G}value")
			for option in item.findall(f"{G}variant_option")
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
		self.make_product("ARABIC-SIBLING", {"M": (80, None)})
		register("Style Attribute Variant", name, "display_name", "ar", "قميص")
		style = frappe.db.get_value("Style Attribute Variant", name, "item_style")
		translation = {"doctype": "Translation", "language": "ar", "source_text": style}
		translation = frappe.get_doc({**translation, "translated_text": "قمصان"}).insert()
		self.addCleanup(frappe.delete_doc, "Translation", translation.name, force=True)

		with pin_localization(resolve("/ar/")[0]):
			item = next(iter(self.items_of(name).values()))
			language = self.feed().findtext("channel/language")

		self.assertEqual(item.findtext("title"), "قميص")
		self.assertEqual(item.findtext(f"{G}item_group_title"), "قمصان")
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

	def test_a_manufacturer_part_number_change_invalidates_the_cached_feed(self):
		_name, codes = self.make_product("MPN", {"M": (80, None)})
		manufacturer = frappe.get_doc(
			{"doctype": "Manufacturer", "short_name": f"MPN {self.suffix}"}
		).insert()
		self.use_feed_cache()
		part = {"doctype": "Item Manufacturer", "item_code": codes["M"], "manufacturer": manufacturer.name}
		frappe.get_doc({**part, "manufacturer_part_no": "PART-M", "is_default": 1}).insert()
		self.assertIn("catalog", frappe.local._commera_sf_dirty_domains)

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
		# Two sizes: one product with one size is in no group.
		name, codes = self.make_product("LONG-" + "x" * 60, {"M": (80, None), "L": (90, None)})
		long_group = self.make_configurator(codes["M"], "group-" + "y" * 60)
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
				patch("commera.discovery.merchant_feed.nowdate", return_value=day),
				patch("commera.catalog.base_prices.nowdate", return_value=day),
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
		self.make_product("AXIS-SIBLING", {"M": (80, None)})
		colour = frappe.db.get_value("Style Attribute Variant", name, "attribute_value")
		self.assertIsNone(self.items_of(name)[codes["M"]].find(f"{G}color"))

		frappe.db.set_value("Style Attribute Configurator", self.configurator, "item_attribute", "Color")
		item = self.items_of(name)[codes["M"]]
		self.assertEqual(item.findtext(f"{G}color"), colour)
		self.assertIn("color", {option.findtext(f"{G}name") for option in item.findall(f"{G}variant_option")})

	def test_the_cached_feed_keeps_each_host_and_scheme_apart(self):
		# A fixed site URL takes precedence over the request headers this test exercises.
		self.enterContext(patch.dict(frappe.local.conf, host_name=None, hostname=None))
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

	def test_prices_have_the_currency_minor_units(self):
		name, codes = self.make_product("KWD", {"M": (80, None), "L": (90, None)})
		sale, compare_at = make_price_list("Kuwait Sale", "KWD"), make_price_list("Kuwait Compare", "KWD")
		# L's compare-at rate is above its rate, but not once both are rounded to fils.
		for size, (rate, compare_at_rate) in {"M": (12.345, 15.5), "L": (10.0001, 10.0004)}.items():
			self.make_item_price(codes[size], sale, rate)
			self.make_item_price(codes[size], compare_at, compare_at_rate)
		self.assertEqual(
			frappe.db.get_value(
				"Item Price", {"item_code": codes["L"], "price_list": compare_at}, "price_list_rate"
			),
			10.0004,
		)

		items = self.items_of(name, MerchantFeed(MarketPrices("kuwait", False, sale, compare_at, "KWD")))

		self.assertEqual(items[codes["M"]].findtext(f"{G}price"), "15.500 KWD")
		self.assertEqual(items[codes["M"]].findtext(f"{G}sale_price"), "12.345 KWD")
		self.assertEqual(items[codes["L"]].findtext(f"{G}price"), "10.000 KWD")
		self.assertIsNone(items[codes["L"]].find(f"{G}sale_price"))

	def test_a_compare_at_price_equal_once_rounded_is_no_sale(self):
		name, codes = self.make_product("ROUNDED", {"M": (80.001, 80.004)})
		item = self.items_of(name)[codes["M"]]
		self.assertEqual(item.findtext(f"{G}price"), self.money(80))
		self.assertIsNone(item.find(f"{G}sale_price"))

	def test_bad_rows_leave_the_rest_of_the_feed(self):
		missing, codes = self.make_product("MISSING", {"M": (80, None), "L": (90, None)})
		frappe.db.delete("Item", codes["L"])
		ungrouped, ungrouped_codes = self.make_product("UNGROUPED", {"M": (80, None), "L": (90, None)})
		frappe.db.set_value("Style Attribute Variant", ungrouped, {"configurator": None, "display_name": ""})
		style = self.use_own_style(ungrouped, "UNGROUPED-STYLE")
		frappe.db.set_value("Item", style, {"item_name": None, "description": None})

		self.assertEqual(set(self.items_of(missing)), {codes["M"]})
		broken, _codes = self.make_product("BROKEN", {"M": (80, None)})

		class BrokenFeed(MerchantFeed):
			def get_item(self, batch, product, size, variant):
				if product.name == broken:
					raise ValueError("A bad row")
				return super().get_item(batch, product, size, variant)

		self.assertEqual(self.items_of(broken, BrokenFeed()), {})
		self.assertEqual(set(self.items_of(missing, BrokenFeed())), {codes["M"]})
		items = self.items_of(ungrouped)
		self.assertEqual(set(items), set(ungrouped_codes.values()))
		for item in items.values():
			self.assertIsNone(item.find(f"{G}item_group_id"))
			self.assertIsNone(item.find("title"))

	def test_html_paragraphs_stay_apart_and_an_empty_description_is_the_title(self):
		name, codes = self.make_product("PARAGRAPHS", {"M": (80, None)})
		style = self.use_own_style(name, "PARAGRAPHS-STYLE")
		frappe.db.set_value("Item", style, "description", "<p>One.</p><p>Two &amp; three.</p>")
		self.assertEqual(self.items_of(name)[codes["M"]].findtext("description"), "One. Two & three.")

		frappe.db.set_value("Item", style, "description", "<p>\x0b</p>")
		item = self.items_of(name)[codes["M"]]
		self.assertEqual(item.findtext("description"), item.findtext("title"))

	def test_a_single_sku_is_in_no_group(self):
		name, codes = self.make_product("SKU", {"M": (80, None)})
		frappe.db.set_value(
			"Style Attribute Variant", name, "configurator", self.make_configurator(codes["M"])
		)

		item = self.items_of(name)[codes["M"]]

		for tag in ("item_group_id", "item_group_title", "variant_option"):
			self.assertIsNone(item.find(f"{G}{tag}"))
		self.assertEqual(item.findtext(f"{G}size"), "M")

	def test_siblings_on_another_axis_differ_by_their_variant_option(self):
		first, codes = self.make_product("MATERIAL-A", {"M": (80, None)})
		second, other_codes = self.make_product("MATERIAL-B", {"M": (90, None)})
		configurator = self.make_configurator(codes["M"])
		for name in (first, second):
			frappe.db.set_value("Style Attribute Variant", name, "configurator", configurator)

		items = [self.items_of(first)[codes["M"]], self.items_of(second)[other_codes["M"]]]

		self.assertEqual({item.findtext(f"{G}item_group_id") for item in items}, {configurator})
		values = [
			frappe.db.get_value("Style Attribute Variant", name, "attribute_value")
			for name in (first, second)
		]
		self.assertEqual(
			[self.options_of(item) for item in items],
			[{"ZZ Test Attribute": value, "size": "M"} for value in values],
		)
		self.assertIsNone(items[0].find(f"{G}color"))

	def test_only_public_raster_images_are_sent(self):
		name, codes = self.make_product("IMAGES", {"M": (80, None)})
		variant = frappe.get_doc("Style Attribute Variant", name)
		variant.images = []
		for image in ("/private/files/feed.jpg", "/files/feed.SVG", " ", "  /files/feed.jpg  "):
			variant.append("images", {"image": image})
		variant.save(ignore_permissions=True)

		item = self.items_of(name)[codes["M"]]

		self.assertEqual(item.findtext(f"{G}image_link"), get_url("/files/feed.jpg"))
		self.assertIsNone(item.find(f"{G}additional_image_link"))

	def test_a_rebuild_replaces_the_cached_feed_under_its_one_key(self):
		_name, codes = self.make_product("REBUILD", {"M": (80, None)})
		self.use_feed_cache()
		key = MerchantFeed().get_cache_key()
		self.addCleanup(frappe.cache.delete_value, key)
		frappe.cache.delete_value(key)

		def price_in(xml):
			item = next(
				i for i in ElementTree.fromstring(xml).iter("item") if i.findtext(f"{G}id") == codes["M"]
			)
			return item.findtext(f"{G}price")

		def change_price(rate):
			price = frappe.get_doc(
				"Item Price", {"item_code": codes["M"], "price_list": self.sale_price_list}
			)
			price.price_list_rate = rate
			price.save()
			# What a commit does: the bump reaches Redis.
			storefront_cache._flush_pending_commit_bumps()

		class CachedFeed(MerchantFeed):
			def build(self):
				raise AssertionError("The feed should come from Redis")

		first = MerchantFeed().get_xml()
		stamp = frappe.cache.get_value(key, use_local_cache=False)["stamp"]
		change_price(70)
		second = MerchantFeed().get_xml()
		build = frappe.cache.get_value(key, use_local_cache=False)

		self.assertEqual((price_in(first), price_in(second)), (self.money(80), self.money(70)))
		self.assertNotEqual(build["stamp"], stamp)
		self.assertEqual(CachedFeed().get_xml(), second)

		# While another worker holds the rebuild lock, the stale build is served.
		lock = frappe.cache.lock(frappe.cache.make_key(f"{key}:lock"), timeout=60)
		self.assertTrue(lock.acquire(blocking=False))
		self.addCleanup(lock.release)
		change_price(60)
		self.assertEqual(CachedFeed().get_xml(), second)

	def test_cold_cache_under_active_rebuild_lock_returns_503_without_rebuilding(self):
		from commera.discovery import merchant_feed

		self.addCleanup(frappe.clear_document_cache, "Commera Settings", "Commera Settings")
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(setattr, frappe.local, "request", getattr(frappe.local, "request", None))
		frappe.db.set_single_value("Commera Settings", "storefront_published", 1)
		self.make_product("BUSY", {"M": (80, None)})
		self.use_feed_cache()
		set_request(method="GET", path=FEED_PATH)
		key = MerchantFeed().get_cache_key()
		self.addCleanup(frappe.cache.delete_value, key)
		frappe.cache.delete_value(key)

		lock = frappe.cache.lock(frappe.cache.make_key(f"{key}:lock"), timeout=60)
		self.assertTrue(lock.acquire(blocking=False))
		self.addCleanup(lock.release)

		class NoRebuildFeed(MerchantFeed):
			def build(self):
				raise AssertionError("Should not start a duplicate build while lock is held")

		with patch.object(merchant_feed, "REBUILD_WAIT_SECONDS", 0.05):
			with self.assertRaises(Exception) as raised:
				NoRebuildFeed().get_xml()
			self.assertEqual(getattr(raised.exception, "http_status_code", None), 503)

			frappe.set_user("Guest")
			frappe.local.response_headers = frappe._dict()
			response = get_response()
			self.assertEqual(response.status_code, 503)
			self.assertTrue(frappe.local.response_headers.get("Retry-After"))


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
		return offer, json.loads(PRODUCT_FORM.search(html).group(1))["variant_id"]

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
				offer, selected_variant = self.get_landing_page(link, sku)
				# The page is fetched on the test request's host, not the site's.
				self.assertEqual(urlsplit(offer["url"])[2:], urlsplit(link)[2:])
				self.assertEqual(selected_variant, sku)
				paid = item.findtext(f"{G}sale_price") or item.findtext(f"{G}price")
				self.assertEqual(f"{offer['price']} {offer['priceCurrency']}", paid)
				self.assertEqual(
					offer["availability"], SCHEMA_AVAILABILITY[item.findtext(f"{G}availability")]
				)
