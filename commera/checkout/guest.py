import re

import frappe
from frappe import _
from frappe.utils.data import add_to_date, cint, now_datetime, sha256_hash

GUEST_CART_COOKIE = "commera_guest_cart"
GUEST_CART_COOKIE_MAX_AGE = 30 * 24 * 60 * 60
# How long the cart token still opens the confirmation of the order it placed. The order link outlives it.
GUEST_CONFIRMATION_HOURS = 24
# Headless storefronts keep the token themselves and send it on each server-to-server call.
CART_TOKEN_HEADER = "X-Commera-Cart-Token"
CART_TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_-]{32,128}")
# Only the storefront API takes the header, so a page or another method a browser opens never acts on it.
STOREFRONT_API_PATH = re.compile(r"/api/(v[12]/)?method/commera\.api\.storefront\.")


def is_guest() -> bool:
	return frappe.session.user == "Guest"


def is_guest_checkout_enabled() -> bool:
	return bool(cint(frappe.get_cached_value("Commera Settings", "Commera Settings", "allow_guest_checkout")))


def validate_guest_checkout_enabled():
	if not is_guest_checkout_enabled():
		raise frappe.PermissionError(_("Please sign in to check out."))


def get_guest_cart_token() -> str | None:
	request = getattr(frappe.local, "request", None)
	if not request:
		return None
	if (token := request.headers.get(CART_TOKEN_HEADER)) and STOREFRONT_API_PATH.match(request.path):
		validate_cart_token(token)
		return token
	# A malformed cookie is no cart: ignore it, so a fresh token replaces it.
	cookie = request.cookies.get(GUEST_CART_COOKIE)
	return cookie if cookie and CART_TOKEN_PATTERN.fullmatch(cookie) else None


def validate_cart_token(token: str):
	if not CART_TOKEN_PATTERN.fullmatch(token):
		frappe.throw(_("A cart token is 32 to 128 letters, digits, hyphens or underscores."))


def get_guest_cart_key() -> str | None:
	token = get_guest_cart_token()
	return sha256_hash(token) if token else None


def set_guest_cart_cookie(token: str | None = None) -> str:
	"""Keep the given or the browser's cart token, or issue one, and return the key the cart is stored under."""
	token = token or get_guest_cart_token() or frappe.generate_hash(length=32)
	request = getattr(frappe.local, "request", None)
	frappe.local.cookie_manager.set_cookie(
		GUEST_CART_COOKIE,
		token,
		max_age=GUEST_CART_COOKIE_MAX_AGE,
		httponly=True,
		samesite="Lax",
		secure=bool(request and request.is_secure),
	)
	return sha256_hash(token)


def clear_guest_cart_cookie():
	frappe.local.cookie_manager.delete_cookie(GUEST_CART_COOKIE)


def get_guest_cart_name(cart_key: str | None = None) -> str | None:
	cart_key = cart_key or get_guest_cart_key()
	if not cart_key:
		return None
	return frappe.db.get_value(
		"Quotation",
		{"custom_guest_cart_key": cart_key, "order_type": "Shopping Cart", "docstatus": 0},
		"name",
		order_by="modified desc",
	)


def is_guest_cart(quotation_name: str | None) -> bool:
	# Not limited to drafts: the confirmation page asks about the cart after checkout has submitted it.
	cart_key = get_guest_cart_key()
	if (
		not cart_key
		or not quotation_name
		or not frappe.db.exists("Quotation", {"name": quotation_name, "custom_guest_cart_key": cart_key})
	):
		return False
	ordered_on = frappe.db.get_value(
		"Sales Order Item", {"prevdoc_docname": quotation_name}, "creation", order_by="creation asc"
	)
	return not ordered_on or ordered_on >= add_to_date(now_datetime(), hours=-GUEST_CONFIRMATION_HOURS)


def set_guest_checkout_key(cart_key: str, new_cart_key: str):
	"""Move the guest's checkouts to another key, so the old cart token opens none of them."""
	for doctype, fieldname in (
		("Quotation", "custom_guest_cart_key"),
		("Commera Abandoned Checkout", "cart_key"),
	):
		frappe.db.set_value(doctype, {fieldname: cart_key}, fieldname, new_cart_key, update_modified=False)


def retire_guest_cart_key(quotation_names: list[str]):
	if quotation_names:
		frappe.db.set_value(
			"Quotation",
			{"name": ("in", quotation_names), "custom_guest_cart_key": ("is", "set")},
			"custom_guest_cart_key",
			get_unused_cart_key(),
			update_modified=False,
		)


def get_unused_cart_key() -> str:
	"""A key no cart token opens. The cart must keep one, as it marks the cart and its order as a guest's."""
	return sha256_hash(frappe.generate_hash(length=32))
