import frappe
from frappe import _
from frappe.utils import cstr, flt, get_url

from commera.base_prices import memoize_public_rates
from commera.localization.formatter import get_fraction_precision
from commera.localization.markets import StorefrontMarkets
from commera.localization.urls import url as localized_url
from commera.sdk import catalog, shop
from commera.seo import default_store_description, truncate_description
from commera.storefront_cache import CATALOG_READ_DOMAINS, get_or_compute
from commera.utils import get_product_list
from commera.www.sitemap_segment import SEGMENT_CONFIG, get_segment_filters

SETTINGS_DOCTYPE = "Commera Settings"
FULL_CATALOGUE_LIMIT = 1000
FULL_CATALOGUE_CACHE_SECONDS = 60 * 60
# The list shows ratings, so a published review must rebuild it.
FULL_CATALOGUE_DOMAINS = (*CATALOG_READ_DOMAINS, "reviews")


class LlmsTxt:
	"""The /llms.txt and /llms-full.txt files of the storefront, in the request language and market.
	Built from the same SDK reads as the storefront, so the text matches the pages it links."""

	def __init__(self):
		self.shop = shop.get_shop()
		self.markets = StorefrontMarkets.load()

	def get_index(self) -> str:
		return join_sections(
			self.get_header(),
			self.get_shop_section(),
			self.get_pages_section(),
			self.get_locales_section(),
			self.get_agents_section(),
		)

	def get_full(self) -> str:
		products = get_or_compute(
			"llms_full",
			(),
			FULL_CATALOGUE_DOMAINS,
			self.get_products_section,
			ttl=FULL_CATALOGUE_CACHE_SECONDS,
		)
		return join_sections(self.get_header(), products)

	def get_header(self) -> str:
		description = truncate_description(self.shop["description"]) or default_store_description()
		lines = [f"# {self.shop['name']}", "", f"> {description}", ""]
		notes = cstr(frappe.db.get_single_value(SETTINGS_DOCTYPE, "llms_txt")).strip()
		if notes:
			lines += [notes, ""]
		return "\n".join(lines)

	def get_shop_section(self) -> str:
		lines = [
			"## Shop",
			"",
			link(_("All products"), "/products", _("every published product, with search and filters")),
		]
		for collection in catalog.list_collections():
			if not collection["seo"]["noindex"]:
				path = SEGMENT_CONFIG["collections"]["build_path"](collection["handle"])
				lines.append(link(collection["title"], path, truncate_description(collection["description"])))
		return "\n".join([*lines, ""])

	def get_pages_section(self) -> str:
		hidden = set(frappe.get_all("Shop Web Page", filters={"noindex": 1}, pluck="route"))
		pages = [page for page in shop.list_pages() if page["handle"] not in hidden]
		if not pages:
			return ""
		lines = [link(page["title"], SEGMENT_CONFIG["pages"]["build_path"](page["handle"])) for page in pages]
		return "\n".join(["## Pages", "", *lines, ""])

	def get_locales_section(self) -> str:
		languages = self.markets.languages
		lines = []
		if len(languages.published) > 1:
			lines += [
				f"- [{language.endonym}]({get_url(languages.prefix(language) + '/llms.txt')})"
				for language in languages.published
			]
		country_names = get_country_names(self.markets)
		for market in self.markets.secondary:
			prefix = self.markets.prefix(market, market.default_language)
			countries = ", ".join(country_names.get(code, code.upper()) for code in market.countries)
			lines.append(
				f"- [{market.title}]({get_url(prefix + '/llms.txt')}): "
				+ _("prices in {0}, for shoppers in {1}").format(
					market.currency or self.shop["currency"], countries
				)
			)
		if not lines:
			return ""
		return "\n".join(["## Languages and markets", "", *lines, ""])

	def get_agents_section(self) -> str:
		lines = [
			"## For AI agents",
			"",
			"- "
			+ _(
				"Product pages carry schema.org Product JSON-LD with the price and availability in the page's currency."
			),
			link(_("Full catalogue"), "/llms-full.txt", _("every product with its price and availability")),
			f"- [{_('Sitemap')}]({get_url('/sitemap.xml')})",
		]
		if frappe.db.get_single_value(SETTINGS_DOCTYPE, "enable_webmcp"):
			lines.append(
				"- "
				+ _("Storefront pages register WebMCP tools that search the catalogue and fill the cart.")
			)
		return "\n".join([*lines, ""])

	def get_products_section(self) -> str:
		products, has_more = get_indexable_products(FULL_CATALOGUE_LIMIT)
		lines = ["## Products", "", *(product_line(product) for product in products)]
		if has_more:
			note = _("The store has more products than this list of {0}. The sitemap lists every product.")
			lines += ["", note.format(FULL_CATALOGUE_LIMIT) + f" {get_url('/sitemap.xml')}"]
		return "\n".join([*lines, ""])


def join_sections(*sections: str) -> str:
	return "\n".join(section.strip() + "\n" for section in sections if section.strip())


def link(title: str, path: str, description: str | None = None) -> str:
	title = cstr(title).replace("[", "\\[").replace("]", "\\]")
	text = f"- [{title}]({get_url(localized_url(path))})"
	return f"{text}: {description}" if description else text


def money(amount: float, currency: str) -> str:
	"""The ISO code and the currency's own minor units, in plain digits: an agent compares markets."""
	precision = get_fraction_precision(currency)
	return f"{currency} {flt(amount, precision):,.{precision}f}"


def product_line(product: dict) -> str:
	details = [product["vendor"]] if product["vendor"] else []
	if product["price"] is not None:
		price = money(product["price"], product["currency"])
		if product["compare_at_price"]:
			price += " " + _("(was {0})").format(money(product["compare_at_price"], product["currency"]))
		details.append(price)
	details.append(_("In stock") if product["available"] else _("Sold out"))
	if product["rating"]["count"]:
		details.append(
			_("rated {0}/5 from {1} reviews").format(
				round(product["rating"]["average"], 1), product["rating"]["count"]
			)
		)
	return link(product["title"], f"/products/{product['handle']}", ", ".join(details))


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
	with memoize_public_rates():
		cards = get_product_list(product_list=names[:limit], page_length=limit)
		return catalog.get_product_cards(cards), len(names) > limit


def get_country_names(markets: StorefrontMarkets) -> dict[str, str]:
	codes = sorted({code for market in markets.secondary for code in market.countries})
	if not codes:
		return {}
	rows = frappe.get_all("Country", filters={"code": ("in", codes)}, fields=["name", "code"])
	return {row.code.lower(): _(row.name) for row in rows}
