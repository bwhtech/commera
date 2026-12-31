"""One Markdown renderer per storefront page type. The SDK is the only data source, so Markdown and
HTML agree. Labels follow the request language, set by localize_request."""

import math
import re
from functools import cached_property

import frappe
from frappe import _
from frappe.core.utils import html2text
from frappe.utils.data import cint, flt

from commera.catalog.option_rules import DEFAULT_SIZE_VALUE
from commera.discovery.markdown_pages.negotiation import MarkdownRoute
from commera.discovery.seo import absolute_url
from commera.localization.formatter import get_money_precision
from commera.sdk import catalog, shop
from commera.themes.commera_standard.pages.products import list as html_listing

FEATURED_LIMIT = 12
# Characters that start inline Markdown or HTML, or end a table cell.
INLINE_SPECIALS = re.compile(r"([\\`*_\[\]<>#~|])")
ENTITY = re.compile(r"&(?=#?\w+;)")
# List items, thematic breaks and setext underlines.
BLOCK_START = re.compile(r"^(\d+[.)](?=\s|$)|[-+=])")


class MarkdownPage:
	def __init__(self, route: MarkdownRoute):
		self.route = route

	@cached_property
	def data(self):
		return shop.get_shop()

	def exists(self) -> bool:
		return self.data is not None

	@property
	def noindex(self) -> bool:
		return bool(self.data and self.data.get("seo", {}).get("noindex"))

	def render(self) -> str | None:
		"""The page as Markdown, or None when it does not exist for shoppers."""
		blocks = self.get_blocks()
		if blocks is None:
			return None
		return "\n\n".join(block for block in blocks if block).strip() + "\n"

	def get_blocks(self) -> list[str] | None:
		raise NotImplementedError


class HomePage(MarkdownPage):
	def get_blocks(self):
		store = self.data
		collections = catalog.list_collections()
		pages = shop.list_pages()
		return [
			f"# {inline_text(store['name'])}",
			inline_text(store["description"]),
			section(_("Collections"), [collection_line(collection) for collection in collections]),
			section(_("Featured products"), [product_line(card) for card in get_featured_products()]),
			section(_("Pages"), [page_line(page) for page in pages]),
			f"[{_('All products')}]({MarkdownRoute('listing').markdown_url()})",
		]


class ProductPage(MarkdownPage):
	@cached_property
	def data(self):
		return catalog.get_product(self.route.handle)

	def exists(self) -> bool:
		# The same rule as catalog.get_product, without the price and stock work.
		return bool(
			frappe.db.exists("Style Attribute Variant", {"route": self.route.handle, "is_published": 1})
		)

	def get_blocks(self):
		product = self.data
		if not product:
			return None
		return [
			f"# {inline_text(product['title'])}",
			bullets(self.get_facts(product)),
			section(_("Other colors"), get_color_links(product)),
			section(_("Variants"), [variants_table(product)]),
			section(_("Description"), [html_to_markdown(product["description_html"])]),
			section(_("Images"), [f"- {absolute_url(image)}" for image in product["images"]]),
		]

	def get_facts(self, product) -> list[tuple[str, str | None]]:
		cheapest = min(
			(variant for variant in product["variants"] if variant["price"] is not None),
			key=lambda variant: variant["price"],
			default=None,
		)
		compare_at = cheapest["compare_at_price"] if cheapest else None
		return [
			(_("Brand"), inline_text(product["vendor"])),
			(_("Color"), inline_text(product["color"])),
			(_("Price"), price_text(product["price"], compare_at, product["currency"])),
			(_("Availability"), availability_text(product["available"])),
			(_("Collection"), collection_link(product["collection"])),
			(_("Rating"), rating_text(product["rating"])),
			(_("Return period"), return_period_text()),
			(_("URL"), self.route.html_url()),
		]


class ProductListPage(MarkdownPage):
	"""/products and /products?category=<handle>, one page of the grid at a time."""

	@cached_property
	def data(self):
		context = html_listing.get_context(frappe._dict())
		if frappe.form_dict.get("category") and not context.collection:
			return None
		return context

	def exists(self) -> bool:
		# Only an unknown collection has no Markdown; every filter and page has one.
		category = frappe.form_dict.get("category")
		return not category or catalog.get_collection(category) is not None

	def get_blocks(self):
		context = self.data
		if context is None:
			return None
		collection, listing = context.collection, context.listing
		page = listing["page"]
		pages = max(math.ceil(listing["total"] / listing["page_size"]), 1)
		products = [product_line(card) for card in listing["products"]]
		return [
			f"# {inline_text(collection['title'] if collection else _('All products'))}",
			inline_text(collection["description"]) if collection else "",
			_("1 product. Page {0} of {1}.").format(page, pages)
			if listing["total"] == 1
			else _("{0} products. Page {1} of {2}.").format(listing["total"], page, pages),
			"\n".join(products) or _("No products on this page."),
			self.get_page_links(page, pages),
		]

	def get_page_links(self, page: int, pages: int) -> str:
		links = []
		if page > 1:
			links.append(f"[{_('Previous page')}]({self.route.markdown_url(page=page - 1)})")
		if page < pages:
			links.append(f"[{_('Next page')}]({self.route.markdown_url(page=page + 1)})")
		return " · ".join(links)


class ContentPage(MarkdownPage):
	@cached_property
	def data(self):
		return shop.get_page(self.route.handle)

	def get_blocks(self):
		page = self.data
		if not page:
			return None
		return [f"# {inline_text(page['title'])}", html_to_markdown(page["body_html"])]


PAGES = {"home": HomePage, "product": ProductPage, "listing": ProductListPage, "page": ContentPage}


def get_featured_products() -> list:
	"""The home page's best picks, else the first products of the grid."""
	picks = [row.item_variant for row in frappe.get_cached_doc("Landing Page Settings").best_picks]
	featured = catalog.get_product_cards_for(picks, limit=FEATURED_LIMIT) if picks else []
	return featured or catalog.get_product_cards_for(limit=FEATURED_LIMIT)


def get_color_links(product) -> list[str]:
	values = [value for option in product["options"] for value in option["values"] if "handle" in value]
	return [
		f"- [{inline_text(value['name'])}]({MarkdownRoute('product', value['handle']).markdown_url()})"
		for value in values
		if not value.get("selected")
	]


def variants_table(product) -> str:
	headers = (_("SKU"), _("Size"), _("Price"), _("Available"))
	rows = [
		(
			variant["id"],
			"" if variant["size"] == DEFAULT_SIZE_VALUE else variant["title"],
			price_text(variant["price"], variant["compare_at_price"], product["currency"]),
			_("Yes") if variant["available"] else _("No"),
		)
		for variant in product["variants"]
	]
	delimiter = "|" + " --- |" * len(headers)
	return "\n".join([table_row(headers), delimiter, *(table_row(row) for row in rows)])


def table_row(cells) -> str:
	return "| " + " | ".join(inline_text(cell) for cell in cells) + " |"


def product_line(card) -> str:
	link = MarkdownRoute("product", card["handle"]).markdown_url()
	price = price_text(card["price"], card["compare_at_price"], card["currency"])
	return f"- [{inline_text(card['title'])}]({link}): {price}. {availability_text(card['available'])}."


def collection_line(collection) -> str:
	link = MarkdownRoute("listing").markdown_url(category=collection["handle"], page=None)
	description = f": {inline_text(collection['description'])}" if collection["description"] else ""
	return f"- [{inline_text(collection['title'])}]({link}){description}"


def page_line(page) -> str:
	return f"- [{inline_text(page['title'])}]({MarkdownRoute('page', page['handle']).markdown_url()})"


def collection_link(collection: dict | None) -> str | None:
	if not collection:
		return None
	link = MarkdownRoute("listing").markdown_url(category=collection["handle"], page=None)
	return f"[{inline_text(collection['title'])}]({link})"


def price_text(price: float | None, compare_at: float | None, currency: str) -> str:
	if price is None:
		return _("Not sold in this market")
	if compare_at:
		return _("{0} (was {1})").format(money(price, currency), money(compare_at, currency))
	return money(price, currency)


def money(amount: float, currency: str) -> str:
	"""Plain digits and the ISO code, the same in every language, so an agent can parse it."""
	precision = get_money_precision(currency)
	return f"{flt(amount, precision):.{precision}f} {currency}"


def availability_text(available: bool) -> str:
	return _("In stock") if available else _("Sold out")


def rating_text(rating: dict) -> str | None:
	if not rating["count"]:
		return None
	if rating["count"] == 1:
		return _("{0}/5 from 1 review").format(f"{rating['average']:.1f}")
	return _("{0}/5 from {1} reviews").format(f"{rating['average']:.1f}", rating["count"])


def return_period_text() -> str | None:
	days = cint(frappe.get_cached_doc("Commera Settings").return_period)
	if not days:
		return None
	return _("1 day") if days == 1 else _("{0} days").format(days)


def section(heading: str, lines: list[str]) -> str:
	body = "\n".join(line for line in lines if line)
	return f"## {inline_text(heading)}\n\n{body}" if body else ""


def bullets(facts: list[tuple[str, str | None]]) -> str:
	return "\n".join(f"- {label}: {value}" for label, value in facts if value)


def html_to_markdown(html: str | None) -> str:
	return html2text(html or "", wrap=False).strip()


def inline_text(text: str | None) -> str:
	"""Plain text on one line, safe in a heading, link label, table cell or at a line start.
	Rich HTML uses html_to_markdown instead."""
	text = INLINE_SPECIALS.sub(r"\\\1", " ".join((text or "").split()))
	text = ENTITY.sub(r"\\&", text)
	return BLOCK_START.sub(lambda match: match[0][:-1] + "\\" + match[0][-1], text)
