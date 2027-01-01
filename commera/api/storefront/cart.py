import time
from urllib.parse import urlencode

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit
from frappe.utils.data import cint, cstr, sha256_hash

from commera.api.storefront import rate_limited_guest_api
from commera.checkout.guest import (
	CART_TOKEN_HEADER,
	get_guest_cart_token,
	is_guest,
	set_guest_cart_cookie,
	validate_cart_token,
)
from commera.commera.doctype.commera_cart.commera_cart import (
	adopt_guest_cart,
	get_session_cart,
	set_guest_cart_key,
)
from commera.localization import get_localization, url
from commera.platform.db import retry_on_deadlock
from commera.sdk import cart as cart_sdk
from commera.sdk.types import AppliedCodeCart, PricedCart
from commera.storefront.urls import get_next_url

CHECKOUT_CODE_PREFIX = "commera:storefront_checkout:"
CHECKOUT_CODE_SECONDS = 5 * 60
CHECKOUT_SIGN_IN_SECONDS = 10 * 60


# Each call acts on the cart of the X-Commera-Cart-Token header the storefront server sends.
@rate_limited_guest_api("GET", limit=1200, seconds=60 * 60)
def get_cart() -> PricedCart | None:
	from commera.commera.doctype.commera_cart.commera_cart import get_session_cart_meta
	from commera.storefront.cache import cached_cart_response, is_cache_enabled

	if not is_cache_enabled():
		return cart_sdk.get_priced_cart()

	meta = get_session_cart_meta(["name", "revision", "modified", "market", "discount_codes", "gift_cards"])
	if not meta:
		return None

	# Gift card balances can drift externally, so bypass cached cart responses while cards are applied.
	if meta.gift_cards:
		return cart_sdk.get_priced_cart()

	# When switching markets with discount codes, dropped_codes is returned once; bypass cache on that switch.
	current_market = get_localization().market.handle
	if meta.market and meta.market != current_market and meta.discount_codes:
		return cart_sdk.get_priced_cart()

	return cached_cart_response(
		meta.name,
		cint(meta.revision),
		str(meta.modified),
		lambda: cart_sdk.price_cart(frappe.get_doc("Commera Cart", meta.name, for_update=False)),
		endpoint="commera.api.storefront.cart.get_cart",
	)


@rate_limited_guest_api("POST", limit=600, seconds=60 * 60)
@retry_on_deadlock
def add_lines(lines: list | str | None = None) -> PricedCart:
	"""Add `[{item_code, qty, attributes}]`; only items a published product sells."""
	lines = [
		{
			"item_code": cstr(line.get("item_code")),
			"qty": cint(line["qty"]) if "qty" in line else 1,
			"attributes": line.get("attributes"),
		}
		for line in get_list_of(lines, dict, _("Send the lines as a list of objects."))
	]
	return cart_sdk.add_lines(lines)


@rate_limited_guest_api("POST", limit=600, seconds=60 * 60)
@retry_on_deadlock
def update_lines(lines: list | str | None = None) -> PricedCart:
	"""Set `[{line_id, qty}]`; a quantity of 0 removes the line."""
	lines = [
		{"line_id": cstr(line.get("line_id")), "qty": cint(line.get("qty"))}
		for line in get_list_of(lines, dict, _("Send the lines as a list of objects."))
	]
	return cart_sdk.update_lines(lines)


@rate_limited_guest_api("POST", limit=600, seconds=60 * 60)
@retry_on_deadlock
def set_lines(lines: list | str | None = None, revision: int | None = None) -> PricedCart | None:
	"""Make the cart hold exactly `[{line_id, qty}]` kept and `[{item_code, qty, attributes}]` new lines;
	a kept line at qty 0 goes. A `revision` other than the cart's raises CartChangedError."""
	lines = get_list_of(lines, dict, _("Send the lines as a list of objects."))
	if any("qty" not in line for line in lines):
		frappe.throw(_("Send a qty for every line."))
	lines = [
		{
			"line_id": cstr(line.get("line_id")) or None,
			"item_code": cstr(line.get("item_code")),
			"qty": cint(line["qty"]),
			"attributes": line.get("attributes"),
		}
		for line in lines
	]
	return cart_sdk.set_lines(lines, None if revision in (None, "") else cint(revision))


@rate_limited_guest_api("POST", limit=600, seconds=60 * 60)
@retry_on_deadlock
def remove_lines(line_ids: list | str | None = None) -> PricedCart:
	return cart_sdk.remove_lines(get_list_of(line_ids, str, _("Send the line ids as a list of strings.")))


def get_list_of(value: list | str | None, item_type: type, message: str) -> list:
	try:
		value = frappe.parse_json(value)
	except ValueError:
		value = None
	if not isinstance(value, list) or not all(isinstance(item, item_type) for item in value):
		frappe.throw(message)
	return value


@rate_limited_guest_api("POST", limit=30, seconds=60 * 60)
@retry_on_deadlock
def add_discount_code(code: str) -> PricedCart:
	return cart_sdk.add_discount_code(cstr(code).strip())


@rate_limited_guest_api("POST", limit=100, seconds=60 * 60)
@retry_on_deadlock
def remove_discount_code(code: str) -> PricedCart:
	return cart_sdk.remove_discount_code(cstr(code).strip())


@rate_limited_guest_api("POST", limit=15, seconds=600)
@retry_on_deadlock
def apply_code(code: str, kind: str = "auto") -> AppliedCodeCart:
	return cart_sdk.apply_code(cstr(code).strip(), kind=cstr(kind or "auto").strip())


@rate_limited_guest_api("POST", limit=30, seconds=600)
@retry_on_deadlock
def remove_gift_card(gift_card_id: str) -> PricedCart:
	return cart_sdk.remove_gift_card(cstr(gift_card_id).strip())


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=60, seconds=60 * 60, user_based=True)
@retry_on_deadlock
def adopt_cart() -> PricedCart | None:
	"""Move the guest cart of the X-Commera-Cart-Token header into the signed-in shopper's cart."""
	token = frappe.request.headers.get(CART_TOKEN_HEADER)
	if not token:
		frappe.throw(_("Send the cart token of the cart to adopt."))
	validate_cart_token(token)
	adopt_guest_cart(sha256_hash(token), raise_on_deadlock=True)
	return cart_sdk.get_priced_cart()


@rate_limited_guest_api("POST", limit=120, seconds=60 * 60)
def get_checkout_url() -> dict:
	handoff = get_checkout_handoff()
	if not get_session_cart(for_update=False):
		frappe.throw(_("Add something to your cart first."), frappe.DoesNotExistError)
	if "token" in handoff and not frappe.request.headers.get(CART_TOKEN_HEADER):
		return {"path": get_next_url(url("/cart/checkout"))}

	code = frappe.generate_hash(length=32)
	# An account code outlives a guest one: the browser may have to sign in before it can use it.
	handoff["expires_at"] = (
		time.time() + CHECKOUT_CODE_SECONDS + (CHECKOUT_SIGN_IN_SECONDS if "user" in handoff else 0)
	)
	frappe.cache.set_value(
		f"{CHECKOUT_CODE_PREFIX}{code}",
		handoff,
		expires_in_sec=CHECKOUT_CODE_SECONDS + CHECKOUT_SIGN_IN_SECONDS,
	)
	query = urlencode({"code": code, **get_localization_params()})
	return {"path": f"/api/v2/method/commera.api.storefront.cart.open_checkout?{query}"}


def get_localization_params() -> dict:
	"""The browser opens the checkout path itself, so it names the language, and the country of a
	secondary market: else the checkout pages open in the primary market."""
	params = {"_lang": frappe.local.lang}
	if country := get_localization().country:
		params["_country"] = country.upper()
	return params


def get_checkout_handoff() -> dict:
	"""The guest's cart token, or the signed-in shopper whose account cart the checkout opens."""
	if not is_guest():
		return {"user": frappe.session.user}
	if token := get_guest_cart_token():
		return {"token": token}
	frappe.throw(_("Send the cart token to start a storefront checkout."))


@rate_limited_guest_api("GET", limit=60, seconds=60)
def open_checkout(code: str):
	"""Send the browser on with a checkout code. It writes nothing, so a link preview cannot use the code up."""
	handoff = get_checkout_code(f"{CHECKOUT_CODE_PREFIX}{cstr(code)}")
	if not handoff:
		return redirect(url("/cart"))
	if "user" in handoff:
		return open_account_checkout(handoff)
	redirect(get_handoff_page_url(code))


@rate_limited_guest_api("POST", limit=60, seconds=60)
def claim_checkout_cart(code: str):
	"""Move a guest checkout code's cart to this guest browser, then go on to checkout."""
	if not is_guest():
		return redirect(get_handoff_page_url(code))
	key = f"{CHECKOUT_CODE_PREFIX}{cstr(code)}"
	handoff = get_checkout_code(key)
	if not handoff or "token" not in handoff:
		return redirect(url("/cart"))

	frappe.cache.delete_value(key)
	# A new token, so the storefront's copy of the old one no longer reaches the cart.
	set_guest_cart_key(sha256_hash(handoff["token"]), set_guest_cart_cookie(frappe.generate_hash(length=32)))
	redirect(get_next_url())


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=60, seconds=60 * 60, user_based=True)
def adopt_checkout_cart(code: str):
	"""Merge the guest cart of a checkout code into the signed-in shopper's cart, then go on to checkout."""
	key = f"{CHECKOUT_CODE_PREFIX}{cstr(code)}"
	handoff = get_checkout_code(key)
	if not handoff or "token" not in handoff:
		return redirect(url("/cart"))

	frappe.cache.delete_value(key)
	adopt_guest_cart(sha256_hash(handoff["token"]))
	redirect(get_next_url())


def get_handoff_page_url(code: str) -> str:
	"""In the request's market. The page forwards `_lang` and `_country` to its form's POST."""
	params = {key: value for key, value in frappe.form_dict.items() if key not in ("cmd", "csrf_token")}
	return f"{url('/storefront-cart')}?{urlencode({**params, 'code': code})}"


def get_checkout_code(key: str) -> dict | None:
	handoff = frappe.cache.get_value(key)
	if handoff and handoff["expires_at"] > time.time():
		return handoff
	return None


def open_account_checkout(handoff: dict):
	"""Only a browser signed in as the code's user goes on to checkout. Any other browser signs in first."""
	if frappe.session.user == handoff["user"]:
		return redirect(get_next_url())
	redirect(f"/storefront-login?{urlencode({'prompt': 'login', 'redirect-to': frappe.request.full_path})}")


def redirect(location: str):
	frappe.local.response["type"] = "redirect"
	frappe.local.response["location"] = location
