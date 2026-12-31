"""Which storefront pages have a Markdown version, and whether a request asks for it."""

from dataclasses import dataclass, replace
from urllib.parse import quote, urlencode

import frappe

from commera.discovery.seo import absolute_url
from commera.localization import url
from commera.localization.resolver import LocalizedRequest

MARKDOWN_SUFFIX = ".md"
MARKDOWN_TYPES = frozenset({"text/markdown", "text/x-markdown"})
READ_METHODS = ("GET", "HEAD")
LISTING_PARAMS = (
	"category",
	"page",
	"search",
	"brands",
	"colors",
	"sizes",
	"min",
	"max",
	"has_discount",
	"sort_by",
)
# These legacy grid controls have no equivalent in the SDK-backed theme listing.
UNSUPPORTED_LISTING_PARAMS = ("subcategory", "page_size")


@dataclass(frozen=True)
class MarkdownRoute:
	"""A storefront page with a Markdown version. `handle` is the product's or content page's route."""

	kind: str
	handle: str = ""

	@classmethod
	def match(cls, route_path: str) -> "MarkdownRoute | None":
		"""The page at `route_path`, a path without its locale prefix."""
		path = route_path.strip("/")
		if not path:
			return cls("home")
		if path == "products":
			return cls("listing")
		section, _slash, handle = path.partition("/")
		if handle and section == "products":
			return cls("product", handle)
		if handle and section == "page":
			return cls("page", handle)
		return None

	@classmethod
	def from_markdown_path(cls, route_path: str) -> "MarkdownRoute | None":
		"""The page whose Markdown `route_path` names: /index.md, /products.md or /products/<handle>.md."""
		if not route_path.endswith(MARKDOWN_SUFFIX):
			return None
		path = route_path.removesuffix(MARKDOWN_SUFFIX)
		return cls.match("/" if path == "/index" else path)

	@property
	def html_path(self) -> str:
		if self.kind == "home":
			return "/"
		if self.kind == "listing":
			return "/products"
		section = "products" if self.kind == "product" else "page"
		return f"/{section}/{quote(self.handle)}"

	@property
	def markdown_path(self) -> str:
		return "/index.md" if self.kind == "home" else self.html_path + MARKDOWN_SUFFIX

	def markdown_url(self, **query) -> str:
		"""The Markdown version in the request's language and market. A listing keeps its filters."""
		return with_listing_query(url(self.markdown_path), self.kind, query)

	def html_url(self) -> str:
		return absolute_url(with_listing_query(url(self.html_path), self.kind, {}))


def negotiate(request, localized: LocalizedRequest) -> LocalizedRequest:
	"""Mark a request for a page's Markdown. A `.md` path, whatever its method, routes as its page, so
	the private-store gate sees the page's own path and Frappe never records it as a 404."""
	if route := MarkdownRoute.from_markdown_path(localized.route_path):
		request.commera_markdown = route
		return replace(localized, route_path=route.html_path)
	if (
		request.method in READ_METHODS
		and prefers_markdown(request.accept_mimetypes)
		and (route := MarkdownRoute.match(localized.route_path))
		and supports_markdown(route)
	):
		request.commera_markdown = route
	return localized


def get_markdown_route() -> MarkdownRoute | None:
	"""The page whose Markdown this request asks for, set by negotiate()."""
	return getattr(getattr(frappe.local, "request", None), "commera_markdown", None)


def prefers_markdown(accept) -> bool:
	"""Markdown has a q-value above 0 and no lower than HTML's. `*/*` alone does not opt in."""
	markdown = max((quality for value, quality in accept if media_type(value) in MARKDOWN_TYPES), default=0)
	# MIMEAccept matches the most specific value, so an explicit text/html beats */*.
	html = accept.quality("text/html")
	return markdown > 0 and markdown >= html


def add_alternate_link(response, request):
	"""after_request hook: every response of a negotiable page varies by Accept. An HTML page names its
	Markdown version only when that version exists, so an agent can find it."""
	if request.method not in READ_METHODS:
		return
	localized = getattr(request, "commera_localized", None)
	route = localized and MarkdownRoute.match(localized.route_path)
	if not route:
		return
	response.vary.add("Accept")
	if response.status_code != 200 or response.mimetype != "text/html" or not supports_markdown(route):
		return
	from commera.discovery.markdown_pages.pages import PAGES

	if PAGES[route.kind](route).exists():
		response.headers.add("Link", f'<{route.markdown_url()}>; rel="alternate"; type="text/markdown"')


def media_type(value: str) -> str:
	return value.partition(";")[0].strip().lower()


def supports_markdown(route: MarkdownRoute) -> bool:
	"""A listing with a legacy grid control stays HTML, because the Markdown cannot apply it."""
	return route.kind != "listing" or not any(frappe.form_dict.get(key) for key in UNSUPPORTED_LISTING_PARAMS)


def with_listing_query(path: str, kind: str, query: dict) -> str:
	if kind != "listing":
		return path
	params = {key: frappe.form_dict.get(key) for key in LISTING_PARAMS} | query
	query_string = urlencode({key: value for key, value in params.items() if value not in (None, "")})
	return f"{path}?{query_string}" if query_string else path
