"""One Markdown renderer per storefront page type. The SDK is the only data source, so Markdown and
HTML agree. Labels follow the request language, set by localize_request."""

import math

import frappe
from frappe import _
from frappe.core.utils import html2text
from frappe.utils.data import cint, flt

from commera.api.admin.catalog import DEFAULT_SIZE_VALUE
from commera.localization.formatter import get_money_precision
from commera.markdown_pages.negotiation import MarkdownRoute
from commera.sdk import catalog, shop
from commera.seo import absolute_url

FEATURED_LIMIT = 12


class MarkdownPage:
	def __init__(self, route: MarkdownRoute):
		self.route = route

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
		store = shop.get_shop()
		collections = catalog.list_collections()
		pages = shop.list_pages()
		return [
			f"# {store['name']}",
			store["description"],
			section(_("Collections"), [collection_line(collection) for collection in collections]),
			section(_("Featured products"), [product_line(card) for card in get_featured_products()]),
			section(_("Pages"), [page_line(page) for page in pages]),
			f"[{_('All products')}]({MarkdownRoute('listing').markdown_url()})",
		]


class ProductPage(MarkdownPage):
	def get_blocks(self):
		product = catalog.get_product(self.route.handle)
		if not product:
			return None
		return [
			f"# {product['title']}",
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
			(_("Brand"), product["vendor"]),
			(_("Color"), product["color"]),
			(_("Price"), price_text(product["price"], compare_at, product["currency"])),
			(_("Availability"), availability_text(product["available"])),
			(_("Collection"), collection_link(product["collection"])),
			(_("Rating"), rating_text(product["rating"])),
			(_("Return period"), return_period_text()),
			(_("URL"), self.route.html_url()),
		]


class ProductListPage(MarkdownPage):
	"""/products and /products?category=<handle>, one page of the grid at a time."""

	PAGE_SIZE = 24

	def get_blocks(self):
		handle = frappe.form_dict.get("category") or None
		collection = catalog.get_collection(handle) if handle else None
		if handle and not collection:
			return None
		page = max(cint(frappe.form_dict.get("page")), 1)
		try:
			listing = catalog.list_products(collection=handle, page=page, page_size=self.PAGE_SIZE)
		except frappe.DoesNotExistError:
			return None
		pages = max(math.ceil(listing["total"] / listing["page_size"]), 1)
		products = [product_line(card) for card in listing["products"]]
		return [
			f"# {collection['title'] if collection else _('All products')}",
			collection["description"] if collection else "",
			_("{0} products. Page {1} of {2}.").format(listing["total"], page, pages),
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
	def get_blocks(self):
		page = shop.get_page(self.route.handle)
		if not page:
			return None
		return [f"# {page['title']}", html_to_markdown(page["body_html"])]


PAGES = {"home": HomePage, "product": ProductPage, "listing": ProductListPage, "page": ContentPage}


def get_featured_products() -> list:
	"""The home page's best picks, else the first products of the grid."""
	picks = [row.item_variant for row in frappe.get_cached_doc("Landing Page Settings").best_picks]
	featured = catalog.get_product_cards_for(picks, limit=FEATURED_LIMIT) if picks else []
	return featured or catalog.get_product_cards_for(limit=FEATURED_LIMIT)


def get_color_links(product) -> list[str]:
	values = [value for option in product["options"] for value in option["values"] if "handle" in value]
	return [
		f"- [{link_text(value['name'])}]({MarkdownRoute('product', value['handle']).markdown_url()})"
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
	lines = [headers, ("---",) * len(headers), *rows]
	return "\n".join("| " + " | ".join(cell(value) for value in line) + " |" for line in lines)


def product_line(card) -> str:
	link = MarkdownRoute("product", card["handle"]).markdown_url()
	price = price_text(card["price"], card["compare_at_price"], card["currency"])
	return f"- [{link_text(card['title'])}]({link}): {price}. {availability_text(card['available'])}."


def collection_line(collection) -> str:
	link = MarkdownRoute("listing").markdown_url(category=collection["handle"], page=None)
	description = f": {collection['description']}" if collection["description"] else ""
	return f"- [{link_text(collection['title'])}]({link}){description}"


def page_line(page) -> str:
	return f"- [{link_text(page['title'])}]({MarkdownRoute('page', page['handle']).markdown_url()})"


def collection_link(collection: dict | None) -> str | None:
	if not collection:
		return None
	link = MarkdownRoute("listing").markdown_url(category=collection["handle"], page=None)
	return f"[{link_text(collection['title'])}]({link})"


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
	return _("{0}/5 from {1} reviews").format(f"{rating['average']:.1f}", rating["count"])


def return_period_text() -> str | None:
	days = cint(frappe.get_cached_doc("Commera Settings").return_period)
	return _("{0} days").format(days) if days else None


def section(heading: str, lines: list[str]) -> str:
	body = "\n".join(line for line in lines if line)
	return f"## {heading}\n\n{body}" if body else ""


def bullets(facts: list[tuple[str, str | None]]) -> str:
	return "\n".join(f"- {label}: {value}" for label, value in facts if value)


def html_to_markdown(html: str | None) -> str:
	return html2text(html or "", wrap=False).strip()


def link_text(text: str | None) -> str:
	return (text or "").replace("[", r"\[").replace("]", r"\]")


def cell(value: str | None) -> str:
	return (value or "").replace("|", r"\|").replace("\n", " ")
