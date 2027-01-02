from urllib.parse import quote

import frappe
from frappe import _
from frappe.utils import cstr, flt, get_url, nowdate

from commera.catalog.base_prices import memoize_public_rates
from commera.catalog.grid import get_product_list
from commera.commera.doctype.shop_web_page.shop_web_page import translate_pages
from commera.discovery.markdown_pages.pages import inline_text
from commera.discovery.merchant_feed import FEED_PATH
from commera.discovery.seo import default_store_description, truncate_description
from commera.discovery.sitemap import SEGMENT_CONFIG, get_segment_filters
from commera.localization.formatter import get_fraction_precision
from commera.localization.languages import Language
from commera.localization.market_prices import public_market_prices
from commera.localization.markets import Market, StorefrontMarkets
from commera.localization.urls import url as localized_url
from commera.platform.store_config import get_store_currency
from commera.sdk import catalog
from commera.sdk.shop import get_shop_name
from commera.storefront.cache import CATALOG_READ_DOMAINS, get_or_compute
from commera.storefront.frame import get_shop_details

SETTINGS_DOCTYPE = "Commera Settings"
INDEX_DOMAINS = ("catalog", "shop")
INDEX_CACHE_SECONDS = 5 * 60
FULL_CATALOGUE_LIMIT = 1000
FULL_CATALOGUE_CACHE_SECONDS = 60 * 60
# The list shows ratings, so a published review must rebuild it.
FULL_CATALOGUE_DOMAINS = (*CATALOG_READ_DOMAINS, "reviews")


class LlmsTxt:
	"""The /llms.txt and /llms-full.txt files of the storefront, in the request language and market.
	Built from the same SDK reads as the storefront, so the text matches the pages it links."""

	def __init__(self):
		self.settings = frappe.get_cached_doc(SETTINGS_DOCTYPE)
		self.markets = StorefrontMarkets.load()

	def get_index(self) -> str:
		return get_or_compute(
			"llms_txt",
			cache_key(),
			INDEX_DOMAINS,
			lambda: join_sections(
				self.get_header(),
				self.get_shop_section(),
				self.get_pages_section(),
				self.get_locales_section(),
				self.get_agents_section(),
			),
			ttl=INDEX_CACHE_SECONDS,
		)

	def get_full(self) -> str:
		# Item Price rows start and end on a date, so the prices change at midnight.
		products = get_or_compute(
			"llms_full",
			(*cache_key(), nowdate()),
			FULL_CATALOGUE_DOMAINS,
			self.get_products_section,
			ttl=FULL_CATALOGUE_CACHE_SECONDS,
		)
		return join_sections(self.get_header(), products)

	def get_header(self) -> str:
		details = get_shop_details()
		description = truncate_description(details.description) or default_store_description()
		lines = [f"# {inline_text(get_shop_name(details))}", "", f"> {inline_text(description)}", ""]
		# The merchant's own Markdown, as written.
		notes = cstr(self.settings.llms_txt).strip()
		if notes:
			lines += [notes, ""]
		return "\n".join(lines)

	def get_shop_section(self) -> str:
		lines = [
			f"## {_('Shop')}",
			"",
			link(_("All products"), "/products", _("every published product, with search and filters")),
		]
		for collection in catalog.list_collections(menu_only=False):
			if not collection["seo"]["noindex"]:
				path = SEGMENT_CONFIG["collections"]["build_path"](quote(collection["handle"], safe=""))
				lines.append(link(collection["title"], path, truncate_description(collection["description"])))
		return "\n".join([*lines, ""])

	def get_pages_section(self) -> str:
		config = SEGMENT_CONFIG["pages"]
		pages = frappe.get_all(
			config["doctype"], filters=get_segment_filters(config), fields=["name", "route"]
		)
		titles = [values["title"].value for values in translate_pages(pages, ("title",))]
		lines = sorted(
			link(title, config["build_path"](quote(page.route)))
			for page, title in zip(pages, titles, strict=True)
		)
		if not lines:
			return ""
		return "\n".join([f"## {_('Pages')}", "", *lines, ""])

	def get_locales_section(self) -> str:
		"""Each language of each market. A store with one language and one market has no section."""
		markets = self.markets
		if not markets.secondary and len(markets.primary.languages) < 2:
			return ""
		country_names = get_country_names(markets)
		lines = [
			self.locale_line(market, language, country_names)
			for market in markets.all
			for language in market.languages
		]
		return "\n".join([f"## {_('Languages and markets')}", "", *lines, ""])

	def locale_line(self, market: Market, language: Language, country_names: dict[str, str]) -> str:
		url = get_url(self.markets.prefix(market, language) + "/llms.txt")
		if not self.markets.secondary:
			return f"- [{inline_text(language.endonym)}]({url})"
		label = inline_text(f"{market.title} ({language.endonym})")
		currency = market.currency or get_store_currency()
		if market.is_primary:
			details = _("prices in {0}, for shoppers in every other country").format(currency)
		else:
			countries = ", ".join(country_names.get(code, code.upper()) for code in market.countries)
			details = _("prices in {0}, for shoppers in {1}").format(currency, countries)
		return f"- [{label}]({url}): {inline_text(details)}"

	def get_agents_section(self) -> str:
		lines = [
			f"## {_('For AI agents')}",
			"",
			"- "
			+ _(
				"Product pages carry schema.org Product JSON-LD with the price and availability in the page's currency."
			),
			link(_("Full catalog"), "/llms-full.txt", _("every product with its price and availability")),
			link(
				_("Product feed"),
				FEED_PATH,
				_("Google Merchant Center product data: every size with its price, stock, and GTIN"),
			),
			f"- [{_('Sitemap')}]({get_url('/sitemap.xml')})",
		]
		if self.settings.enable_webmcp:
			lines.append(
				"- " + _("Storefront pages register WebMCP tools that search the catalog and fill the cart.")
			)
		return "\n".join([*lines, ""])

	def get_products_section(self) -> str:
		products, has_more = get_indexable_products(FULL_CATALOGUE_LIMIT)
		lines = [f"## {_('Products')}", "", *(product_line(product) for product in products)]
		if has_more:
			note = _("The store has more products than this list of {0}. The sitemap lists every product.")
			lines += ["", note.format(FULL_CATALOGUE_LIMIT) + f" {get_url('/sitemap.xml')}"]
		return "\n".join([*lines, ""])


def cache_key() -> tuple[str]:
	"""Every link is absolute, so a site served on two hosts caches a file per host."""
	return (get_url().rstrip("/"),)


def join_sections(*sections: str) -> str:
	return "\n".join(section.strip() + "\n" for section in sections if section.strip())


def link(title: str, path: str, description: str | None = None) -> str:
	"""A list item that links `path`, whose own parts the caller has percent-encoded."""
	text = f"- [{inline_text(title)}]({get_url(localized_url(path))})"
	description = inline_text(description)
	return f"{text}: {description}" if description else text


def money(amount: float, currency: str) -> str:
	"""The ISO code and the currency's own minor units, in plain digits: an agent compares markets."""
	precision = get_fraction_precision(currency)
	return f"{currency} {flt(amount, precision):,.{precision}f}"


def product_line(product: dict) -> str:
	details = [product["vendor"]] if product["vendor"] else []
	if product["price"] is None:
		details.append(_("Not sold in this market"))
	else:
		price = money(product["price"], product["currency"])
		if product["compare_at_price"]:
			price = _("{0} (was {1})").format(price, money(product["compare_at_price"], product["currency"]))
		details += [price, _("In stock") if product["available"] else _("Sold out")]
	if product["rating"]["count"]:
		rating = round(product["rating"]["average"], 1)
		if product["rating"]["count"] == 1:
			details.append(_("{0}/5 from 1 review").format(rating))
		else:
			details.append(_("{0}/5 from {1} reviews").format(rating, product["rating"]["count"]))
	path = SEGMENT_CONFIG["products"]["build_path"](quote(product["handle"]))
	return link(product["title"], path, ", ".join(details))


def get_indexable_products(limit: int) -> tuple[list[dict], bool]:
	"""Up to `limit` cards of published products that are not noindex, and whether more exist.
	The names are picked first, so hidden products never cost a page of cards."""
	names = frappe.get_all(
		"Style Attribute Variant",
		filters=get_segment_filters(SEGMENT_CONFIG["products"]),
		order_by="name asc",
		limit=limit + 1,
		pluck="name",
	)
	if not names[:limit]:
		return [], len(names) > limit
	# The list and the cards read the same public market rates.
	with public_market_prices(), memoize_public_rates():
		cards = get_product_list(product_list=names[:limit], page_length=limit)
		return catalog.get_product_cards(cards), len(names) > limit


def get_country_names(markets: StorefrontMarkets) -> dict[str, str]:
	codes = sorted({code for market in markets.secondary for code in market.countries})
	if not codes:
		return {}
	rows = frappe.get_all("Country", filters={"code": ("in", codes)}, fields=["name", "code"])
	return {row.code.lower(): _(row.name) for row in rows}
