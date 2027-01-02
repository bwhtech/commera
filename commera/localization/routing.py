import posixpath
import re
from urllib.parse import quote, unquote, urlsplit

import frappe
from frappe.website.path_resolver import resolve_redirect
from werkzeug.routing.exceptions import RequestRedirect

from commera.localization.languages import StorefrontLanguages
from commera.localization.resolver import (
	Localization,
	LocalizedRequest,
	get_localization,
	resolve,
	strip_language_prefix,
	strip_locale_prefix,
)
from commera.platform.roles import is_commera_admin

ACCOUNT_PATH = "/account"
ACCOUNT_HOME_PATH = "/account/dashboard"

# Every store served English under /en/ before the default language moved to the root.
LEGACY_PREFIX = "en"

# Requests that frappe.app.application never sends to the website router, and Desk.
NON_PAGE_PATH_PREFIXES = (
	"/api/",
	"/app/",
	"/assets/",
	"/backups",
	"/desk/",
	"/files/",
	"/private/",
	"/socket.io/",
	"/.well-known/",
)
PAGE_METHODS = ("GET", "HEAD", "POST")
API_METHOD_PATH = re.compile(r"^/api/(?:v1/|v2/)?method/([^/]+)/?$")
STOREFRONT_API_NAMESPACE = "commera.api.storefront."


def localize_request():
	"""before_request hook: a storefront page takes its language from the URL alone.
	Strips the prefix off request.path, so every path resolver routes without it."""
	request = getattr(frappe.local, "request", None)
	if not request or not is_page_request(request):
		return

	localized = localize_path(request.path)
	if not localized:
		stop_self_redirect(request.path)
		return

	request.commera_localized = localized
	frappe.local.lang = localized.localization.language.code
	if localized.localization.market and not localized.localization.market.is_primary:
		# Frappe caches a page by its unprefixed path and language: /en-ae/x would serve /en-sa/x.
		frappe.local.no_cache = 1
	# Redirect before any app's path resolver runs: another app's resolver may raise first.
	if redirect := get_website_redirect(localized):
		raise StorefrontRedirect(*redirect)
	if localized.redirect_to:
		raise StorefrontRedirect(encode_target(localized.redirect_to))

	from commera.discovery.markdown_pages.negotiation import negotiate

	request.commera_localized = localized = negotiate(request, localized)
	if localized.route_path == "/":
		# Frappe's get_home_page() would send staff to the desk.
		frappe.local.flags.home_page = "index"
	skip_frappe_redirects(localized.route_path)
	set_request_path(request, localized.route_path)
	if getattr(request, "commera_markdown", None):
		# The guest SSR cache holds HTML under the page's own key.
		return

	# Serve verified public guest SSR hits before PathResolver compiles dynamic route rules.
	from commera.storefront.cache import (
		CachedStorefrontResponse,
		get_cached_ssr_response,
		has_only_base_or_tracking_params,
	)

	allowed_ssr_params: frozenset[str] | None = frozenset()
	if not has_only_base_or_tracking_params(request.args):
		from commera.shop_themes.theme_resolver import get_page_ssr_query_params

		allowed_ssr_params = get_page_ssr_query_params(
			localized.route_path, localized.localization.language.code
		)
	if allowed_ssr_params is not None and (
		cached_response := get_cached_ssr_response(
			localized.route_path, localized=localized, allowed_query_params=allowed_ssr_params
		)
	):
		raise CachedStorefrontResponse(cached_response)


def localize_api_request():
	"""auth_hooks hook: a storefront API reply takes its language from `_lang` alone, as its page did.
	Runs after the API key check: only then may an admin's `_lang` name an unpublished language."""
	if get_api_method().startswith(STOREFRONT_API_NAMESPACE):
		# Frappe fell back to the cookie, the browser or the user language.
		frappe.local.lang = get_localization().language.code


def get_api_method() -> str:
	"""The method frappe.app calls: a `cmd` parameter wins over the /api/method/ path."""
	if cmd := frappe.form_dict.cmd:
		return cmd if isinstance(cmd, str) else ""
	request = getattr(frappe.local, "request", None)
	match = request and API_METHOD_PATH.match(request.path)
	return match.group(1) if match else ""


class StorefrontRedirect(RequestRedirect):
	"""Raised in before_request: frappe.app sends the response of an HTTPException as it is."""

	def __init__(self, location: str, code: int = 301):
		super().__init__(location)
		self.code = code


def localize_path(requested_path: str) -> LocalizedRequest | None:
	"""The localization of a storefront page path, or None for a page outside the storefront."""
	if has_parent_segment(requested_path):
		return None
	path = clean_path(normalize_dot_segments(requested_path))
	localization, rest = resolve(path, include_unpublished=is_commera_admin())
	if has_parent_segment(rest):
		return None
	rest = clean_path(normalize_dot_segments(rest))
	if not is_page_path(rest):
		return None

	prefixed = rest != path
	unprefixed = rest if prefixed else strip_legacy_prefix(path)
	if not prefixed and unprefixed == path and not is_storefront_path(path):
		return None

	prefix = get_canonical_prefix(localization, prefixed)
	return LocalizedRequest(
		path=requested_path,
		route_path=rest,
		localization=localization,
		canonical_prefix=prefix,
		redirect_to=get_redirect_target(path, prefix, unprefixed),
	)


def get_canonical_prefix(localization: Localization, prefixed: bool) -> str:
	"""The prefix a link to this page should carry: the default language has none.
	A secondary market always has one."""
	primary = not localization.market or localization.market.is_primary
	if not prefixed or (primary and localization.language == localization.default_language):
		return ""
	return localization.root_prefix


def get_redirect_target(path: str, prefix: str, rest: str) -> str | None:
	if rest.rstrip("/") == ACCOUNT_PATH:
		rest = ACCOUNT_HOME_PATH

	# Frappe's router would answer a doubled slash with its own redirect, which drops the prefix.
	target = clean_path(re.sub(r"/{2,}", "/", prefix + rest))
	return target if target != path else None


def get_website_redirect(localized: LocalizedRequest) -> tuple[str, int] | None:
	"""A website_redirects or Website Settings rule for the requested path, else for the path
	without its prefix. A same-site target of such an unprefixed rule keeps the language."""
	candidates = [(localized.path, "")]
	if localized.route_path != clean_path(localized.path):
		candidates.append((localized.route_path, localized.canonical_prefix))

	for path, prefix in candidates:
		if not (redirect := match_website_redirect(path)):
			continue
		# /en/... named the default language's page before it moved to the root.
		location = keep_language_prefix(canonicalize_location(redirect[0]), prefix)
		if not is_self_redirect(location, localized.path):
			return location, redirect[1]
	return None


def is_self_redirect(location: str, requested_path: str) -> bool:
	"""A rule written for /en/... would send the page back to itself. A new query string is a move."""
	if not is_same_site(location):
		return False
	target = urlsplit(location)
	query_string = frappe.safe_decode(frappe.local.request.query_string or b"")
	same_query = target.query in ("", query_string)
	return target.path == get_canonical_path(requested_path) and same_query


def stop_self_redirect(path: str):
	"""A rule from a page to itself would redirect forever, as /x → /en/x now does."""
	redirect = match_website_redirect(path)
	if redirect and is_self_redirect(canonicalize_location(redirect[0]), path):
		skip_frappe_redirects(path)


def match_website_redirect(path: str) -> tuple[str, int] | None:
	try:
		resolve_redirect(path.strip("/ "), frappe.local.request.query_string)
	except frappe.Redirect as redirect:
		return frappe.flags.redirect_location, redirect.http_status_code
	return None


def keep_language_prefix(location: str, prefix: str) -> str:
	if not prefix or not is_same_site(location):
		return location
	if strip_language_prefix(urlsplit(location).path, include_unpublished=True)[0]:
		return location
	return prefix + location


def canonicalize_location(location: str) -> str:
	"""A same-site `location` without the default language's prefix, which only redirects."""
	if not is_same_site(location):
		return location
	parts = urlsplit(location)
	return parts._replace(path=get_canonical_path(parts.path)).geturl()


def get_canonical_path(path: str) -> str:
	"""`path` as a link for guests: no prefix for the default language, and no closed /en/."""
	path = clean_path(path)
	prefix, rest = strip_locale_prefix(path)
	if not prefix:
		return strip_legacy_prefix(path)
	is_default = prefix.market.is_primary and prefix.language == StorefrontLanguages.load().default
	return rest if is_default else path


def is_same_site(location: str) -> bool:
	return location.startswith("/") and not location.startswith(("//", "/\\"))


def strip_legacy_prefix(path: str) -> str:
	"""Drop /en/ when English is no open storefront language, so old links still land on the page."""
	segment, _slash, rest = path.strip("/").partition("/")
	return clean_path(rest) if segment.lower() == LEGACY_PREFIX else path


def encode_target(target: str) -> str:
	"""`target` with the query string of the request.
	The path arrives percent-decoded: re-encode it, or a "?" in an item code starts the query string."""
	target = quote(clean_path(target), safe="/:,;=@!$&'()*+~")
	request = getattr(frappe.local, "request", None)
	query_string = frappe.safe_decode(request.query_string) if request else ""
	return f"{target}?{query_string}" if query_string else target


def clean_path(path: str) -> str:
	"""`path` with exactly one leading slash. "//host" or "/\\host" would send a redirect off-site."""
	return "/" + (path or "").strip(" ").strip("/\\")


def skip_frappe_redirects(path: str):
	"""The rules ran in localize_request. Frappe's PathResolver would match them again on the
	stripped path, and skips its cache when any hook is query-aware. Both last this request only."""
	key = frappe.cache.make_key("website_redirects")
	frappe.local.cache.setdefault(key, {})[path.strip("/ ") or "/"] = False
	settings = frappe.get_website_settings("route_redirects") and frappe.local.website_settings
	if settings:
		frappe.local.website_settings = WithoutRouteRedirects(settings)


class WithoutRouteRedirects:
	"""Website Settings for the rest of one request, with no redirect rules left to apply."""

	def __init__(self, settings):
		self.settings = settings

	def get(self, key, default=None):
		return [] if key == "route_redirects" else self.settings.get(key, default)


def set_request_path(request, path: str):
	# werkzeug caches these off request.path: read them first, so they keep the URL as requested.
	_cached = request.url, request.base_url, request.full_path
	request.path = path


def has_parent_segment(path: str) -> bool:
	decoded = unquote(path or "").replace("\\", "/")
	return ".." in decoded.split("/")


def normalize_dot_segments(path: str) -> str:
	decoded = unquote(path or "").replace("\\", "/")
	if "." not in decoded.split("/"):
		return path
	trailing_slash = path.endswith("/") and len(path) > 1
	normalized = posixpath.normpath("/" + decoded.lstrip("/"))
	if trailing_slash and normalized != "/":
		normalized += "/"
	return normalized


def is_page_request(request) -> bool:
	return request.method in PAGE_METHODS and not frappe.form_dict.cmd and is_page_path(request.path)


def is_page_path(path: str) -> bool:
	if has_parent_segment(path):
		return False
	normalized = normalize_dot_segments(path)
	return not (normalized.rstrip("/") + "/").startswith(NON_PAGE_PATH_PREFIXES)


def is_storefront_path(path: str) -> bool:
	from commera.storefront.access import is_storefront_path

	return is_storefront_path(path)
