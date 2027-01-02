from urllib.parse import parse_qsl, quote, unquote, urlencode, urlsplit

import frappe
from frappe.utils import cstr

from commera.checkout.guest import is_guest, is_guest_checkout_enabled
from commera.localization import strip_language_prefix, strip_locale_prefix, url
from commera.localization.routing import is_page_path, strip_legacy_prefix
from commera.shop_themes.route_patterns import RESERVED_PATH_SEGMENTS
from commera.storefront.access import has_theme_page

STOREFRONT_RETURN_SEGMENTS = frozenset(
	{
		"",
		"index",
		"products",
		"cart",
		"account",
		"b2b",
		"page",
		"gift-cards",
		"track-order",
	}
)
DISALLOWED_RETURN_SEGMENTS = RESERVED_PATH_SEGMENTS | frozenset({"logout", "login", "api", "method"})


def get_same_site_path(path: str | None) -> str | None:
	"""`path` when it stays on this site, else None."""
	path = cstr(path).strip()
	# Browsers drop tabs and newlines, so "/\t/host" would become "//host".
	if any(character.isspace() or not character.isprintable() for character in path):
		return None
	# Only a path on this site: "//host" and "/\host" would leave it, and a scheme would too.
	if path.startswith("/") and not path.startswith(("//", "/\\")) and "://" not in path:
		return path
	return None


def get_storefront_return_path(path: str | None) -> str | None:
	"""`path` when it points to a storefront page on this site without RPC or reserved segments."""
	safe_path = get_same_site_path(path)
	if not safe_path:
		return None
	parsed = urlsplit(safe_path)
	if parsed.scheme or parsed.netloc:
		return None
	if any(key.lower() == "cmd" for key, _value in parse_qsl(parsed.query, keep_blank_values=True)):
		return None

	decoded_path = unquote(parsed.path)
	if "\\" in decoded_path:
		return None
	raw_segments = [segment for segment in decoded_path.split("/") if segment]
	if any(segment in (".", "..") for segment in raw_segments):
		return None
	if raw_segments and raw_segments[0].lower() in DISALLOWED_RETURN_SEGMENTS:
		return None

	unprefixed = strip_storefront_prefix(decoded_path)
	if not is_page_path(unprefixed):
		return None
	first_segment = unprefixed.strip("/").split("/", 1)[0].lower()
	if first_segment in DISALLOWED_RETURN_SEGMENTS:
		return None
	if first_segment in STOREFRONT_RETURN_SEGMENTS or has_theme_page(unprefixed):
		return safe_path
	return None


def strip_storefront_prefix(path: str) -> str:
	locale, rest = strip_locale_prefix(path)
	if locale:
		return rest
	language, rest = strip_language_prefix(path, include_unpublished=True)
	if language:
		return rest
	return strip_legacy_prefix(path)


FORWARDED_PARAM_PREFIXES = ("utm_", "checkout[")


def get_next_url(return_to: str | None = None) -> str:
	forwarded_params = [
		(key, value)
		for key, value in frappe.form_dict.items()
		if key == "discount" or key.startswith(FORWARDED_PARAM_PREFIXES)
	]
	cart_url = url("/cart")
	destination = get_return_to_url(return_to, cart_url)
	if destination:
		query_string = urlencode(forwarded_params, doseq=True)
		separator = "&" if "?" in destination else "?"
		return f"{destination}{separator}{query_string}" if query_string else destination
	if not is_guest():
		forwarded_params = [("checkout", "1"), *forwarded_params]
	elif is_guest_checkout_enabled():
		cart_url = f"{cart_url}/checkout"
	query_string = urlencode(forwarded_params, doseq=True)
	return f"{cart_url}?{query_string}" if query_string else cart_url


def get_return_to_url(return_to: str | None, cart_url: str) -> str | None:
	if cstr(return_to).strip() == "cart":
		return cart_url
	return get_storefront_return_path(return_to)


def get_login_url_for_current_page() -> str:
	"""Login link that lands the shopper back on the page that refused them, query string intact."""
	# The login page reads `redirect-to` off its own query string: unencoded, it truncates at the first `&`.
	request = getattr(frappe.local, "request", None)
	# werkzeug always appends the separator to full_path, even with nothing after it.
	return_to = request.full_path.removesuffix("?") if request else "/"
	return f"/login?redirect-to={quote(return_to, safe='')}"
