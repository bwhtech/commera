from urllib.parse import quote, urlencode

import frappe
from frappe.utils import cstr

from commera.checkout.guest import is_guest, is_guest_checkout_enabled
from commera.localization import url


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
	return get_same_site_path(return_to)


def get_login_url_for_current_page() -> str:
	"""Login link that lands the shopper back on the page that refused them, query string intact."""
	# The login page reads `redirect-to` off its own query string: unencoded, it truncates at the first `&`.
	request = getattr(frappe.local, "request", None)
	# werkzeug always appends the separator to full_path, even with nothing after it.
	return_to = request.full_path.removesuffix("?") if request else "/"
	return f"/login?redirect-to={quote(return_to, safe='')}"
