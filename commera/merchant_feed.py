import hashlib
import re
import zlib
from html import unescape
from io import StringIO
from urllib.parse import urlencode
from xml.etree import ElementTree

import frappe
from frappe.utils import create_batch, cstr, get_url, nowdate, strip_html_tags

from commera.api.admin.catalog import DEFAULT_SIZE_VALUE
from commera.localization import get_localization
from commera.localization.market_prices import MarketPrices
from commera.localization.urls import url as localized_url
from commera.plugin_events import get_ecommerce_warehouse
from commera.sdk import catalog
from commera.search.record_builder import sizes_for_variants
from commera.seo import (
	absolute_url,
	default_store_description,
	get_gtins,
	get_store_description,
	get_store_name,
	truncate_description,
)
from commera.storefront_cache import CATALOG_READ_DOMAINS, get_epoch_cached
from commera.swatches import COLOUR_ATTRIBUTE, DUPLICATE_COLOUR_ATTRIBUTE
from commera.utils import IN_CLAUSE_CHUNK_SIZE, get_available_stocks
from commera.www.sitemap_segment import SEGMENT_CONFIG, get_segment_filters

FEED_PATH = "/feeds/google-merchant.xml"
GOOGLE_NAMESPACE = "http://base.google.com/ns/1.0"
BATCH_SIZE = IN_CLAUSE_CHUNK_SIZE // 2
FEED_CACHE_SECONDS = 60 * 60
MAX_ADDITIONAL_IMAGES = 10
MAX_TITLE_LENGTH = 150
MAX_DESCRIPTION_LENGTH = 5000
# XML 1.0 has no form for these: one in a product text would make the whole feed unreadable.
INVALID_XML_CHARACTERS = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")
PRODUCT_FIELDS = [
	"name",
	"route",
	"configurator",
	"item_style",
	"item_group",
	"attribute_value",
	"display_name",
]

ElementTree.register_namespace("g", GOOGLE_NAMESPACE)


class MerchantFeed:
	"""The Google Merchant Center feed of the request's market and language: one item per size for sale.
	Prices, stock and text come from the same SDK reads as the product page."""

	def __init__(self):
		self.prices = MarketPrices.current()
		self.warehouse = get_ecommerce_warehouse()
		self.product_types = {}

	def get_xml(self) -> str:
		locale = get_localization()
		# Compressed: a large catalogue's feed is tens of megabytes of XML per locale in Redis.
		compressed = get_epoch_cached(
			"google_merchant_feed_v4",
			(
				get_url(),
				locale.language.code,
				self.prices.handle,
				locale.country,
				self.prices.cache_key,
				nowdate(),
			),
			CATALOG_READ_DOMAINS,
			lambda: zlib.compress(self.build().encode()),
			ttl=FEED_CACHE_SECONDS,
		)
		return zlib.decompress(compressed).decode()

	def build(self) -> str:
		with StringIO() as output:
			for fragment in self.iter_xml():
				output.write(fragment)
			return output.getvalue()

	def iter_xml(self):
		# Serialize and release each item instead of retaining a tree for the whole catalogue.
		yield f'<?xml version="1.0" encoding="UTF-8"?>\n<rss version="2.0" xmlns:g="{GOOGLE_NAMESPACE}"><channel>'
		channel = ElementTree.Element("channel")
		add(channel, "title", get_store_name())
		add(channel, "link", get_url(localized_url("/")))
		add(
			channel,
			"description",
			truncate_description(get_store_description()) or default_store_description(),
		)
		add(channel, "language", get_localization().language.code)
		for element in channel:
			yield ElementTree.tostring(element, encoding="unicode")
		for products in iterate_product_batches():
			batch = ProductBatch(products, self.prices, self.warehouse)
			for product in batch.products:
				for item in self.get_items(batch, product):
					yield ElementTree.tostring(item, encoding="unicode")
		yield "</channel></rss>"

	def get_items(self, batch: "ProductBatch", product):
		if not batch.images.get(product.name):
			return
		for size in batch.sizes.get(product.name, []):
			variant = batch.get_variant(size)
			if variant["price"] is not None and round(variant["price"], 2) > 0:
				yield self.get_item(batch, product, size, variant)

	def get_item(self, batch: "ProductBatch", product, size: dict, variant: dict) -> ElementTree.Element:
		item_code = size["item_code"]
		content = batch.content[product.name]
		brand = batch.items[product.item_style].brand
		gtin = batch.gtins.get(item_code)
		mpn = batch.items[item_code].default_manufacturer_part_no
		title = content["display_name"] or batch.items[product.item_style].item_name

		item = ElementTree.Element("item")
		add_google(item, "id", merchant_id(item_code))
		add_google(item, "item_group_id", merchant_id(product.configurator))
		add_google(item, "item_group_title", batch.items[product.item_style].item_name[:MAX_TITLE_LENGTH])
		add(item, "title", title[:MAX_TITLE_LENGTH])
		add(item, "description", plain_text(content["description"])[:MAX_DESCRIPTION_LENGTH] or title)
		size_count = len(batch.sizes[product.name])
		add(item, "link", get_product_link(product.route, size["size"], size_count))
		images = batch.images[product.name]
		add_google(item, "image_link", images[0])
		for image in images[1 : MAX_ADDITIONAL_IMAGES + 1]:
			add_google(item, "additional_image_link", image)
		add_google(item, "availability", "in_stock" if variant["available"] else "out_of_stock")
		self.add_prices(item, variant)
		add_google(item, "brand", brand)
		add_google(item, "gtin", gtin)
		add_google(item, "mpn", mpn)
		if not gtin and not (brand and mpn):
			add_google(item, "identifier_exists", "no")
		add_google(item, "condition", "new")
		if batch.has_colour_axis(product):
			color = catalog.get_option_color(product.attribute_value)
			add_google(item, "color", color)
			add_variant_option(item, "color", color)
		# The rule catalog.get_options shows the size selector by.
		if size_count > 1 or size["size"] != DEFAULT_SIZE_VALUE:
			add_google(item, "size", variant["title"])
			add_variant_option(item, "size", variant["title"])
		add_google(item, "product_type", self.get_product_type(product.item_group))
		return item

	def add_prices(self, item: ElementTree.Element, variant: dict):
		# Google reads g:price as the regular price and g:sale_price as the price paid.
		if variant["compare_at_price"]:
			add_google(item, "price", self.money(variant["compare_at_price"]))
			add_google(item, "sale_price", self.money(variant["price"]))
		else:
			add_google(item, "price", self.money(variant["price"]))

	def money(self, amount: float) -> str:
		return f"{amount:.2f} {self.prices.currency}"

	def get_product_type(self, item_group: str | None) -> str | None:
		if item_group not in self.product_types:
			collection = catalog.get_product_collection(item_group)
			self.product_types[item_group] = collection["title"] if collection else None
		return self.product_types[item_group]


class ProductBatch:
	"""The rows the feed reads for a batch of products, with one query per table."""

	def __init__(self, products: list, prices: MarketPrices, warehouse: str | None):
		names = [product.name for product in products]
		self.prices = prices
		self.sizes = sizes_for_variants(names)
		item_codes = [size["item_code"] for sizes in self.sizes.values() for size in sizes]
		self.sale_rates, self.compare_at_rates = prices.get_base_rates(item_codes)
		self.stock = get_available_stocks(item_codes, warehouse)
		self.gtins = get_gtins(item_codes)
		self.items = get_item_rows({product.item_style for product in products} | set(item_codes))
		self.products = [product for product in products if product.item_style in self.items]
		self.images = get_images(names)
		self.content = self.get_content(self.products)
		self.axes = get_option_axes({product.configurator for product in self.products})

	def has_colour_axis(self, product) -> bool:
		"""Only a colour axis is a g:color; Google has no attribute for other axes such as material."""
		return self.axes.get(product.configurator) in (COLOUR_ATTRIBUTE, DUPLICATE_COLOUR_ATTRIBUTE)

	def get_variant(self, size: dict) -> dict:
		item_code = size["item_code"]
		return catalog.get_variant(
			self.prices,
			{**size, "stock_detail": self.stock.get(item_code, {})},
			self.sale_rates.get(item_code),
			self.compare_at_rates.get(item_code),
			None,
		)

	def get_content(self, products: list) -> dict[str, dict]:
		# The product page shows its Item's description, translated as the product's own field.
		sources = [
			{**product, "description": self.items[product.item_style].description} for product in products
		]
		translated = catalog.translate_products(sources, ("display_name", "description"))
		return {product.name: content for product, content in zip(products, translated, strict=True)}


def iterate_product_batches():
	"""Published, indexable products in name order, BATCH_SIZE at a time: the sitemap's own filters."""
	config = SEGMENT_CONFIG["products"]
	last_name = ""
	while True:
		products = frappe.get_all(
			config["doctype"],
			filters={**get_segment_filters(config), "name": (">", last_name)},
			fields=PRODUCT_FIELDS,
			order_by="name asc",
			limit=BATCH_SIZE,
		)
		if not products:
			return
		yield products
		last_name = products[-1].name


def get_item_rows(item_codes: set[str]) -> dict:
	rows = {}
	for chunk in create_batch(list(item_codes), IN_CLAUSE_CHUNK_SIZE):
		for row in frappe.get_all(
			"Item",
			filters={"name": ("in", chunk)},
			fields=["name", "item_name", "brand", "description", "default_manufacturer_part_no"],
		):
			rows[row.name] = row
	return rows


def get_option_axes(configurators: set[str | None]) -> dict[str, str]:
	"""The Item Attribute each configurator's products differ by, such as Color."""
	if not (names := [name for name in configurators if name]):
		return {}
	rows = frappe.get_all(
		"Style Attribute Configurator",
		filters={"name": ("in", names)},
		fields=["name", "item_attribute"],
		as_list=True,
	)
	return dict(rows)


def get_images(names: list[str]) -> dict[str, list[str]]:
	images = {}
	for row in frappe.get_all(
		"Website Slideshow Item",
		filters={"parent": ("in", names), "parenttype": "Style Attribute Variant", "image": ("is", "set")},
		fields=["parent", "image"],
		order_by="parent asc, idx asc",
	):
		images.setdefault(row.parent, []).append(absolute_url(row.image))
	return images


def get_product_link(route: str, size: str, size_count: int) -> str:
	"""The product page with the size picked, as its size selector links it. One size needs no pick."""
	path = SEGMENT_CONFIG["products"]["build_path"](route)
	if size_count > 1:
		path += "?" + urlencode({"size": size})
	return absolute_url(localized_url(path))


def merchant_id(code: str) -> str:
	"""Keep short SKUs, and reserve a disjoint hashed form for codes longer than Google's limit."""
	if len(code) <= 50 and not code.startswith("h-"):
		return code
	prefix = re.sub(r"[^A-Za-z0-9_-]", "_", code)[:15]
	return f"h-{prefix}-{hashlib.blake2b(code.encode(), digest_size=16).hexdigest()}"


def plain_text(html: str | None) -> str:
	return " ".join(unescape(strip_html_tags(cstr(html))).split())


def add(parent: ElementTree.Element, tag: str, text: str | None):
	if text:
		ElementTree.SubElement(parent, tag).text = INVALID_XML_CHARACTERS.sub("", cstr(text))


def add_google(parent: ElementTree.Element, tag: str, text: str | None):
	add(parent, f"{{{GOOGLE_NAMESPACE}}}{tag}", text)


def add_variant_option(parent: ElementTree.Element, name: str, value: str | None):
	if value:
		option = ElementTree.SubElement(parent, f"{{{GOOGLE_NAMESPACE}}}variant_option")
		add_google(option, "name", name)
		add_google(option, "value", value[:250])
