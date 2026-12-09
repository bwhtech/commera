"""Markdown versions of storefront pages: negotiation, each page type, locales, 404s and the private store."""

import frappe
from bs4 import BeautifulSoup
from frappe.app import run_after_request_hooks
from frappe.tests import IntegrationTestCase, UnitTestCase
from frappe.utils import md_to_html
from frappe.website.serve import get_response
from werkzeug.datastructures import MIMEAccept
from werkzeug.exceptions import HTTPException
from werkzeug.http import parse_accept_header
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request

from commera import storefront_cache
from commera.localization.routing import localize_request
from commera.markdown_pages import pages
from commera.markdown_pages.negotiation import MarkdownRoute, prefers_markdown
from commera.tests.test_market_prices import MarketPriceTestCase
from commera.themes.commera_standard.pages.products import list as html_listing

SETTINGS = "Commera Settings"
MARKDOWN = "text/markdown; charset=utf-8"
DESCRIPTION = "<p>Hand <strong>made</strong> in brass.</p>"


class TestMarkdownNegotiation(UnitTestCase):
	def test_markdown_wins_only_when_its_q_value_is_no_lower_than_html(self):
		cases = {
			"text/markdown": True,
			"text/html;q=0.9, text/markdown": True,
			"text/markdown, */*": True,
			"text/markdown;q=0.5, text/html": False,
			"*/*": False,
			"text/html,application/xhtml+xml,*/*;q=0.8": False,
			"text/markdown;q=0": False,
			"text/markdown;q=0.8,text/html;q=0.1,*/*;q=1": True,
			"text/markdown;q=0.8,text/html;q=0,text/*;q=1": True,
			"text/markdown;q=0,text/html;q=0,*/*;q=1": False,
			"text/markdown;q=0,text/*;q=1": False,
			"text/html;q=0,*/*;q=1": False,
			"text/markdown;q=0.5,text/*;q=0.9": False,
			"text/x-markdown;q=0.8,text/html;q=0.1,*/*;q=1": True,
			"text/markdown;variant=GFM,text/html;q=0.9": True,
			"": False,
		}
		for accept, expected in cases.items():
			with self.subTest(accept=accept):
				self.assertEqual(prefers_markdown(parse_accept_header(accept, MIMEAccept)), expected)

	def test_md_paths_name_their_page(self):
		cases = {
			"/index.md": MarkdownRoute("home"),
			"/products.md": MarkdownRoute("listing"),
			"/products/brass-lamp.md": MarkdownRoute("product", "brass-lamp"),
			"/page/returns.md": MarkdownRoute("page", "returns"),
			"/cart.md": None,
			"/products/brass-lamp": None,
		}
		for path, route in cases.items():
			with self.subTest(path=path):
				self.assertEqual(MarkdownRoute.from_markdown_path(path), route)
		self.assertEqual(MarkdownRoute("home").markdown_path, "/index.md")
		self.assertEqual(MarkdownRoute("product", "a b").markdown_path, "/products/a%20b.md")

	def test_plain_text_is_escaped_before_it_enters_markdown(self):
		self.assertEqual(
			pages.inline_text(r"A \](https://attacker.example) [More"),
			r"A \\\](https://attacker.example) \[More",
		)
		self.assertEqual(pages.inline_text("a|b\n# <img> *x*"), r"a\|b \# \<img\> \*x\*")
		self.assertEqual(pages.inline_text("Salt &amp; 1.5 kg & more!"), r"Salt \&amp; 1.5 kg & more!")

	def test_plain_descriptions_cannot_start_markdown_blocks(self):
		for value in (
			"- injected",
			"+ injected",
			"1. injected",
			"2) injected",
			"  ~~~ code",
			"---",
			"> quote",
		):
			with self.subTest(value=value):
				html = md_to_html(pages.inline_text(value))
				self.assertNotIn("<ul>", html)
				self.assertNotIn("<ol>", html)
				self.assertNotIn("<pre>", html)
				self.assertNotIn("<hr", html)
				self.assertNotIn("<blockquote>", html)


class MarkdownPageTestCase(MarketPriceTestCase):
	def setUp(self):
		super().setUp()
		for attribute in ("request", "form_dict", "lang"):
			self.addCleanup(setattr, frappe.local, attribute, getattr(frappe.local, attribute, None))
		self.addCleanup(setattr, frappe.local, "commera_storefront_menu", None)
		self.addCleanup(frappe.clear_document_cache, SETTINGS, SETTINGS)
		frappe.db.set_single_value(
			SETTINGS, {"storefront_published": 1, "return_period": 14, "store_name": "Markdown Store"}
		)
		frappe.clear_document_cache(SETTINGS, SETTINGS)
		self.route = self.make_market_variant("MD", market_sale=300, market_compare_at=400)
		self.item_code = self.get_item_code(self.route)
		# The product page shows the description of the product's style Item, not its size's.
		style = frappe.db.get_value("Style Attribute Variant", {"route": self.route}, "item_style")
		frappe.db.set_value("Item", style, "description", DESCRIPTION)
		frappe.clear_document_cache("Item", style)
		self.collection = self.make_collection()
		self.product_collection = frappe.db.get_value(
			"Ecommerce Category", {"item_group": self.item_group}, "route_slug"
		)

	def make_collection(self) -> str:
		category = frappe.new_doc("Ecommerce Category")
		category.category_name = f"Markdown Tab {self.suffix}"
		category.enabled = 1
		category.link_type = "Item Group"
		category.append("link_item_groups", {"item_group": self.item_group})
		category.insert(ignore_permissions=True)
		return category.route_slug

	def serve(self, path: str, accept: str | None = None, method: str = "GET"):
		"""The response a guest gets for `path`, through the before_request and after_request hooks."""
		base, _mark, query = path.partition("?")
		headers = {"Accept": accept} if accept else {}
		environ = EnvironBuilder(path=base, query_string=query, headers=headers, method=method).get_environ()
		request = Request(environ)
		# nosemgrep: frappe-semgrep-rules.rules.security.frappe-setuser
		frappe.set_user("Guest")
		# After set_user, which clears form_dict.
		frappe.local.request = request
		frappe.local.form_dict = frappe._dict(request.args.to_dict())
		frappe.local.request_cache.clear()
		frappe.local.commera_storefront_menu = None
		try:
			try:
				localize_request()
				response = get_response()
			except HTTPException as exception:
				response = exception.get_response()
			run_after_request_hooks(request, response)
			return response
		finally:
			# nosemgrep: frappe-semgrep-rules.rules.security.frappe-setuser
			frappe.set_user("Administrator")

	def serve_markdown(self, path: str, accept: str | None = None) -> str:
		response = self.serve(path, accept)
		self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
		self.assertEqual(response.content_type, MARKDOWN)
		self.assertIn("Accept", response.vary)
		return response.get_data(as_text=True)

	def money(self, amount, currency=None):
		return pages.money(amount, currency or self.store_currency)


class TestProductMarkdown(MarkdownPageTestCase):
	def test_the_md_path_serves_the_product_from_the_sdk(self):
		body = self.serve_markdown(f"/products/{self.route}.md")

		self.assertTrue(body.startswith(f"# Display {self.route}\n"))
		self.assertIn(f"- Price: {self.money(80)} (was {self.money(100)})", body)
		self.assertIn("- Availability: In stock", body)
		self.assertIn("- Return period: 14 days", body)
		self.assertIn(f"- URL: {frappe.utils.get_url(f'/products/{self.route}')}", body)
		self.assertIn(f"](/products.md?category={self.product_collection})", body)
		self.assertIn("| SKU | Size | Price | Available |\n| --- | --- | --- | --- |\n", body)
		self.assertIn("<table", frappe.utils.md_to_html(body))
		self.assertIn(f"| {self.item_code} | M | {self.money(80)} (was {self.money(100)}) | Yes |", body)
		self.assertIn("Hand **made** in brass.", body)
		self.assertIn(frappe.utils.get_url("/assets/details-test.jpg"), body)

	def test_noindex_product_keeps_its_robots_directive(self):
		frappe.db.set_value("Style Attribute Variant", {"route": self.route}, "noindex", 1)
		frappe.clear_cache()
		for path in (f"/products/{self.route}.md", f"/products/{self.route}"):
			response = self.serve(path, "text/markdown")
			self.assertEqual(response.status_code, 200)
			self.assertEqual(response.headers.get("X-Robots-Tag"), "noindex")

	def test_hostile_product_titles_are_plain_headings_and_link_labels(self):
		title = r"A \](https://attacker.example) [More" + "\n# Injected <img src=x> *bold*"
		frappe.db.set_value("Style Attribute Variant", {"route": self.route}, "display_name", title)
		frappe.clear_cache()
		body = self.serve_markdown(f"/products/{self.route}.md")
		self.assertTrue(body.startswith("# " + pages.inline_text(title) + "\n"))
		self.assertNotIn("\n# Injected", body)
		self.assertIsNone(BeautifulSoup(md_to_html(body), "html.parser").find("img"))
		listing = self.serve_markdown(f"/products.md?category={self.collection}")
		self.assertIn(f"- [{pages.inline_text(title)}](/products/{self.route}.md)", listing)
		links = BeautifulSoup(md_to_html(listing), "html.parser").find_all("a")
		self.assertNotIn("https://attacker.example", [link.get("href") for link in links])
		self.assertIn(title.replace("\n", " "), [link.get_text() for link in links])

	def test_accept_markdown_on_the_html_path_serves_the_same_markdown(self):
		self.assertEqual(
			self.serve_markdown(f"/products/{self.route}", accept="text/markdown"),
			self.serve_markdown(f"/products/{self.route}.md"),
		)

	def test_a_secondary_market_shows_its_own_prices_and_links(self):
		body = self.serve_markdown(f"/en-ae/products/{self.route}.md")

		price = f"{self.money(300, self.currency)} (was {self.money(400, self.currency)})"
		self.assertIn(f"- Price: {price}", body)
		self.assertIn(f"](/en-ae/products.md?category={self.product_collection})", body)
		self.assertIn(frappe.utils.get_url(f"/en-ae/products/{self.route}"), body)

	def test_an_arabic_request_has_arabic_labels_and_links(self):
		body = self.serve_markdown(f"/ar/products/{self.route}.md")

		self.assertIn("- السعر: ", body)
		self.assertIn(f"](/ar/products.md?category={self.product_collection})", body)

	def test_a_missing_or_unpublished_product_is_not_found(self):
		missing = self.serve(f"/products/no-such-{self.route}.md")
		self.assertEqual((missing.status_code, missing.content_type), (404, MARKDOWN))

		frappe.db.set_value("Style Attribute Variant", {"route": self.route}, "is_published", 0)
		frappe.clear_cache()
		self.assertEqual(self.serve(f"/products/{self.route}.md").status_code, 404)
		self.assertEqual(self.serve(f"/products/{self.route}", accept="text/markdown").status_code, 404)


class TestListingAndHomeMarkdown(MarkdownPageTestCase):
	def test_a_collection_page_lists_its_products_and_links_the_other_pages(self):
		second = self.make_market_variant("MD2", market_sale=300)
		self.addCleanup(setattr, html_listing, "PAGE_SIZE", html_listing.PAGE_SIZE)
		html_listing.PAGE_SIZE = 1

		first_page = self.serve_markdown(f"/ar/products.md?category={self.collection}")
		second_page = self.serve_markdown(f"/ar/products.md?category={self.collection}&page=2")

		listed = "\n".join(line for line in (first_page + second_page).splitlines() if line.startswith("- ["))
		self.assertIn(f"(/ar/products/{self.route}.md): {self.money(80)} (كان {self.money(100)})", listed)
		self.assertIn(f"(/ar/products/{second}.md)", listed)
		self.assertIn(f"(/ar/products.md?category={self.collection}&page=2)", first_page)
		self.assertIn(f"(/ar/products.md?category={self.collection}&page=1)", second_page)

	def test_listing_reuses_html_filters_and_sort(self):
		second = self.make_priced_variant("ZZ-filter", default_rate=200)
		queries = (
			"search=MD",
			"brands=absent-brand",
			"sizes=absent-size",
			"colors=absent-color",
			"min=100.5",
			"max=100.5",
			"has_discount=1",
			"sort_by=price_high",
			"sort_by=name",
			f"search=MD&category={self.collection}&sort_by=price_low&max=190",
		)
		for query in queries:
			with self.subTest(query=query):
				body = self.serve_markdown(f"/products.md?{query}")
				if query == "search=MD":
					self.assertIn(f"(/products/{self.route}.md)", body)
					self.assertNotIn(f"(/products/{second}.md)", body)
				frappe.local.form_dict = frappe._dict(
					Request(EnvironBuilder(query_string=query).get_environ()).args.to_dict()
				)
				context = html_listing.get_context(frappe._dict())
				expected = [pages.product_line(card) for card in context.listing["products"]]
				self.assertEqual([line for line in body.splitlines() if line.startswith("- [")], expected)

	def test_filters_survive_alternate_pagination_and_canonical_urls(self):
		self.make_market_variant("MD2", market_sale=300)
		self.addCleanup(setattr, html_listing, "PAGE_SIZE", html_listing.PAGE_SIZE)
		html_listing.PAGE_SIZE = 1
		query = f"category={self.collection}&search=MD&sizes=M&min=0&max=400&has_discount=1&sort_by=name"
		response = self.serve(f"/products?{query}", "text/html")
		self.assertIn(
			f'</products.md?{query}>; rel="alternate"; type="text/markdown"', response.headers.getlist("Link")
		)
		response = self.serve(f"/products.md?{query}")
		next_query = query.replace("&search=MD", "&page=2&search=MD")
		self.assertIn(f"(/products.md?{next_query})", response.get_data(as_text=True))
		self.assertIn(f"/products?{query}", response.headers["Link"])

	def test_noindex_collection_keeps_its_robots_directive(self):
		frappe.db.set_value("Ecommerce Category", {"route_slug": self.collection}, "noindex", 1)
		frappe.clear_cache()
		for path in ("/products.md", "/products"):
			response = self.serve(f"{path}?category={self.collection}", "text/markdown")
			self.assertEqual(response.headers.get("X-Robots-Tag"), "noindex")

	def test_search_is_noindex_like_html(self):
		response = self.serve(f"/products.md?search={self.suffix}")
		self.assertEqual(response.headers.get("X-Robots-Tag"), "noindex")

	def test_an_unknown_collection_is_not_found(self):
		self.assertEqual(self.serve("/products.md?category=no-such-collection").status_code, 404)

	def test_the_home_page_names_the_store_its_collections_and_products(self):
		body = self.serve_markdown("/index.md")

		self.assertTrue(body.startswith("# Markdown Store\n"))
		self.assertIn(f"](/products.md?category={self.collection})", body)
		self.assertIn("[All products](/products.md)", body)
		self.assertEqual(self.serve_markdown("/", accept="text/markdown"), body)
		self.assertIn("](/en-ae/products.md)", self.serve_markdown("/en-ae/index.md"))


class TestContentPageMarkdown(MarkdownPageTestCase):
	def make_page(self, published=1):
		page = frappe.new_doc("Shop Web Page")
		page.name = f"Returns Policy {self.suffix}"
		page.content = "<h2>Returns</h2><p>Free returns within <em>30</em> days.</p>"
		page.published = published
		return page.insert()

	def test_a_published_page_is_served_as_markdown(self):
		page = self.make_page()
		body = self.serve_markdown(f"/ar/page/{page.route}.md")

		self.assertIn(f"# Returns Policy {self.suffix}", body)
		self.assertIn("## Returns\n\nFree returns within *30* days.", body)

	def test_noindex_content_page_keeps_its_robots_directive(self):
		page = self.make_page()
		frappe.db.set_value("Shop Web Page", page.name, "noindex", 1)
		frappe.clear_cache()
		for path in (f"/page/{page.route}.md", f"/page/{page.route}"):
			response = self.serve(path, "text/markdown")
			self.assertEqual(response.headers.get("X-Robots-Tag"), "noindex")

	def test_an_unpublished_page_is_not_found(self):
		page = self.make_page(published=0)
		self.assertEqual(self.serve(f"/page/{page.route}.md").status_code, 404)


class TestMarkdownAlongsideHtml(MarkdownPageTestCase):
	def test_html_pages_link_their_markdown_version(self):
		cases = {
			f"/en-ae/products/{self.route}": f"/en-ae/products/{self.route}.md",
			f"/products?category={self.collection}&page=2&sort_by=name": (
				f"/products.md?category={self.collection}&page=2&sort_by=name"
			),
			"/ar/": "/ar/index.md",
		}
		for path, markdown_path in cases.items():
			with self.subTest(path=path):
				response = self.serve(path, accept="text/html,*/*;q=0.8")
				self.assertEqual(response.status_code, 200)
				self.assertIn("text/html", response.content_type)
				self.assertIn(
					f'<{markdown_path}>; rel="alternate"; type="text/markdown"',
					response.headers.getlist("Link"),
				)
				self.assertIn("Accept", response.vary)

	def test_unsupported_listing_controls_stay_html_without_an_alternate(self):
		for query in ("subcategory=Shoes", "page_size=60"):
			response = self.serve(f"/products?{query}", "text/markdown")
			self.assertEqual(response.mimetype, "text/html")
			self.assertIn("Accept", response.vary)
			self.assertNotIn('type="text/markdown"', response.headers.get("Link", ""))

	def test_a_post_to_an_md_path_does_not_record_it_as_a_404(self):
		self.addCleanup(setattr, frappe.flags, "force_website_cache", False)
		frappe.flags.force_website_cache = True
		for path in ("/products.md", "/index.md"):
			with self.subTest(path=path):
				self.serve(path, method="POST")
				self.assertFalse(frappe.cache.hget("website_404", frappe.local.request.url))
				self.serve_markdown(path)

	def test_unsupported_listing_controls_on_an_md_path_are_a_markdown_404(self):
		for query in ("subcategory=Shoes", "page_size=60"):
			with self.subTest(query=query):
				response = self.serve(f"/products.md?{query}")
				self.assertEqual((response.status_code, response.mimetype), (404, "text/markdown"))
				self.assertEqual(response.headers.get("Cache-Control"), "no-store")

	def test_unknown_collection_has_no_alternate_even_on_cached_html(self):
		self.addCleanup(setattr, frappe.flags, "enable_storefront_cache_in_test", False)
		frappe.flags.enable_storefront_cache_in_test = True
		frappe.local._commera_sf_dirty_domains = set()
		self.serve(f"/products?category={self.collection}")
		frappe.local.request = Request(
			EnvironBuilder(path="/products", query_string="category=not-a-collection").get_environ()
		)
		# nosemgrep: frappe-semgrep-rules.rules.security.frappe-setuser
		frappe.set_user("Guest")
		storefront_cache.store_cached_ssr_response("/products", "<html>cached unknown collection</html>")
		# nosemgrep: frappe-semgrep-rules.rules.security.frappe-setuser
		frappe.set_user("Administrator")
		for _ in range(2):
			response = self.serve("/products?category=not-a-collection")
			self.assertEqual(response.get_data(as_text=True), "<html>cached unknown collection</html>")
			self.assertEqual(response.status_code, 200)
			self.assertIn("Accept", response.vary)
			self.assertNotIn('type="text/markdown"', response.headers.get("Link", ""))

	def test_html_and_markdown_errors_both_vary_by_accept(self):
		for path in (f"/products/missing-{self.suffix}", f"/page/missing-{self.suffix}"):
			for accept in ("text/html", "text/markdown"):
				response = self.serve(path, accept)
				self.assertEqual(response.status_code, 404)
				self.assertIn("Accept", response.vary)
				self.assertNotIn('rel="alternate"', response.headers.get("Link", ""))

	def test_a_private_store_hides_the_markdown_as_it_hides_the_html(self):
		frappe.db.set_single_value(SETTINGS, "storefront_published", 0)
		frappe.clear_document_cache(SETTINGS, SETTINGS)

		for path in ("/index.md", f"/products/{self.route}.md", f"/ar/products/{self.route}", "/products.md"):
			with self.subTest(path=path):
				response = self.serve(path, accept="text/markdown")
				self.assertEqual(response.status_code, 503)
				self.assertNotIn(f"Display {self.route}", response.get_data(as_text=True))
				self.assertNotIn("text/markdown", response.content_type)

	def test_markdown_never_reads_the_guest_html_cache(self):
		self.addCleanup(setattr, frappe.flags, "enable_storefront_cache_in_test", False)
		frappe.flags.enable_storefront_cache_in_test = True
		# The products made in setUp leave the cache off until they are committed.
		frappe.local._commera_sf_dirty_domains = set()
		path = f"/products/{self.route}"
		self.serve(path)
		frappe.local.request = Request(EnvironBuilder(path=path).get_environ())
		# nosemgrep: frappe-semgrep-rules.rules.security.frappe-setuser
		frappe.set_user("Guest")
		storefront_cache.store_cached_ssr_response(path, "<html>cached</html>")
		# nosemgrep: frappe-semgrep-rules.rules.security.frappe-setuser
		frappe.set_user("Administrator")

		self.assertEqual(self.serve(path).get_data(as_text=True), "<html>cached</html>")
		self.assertIn(f"# Display {self.route}", self.serve_markdown(path, accept="text/markdown"))
