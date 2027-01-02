import hashlib
import json
import re
import zlib
from collections import Counter
from contextlib import suppress
from html import unescape
from io import StringIO
from urllib.parse import urlencode, urlsplit
from xml.etree import ElementTree

import frappe
from frappe.utils import create_batch, cstr, flt, get_url, nowdate
from redis.exceptions import LockError

from commera.catalog.collection_products import get_first_collections
from commera.catalog.option_rules import DEFAULT_OPTION_ATTRIBUTE, DEFAULT_SIZE_VALUE
from commera.catalog.stock import get_available_stocks
from commera.discovery import product_schema
from commera.discovery.seo import (
	absolute_url,
	default_store_description,
	get_gtins,
	get_store_description,
	get_store_name,
	truncate_description,
)
from commera.discovery.sitemap import SEGMENT_CONFIG, get_segment_filters
from commera.localization import get_localization
from commera.localization.formatter import get_fraction_precision
from commera.localization.market_prices import MarketPrices
from commera.localization.urls import url as localized_url
from commera.platform.store_config import IN_CLAUSE_CHUNK_SIZE, get_ecommerce_warehouse
from commera.sdk import catalog
from commera.search.record_builder import sizes_for_variants
from commera.storefront.cache import epoch_stamp, is_cache_enabled, is_domain_dirty

FEED_PATH = "/feeds/google-merchant.xml"
GOOGLE_NAMESPACE = "http://base.google.com/ns/1.0"
BATCH_SIZE = IN_CLAUSE_CHUNK_SIZE // 2
# The feed's prices are the price lists' rates: no discount changes them.
FEED_DOMAINS = ("catalog", "prices", "stock", "shop")
FEED_CACHE_SECONDS = 60 * 60
REBUILD_LOCK_SECONDS = 10 * 60
REBUILD_WAIT_SECONDS = 10
FEED_RETRY_AFTER_SECONDS = 30
MAX_ADDITIONAL_IMAGES = 10
MAX_TITLE_LENGTH = 150
MAX_DESCRIPTION_LENGTH = 5000
MAX_OPTION_VALUE_LENGTH = 250
HTML_TAG = re.compile(r"<[^>]*>")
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


class FeedBusy(Exception):
	"""Another worker is building this feed and no cached copy exists yet."""

	http_status_code = 503


class MerchantFeed:
	"""The Google Merchant Center feed of the request's market and language: one item per size for sale.
	Prices, stock and text come from the same SDK reads as the product page."""

	def __init__(self, prices: MarketPrices | None = None):
		self.prices = prices or MarketPrices.of(get_localization().market)
		self.precision = get_fraction_precision(self.prices.currency)
		self.warehouse = get_ecommerce_warehouse()

	def get_xml(self) -> str:
		"""The latest build, kept under one key per locale, so a rebuild replaces the build before it.
		While one worker rebuilds, the others serve the stale build."""
		if not is_cache_enabled() or is_domain_dirty(FEED_DOMAINS):
			return self.build()
		key = self.get_cache_key()
		stamp = (epoch_stamp(FEED_DOMAINS), nowdate())
		cached = read_build(key)
		if cached and cached["stamp"] == stamp:
			return zlib.decompress(cached["xml"]).decode()
		lock = frappe.cache.lock(frappe.cache.make_key(f"{key}:lock"), timeout=REBUILD_LOCK_SECONDS)
		# With a stale build to serve, do not wait for the worker that rebuilds.
		if not lock.acquire(blocking=not cached, blocking_timeout=REBUILD_WAIT_SECONDS):
			if cached:
				return zlib.decompress(cached["xml"]).decode()
			if latest := read_build(key):
				return zlib.decompress(latest["xml"]).decode()
			raise FeedBusy
		try:
			if not cached and (latest := read_build(key)) and latest["stamp"] == stamp:
				return zlib.decompress(latest["xml"]).decode()
			xml = self.build()
			build = {"stamp": stamp, "xml": zlib.compress(xml.encode())}
			frappe.cache.set_value(key, build, expires_in_sec=FEED_CACHE_SECONDS)
			return xml
		finally:
			with suppress(LockError):
				lock.release()

	def get_cache_key(self) -> str:
		locale = get_localization()
		parts = [get_url(), locale.language.code, self.prices.handle, locale.country, self.prices.cache_key]
		digest = hashlib.blake2b(json.dumps(parts).encode(), digest_size=16).hexdigest()
		return f"commera:google_merchant_feed:{digest}"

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
				yield from self.iter_product_xml(batch, product)
		yield "</channel></rss>"

	def iter_product_xml(self, batch: "ProductBatch", product):
		# One bad product must not take the whole catalogue out of Google Shopping.
		try:
			for item in self.get_items(batch, product):
				yield ElementTree.tostring(item, encoding="unicode")
		except Exception:
			frappe.logger("commera.discovery.merchant_feed").exception(
				"Left %s out of the merchant feed", product.name
			)

	def get_items(self, batch: "ProductBatch", product):
		if not batch.images.get(product.name):
			return
		for size in batch.sizes.get(product.name, []):
			if size["item_code"] not in batch.items:
				continue
			variant = batch.get_variant(size)
			if flt(variant["price"], self.precision) > 0:
				yield self.get_item(batch, product, size, variant)

	def get_item(self, batch: "ProductBatch", product, size: dict, variant: dict) -> ElementTree.Element:
		item_code = size["item_code"]
		content = batch.content[product.name]
		brand = batch.items[product.item_style].brand
		gtin = batch.gtins.get(item_code)
		mpn = batch.items[item_code].default_manufacturer_part_no
		style_name = cstr(batch.items[product.item_style].item_name)
		title = content["display_name"] or style_name
		size_count = len(batch.sizes[product.name])
		is_variant = batch.is_variant(product, size_count)

		item = ElementTree.Element("item")
		add_google(item, "id", merchant_id(item_code))
		if is_variant:
			add_google(item, "item_group_id", merchant_id(product.configurator))
			# The Item name has no Content Translation: a Frappe Translation, as for option names.
			add_google(item, "item_group_title", catalog.translate_term(style_name)[:MAX_TITLE_LENGTH])
		add(item, "title", title[:MAX_TITLE_LENGTH])
		add(item, "description", plain_text(content["description"])[:MAX_DESCRIPTION_LENGTH] or title)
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
		# The rule catalog.get_options shows the size selector by.
		shows_size = size_count > 1 or size["size"] != DEFAULT_SIZE_VALUE
		add_options(
			item,
			batch.axes.get(product.configurator),
			catalog.get_option_color(product.attribute_value),
			variant["title"] if shows_size else None,
			is_variant,
		)
		add_google(item, "product_type", batch.get_product_type(product.configurator))
		return item

	def add_prices(self, item: ElementTree.Element, variant: dict):
		# Google reads g:price as the regular price and g:sale_price as the price paid.
		price = flt(variant["price"], self.precision)
		compare_at = flt(variant["compare_at_price"], self.precision)
		if compare_at > price:
			add_google(item, "price", self.money(compare_at))
			add_google(item, "sale_price", self.money(price))
		else:
			add_google(item, "price", self.money(price))

	def money(self, amount: float) -> str:
		return f"{amount:.{self.precision}f} {self.prices.currency}"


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
		configurators = {product.configurator for product in self.products}
		self.axes = get_option_axes(configurators)
		self.group_counts = count_group_products(configurators)
		self.collections = get_first_collections(configurators)

	def get_product_type(self, configurator: str | None) -> str | None:
		collection = self.collections.get(configurator)
		return collection["title"] if collection else None

	def is_variant(self, product, size_count: int) -> bool:
		"""A variant has another product in its group, such as another colour, or another size."""
		return bool(product.configurator) and (self.group_counts[product.configurator] > 1 or size_count > 1)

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
			{**product, "description": cstr(self.items[product.item_style].description)}
			for product in products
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
		if products:
			yield products
		if len(products) < BATCH_SIZE:
			return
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


def count_group_products(configurators: set[str | None]) -> Counter:
	"""The feed's products of each configurator, by the sitemap's filters."""
	if not (names := [name for name in configurators if name]):
		return Counter()
	config = SEGMENT_CONFIG["products"]
	return Counter(
		frappe.get_all(
			config["doctype"],
			filters={**get_segment_filters(config), "configurator": ("in", names)},
			pluck="configurator",
		)
	)


def get_images(names: list[str]) -> dict[str, list[str]]:
	images = {}
	for row in frappe.get_all(
		"Website Slideshow Item",
		filters={"parent": ("in", names), "parenttype": "Style Attribute Variant", "image": ("is", "set")},
		fields=["parent", "image"],
		order_by="parent asc, idx asc",
	):
		if is_feed_image(image := cstr(row.image).strip()):
			images.setdefault(row.parent, []).append(absolute_url(image))
	return images


def is_feed_image(image: str) -> bool:
	"""Google fetches images without a login, and takes no SVG."""
	path = urlsplit(image).path
	return bool(path) and not path.startswith("/private/files/") and not path.lower().endswith(".svg")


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


def read_build(key: str) -> dict | None:
	return frappe.cache.get_value(key, use_local_cache=False)


def plain_text(html: str | None) -> str:
	"""A space for each tag, so paragraphs do not run together, and no character XML cannot hold."""
	text = unescape(HTML_TAG.sub(" ", cstr(html)))
	return " ".join(INVALID_XML_CHARACTERS.sub("", text).split())


def add(parent: ElementTree.Element, tag: str, text: str | None):
	if (text := INVALID_XML_CHARACTERS.sub("", cstr(text))).strip():
		ElementTree.SubElement(parent, tag).text = text


def add_google(parent: ElementTree.Element, tag: str, text: str | None):
	add(parent, f"{{{GOOGLE_NAMESPACE}}}{tag}", text)


def add_options(
	item: ElementTree.Element, axis: str | None, value: str | None, size: str | None, is_variant: bool
):
	"""g:color and g:size, and a g:variant_option for each axis a variant differs by."""
	is_colour = product_schema.is_colour_attribute(axis)
	if is_colour:
		add_google(item, "color", value)
	add_google(item, "size", size)
	if not is_variant:
		return
	if is_colour:
		add_variant_option(item, "color", value)
	elif axis and axis != DEFAULT_OPTION_ATTRIBUTE:
		add_variant_option(item, catalog.translate_term(axis), value)
	add_variant_option(item, "size", size)


def add_variant_option(parent: ElementTree.Element, name: str, value: str | None):
	if value:
		option = ElementTree.SubElement(parent, f"{{{GOOGLE_NAMESPACE}}}variant_option")
		add_google(option, "name", name)
		add_google(option, "value", value[:MAX_OPTION_VALUE_LENGTH])
