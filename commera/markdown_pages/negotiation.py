"""Which storefront pages have a Markdown version, and whether a request asks for it."""

from dataclasses import dataclass, replace
from urllib.parse import quote, urlencode

import frappe

from commera.localization import url
from commera.localization.resolver import LocalizedRequest
from commera.seo import absolute_url

MARKDOWN_SUFFIX = ".md"
MARKDOWN_TYPES = frozenset({"text/markdown", "text/x-markdown"})
HTML_TYPES = frozenset({"text/html", "application/xhtml+xml", "*/*", "text/*"})
READ_METHODS = ("GET", "HEAD")
# The only listing filters the Markdown applies, so the only ones its links keep.
LISTING_PARAMS = ("category", "page")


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
	"""Mark a request for a page's Markdown. A `.md` path routes as its page, so the private-store
	gate and the page renderers see the page's own path."""
	if request.method not in READ_METHODS:
		return localized
	if route := MarkdownRoute.from_markdown_path(localized.route_path):
		request.commera_markdown = route
		return replace(localized, route_path=route.html_path)
	if prefers_markdown(request.accept_mimetypes) and (route := MarkdownRoute.match(localized.route_path)):
		request.commera_markdown = route
	return localized


def get_markdown_route() -> MarkdownRoute | None:
	"""The page whose Markdown this request asks for, set by negotiate()."""
	return getattr(getattr(frappe.local, "request", None), "commera_markdown", None)


def prefers_markdown(accept) -> bool:
	"""Markdown has a q-value above 0 and no lower than HTML's. `*/*` alone does not opt in."""
	markdown = max((quality for value, quality in accept if value.lower() in MARKDOWN_TYPES), default=0)
	html = max((quality for value, quality in accept if value.lower() in HTML_TYPES), default=0)
	return markdown > 0 and markdown >= html


def add_alternate_link(response, request):
	"""after_request hook: an HTML page with a Markdown version names it, so an agent can find it."""
	if request.method not in READ_METHODS or response.status_code != 200 or response.mimetype != "text/html":
		return
	localized = getattr(request, "commera_localized", None)
	route = localized and MarkdownRoute.match(localized.route_path)
	if not route:
		return
	response.headers.add("Link", f'<{route.markdown_url()}>; rel="alternate"; type="text/markdown"')
	response.vary.add("Accept")


def with_listing_query(path: str, kind: str, query: dict) -> str:
	if kind != "listing":
		return path
	params = {key: frappe.form_dict.get(key) for key in LISTING_PARAMS} | query
	query_string = urlencode({key: value for key, value in params.items() if value})
	return f"{path}?{query_string}" if query_string else path
