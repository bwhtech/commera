import hashlib
import hmac
from urllib.parse import urlencode, urljoin

import frappe
from frappe import _
from frappe.utils import add_to_date, cint, cstr, flt, now_datetime, validate_email_address
from frappe.utils.password import get_encryption_key

from commera.abandoned_checkout.tracker import (
	ABANDONED_CHECKOUT_DOCTYPE,
	find_recent_order_for_checkout,
	set_checkout_recovered,
)
from commera.catalog.images import get_item_images
from commera.catalog.stock import get_available_stocks
from commera.checkout.guest import is_guest
from commera.checkout.stock import get_cart_prices
from commera.commera.doctype.commera_cart.commera_cart import get_session_cart
from commera.discounts.doctype.commera_discount.commera_discount import DiscountCodeError
from commera.localization import StorefrontLanguages, url
from commera.localization.market_prices import MarketPrices
from commera.localization.markets import StorefrontMarkets
from commera.orders.access import get_order_email_origin
from commera.sdk.lines import LineProducts

ABANDONED_RECOVERY_EMAIL_GROUP = "Abandoned Checkout Recovery"
NEWSLETTER_EMAIL_GROUP = "Newsletter"
AUDIENCE_SUBSCRIBERS = "Email Subscribers"
AUDIENCE_ANYONE = "Anyone"
VALID_AUDIENCES = (AUDIENCE_SUBSCRIBERS, AUDIENCE_ANYONE)
DUPLICATE_SEND_WINDOW_HOURS = 24
MAX_EMAIL_LINE_ITEMS = 5
UNSUBSCRIBE_SCOPE = "abandoned_checkout_unsubscribe"


def get_recovery_url(checkout, *, include_utm: bool = True) -> str:
	token = checkout.get("recovery_token")
	if not token:
		token = frappe.generate_hash(length=32)
		checkout.db_set("recovery_token", token, update_modified=False)
	language = resolve_language_code(checkout.get("language"))
	params = {"token": token}
	if include_utm:
		params.update(
			{
				"utm_source": "commera",
				"utm_medium": "email",
				"utm_campaign": "abandoned_checkout",
			}
		)
	path = f"/{language}/cart/recover?{urlencode(params)}"
	return urljoin(get_order_email_origin(), path)


def get_unsubscribe_url(email: str, language: str | None = None) -> str:
	normalized = cstr(email).strip().lower()
	lang_code = resolve_language_code(language)
	params = {"email": normalized, "token": sign_unsubscribe_token(normalized)}
	path = f"/{lang_code}/abandoned-checkout-unsubscribe?{urlencode(params)}"
	return urljoin(get_order_email_origin(), path)


def sign_unsubscribe_token(email: str) -> str:
	secret = cstr(get_encryption_key()).encode()
	message = f"{UNSUBSCRIBE_SCOPE}:{cstr(email).strip().lower()}".encode()
	return hmac.new(secret, message, hashlib.sha256).hexdigest()


def verify_unsubscribe_token(email: str, token: str) -> bool:
	normalized = cstr(email).strip().lower()
	if not normalized or not token:
		return False
	expected = sign_unsubscribe_token(normalized)
	return hmac.compare_digest(cstr(token).strip().encode(), expected.encode())


def is_recovery_unsubscribed(email: str) -> bool:
	normalized = cstr(email).strip().lower()
	if not normalized:
		return False
	return bool(
		frappe.db.exists(
			"Email Group Member",
			{
				"email_group": ABANDONED_RECOVERY_EMAIL_GROUP,
				"email": normalized,
				"unsubscribed": 1,
			},
		)
	)


def is_email_subscribed(email: str) -> bool:
	normalized = cstr(email).strip().lower()
	if not normalized:
		return False
	return bool(
		frappe.db.exists(
			"Email Group Member",
			{
				"email_group": NEWSLETTER_EMAIL_GROUP,
				"email": normalized,
				"unsubscribed": 0,
			},
		)
	)


def unsubscribe_recovery_email(email: str):
	normalized = cstr(email).strip().lower()
	if not normalized or not validate_email_address(normalized):
		frappe.throw(_("Enter a valid email address."))
	if not frappe.db.exists("Email Group", ABANDONED_RECOVERY_EMAIL_GROUP):
		# Auto-create the recovery opt-out group on first self-unsubscribe.
		frappe.get_doc({"doctype": "Email Group", "title": ABANDONED_RECOVERY_EMAIL_GROUP}).insert(
			ignore_permissions=True
		)
	member = frappe.db.get_value(
		"Email Group Member",
		{"email_group": ABANDONED_RECOVERY_EMAIL_GROUP, "email": normalized},
		"name",
	)
	if member:
		frappe.db.set_value("Email Group Member", member, "unsubscribed", 1)
	else:
		# Verified by signed HMAC token before calling this helper.
		frappe.get_doc(
			{
				"doctype": "Email Group Member",
				"email_group": ABANDONED_RECOVERY_EMAIL_GROUP,
				"email": normalized,
				"unsubscribed": 1,
			}
		).insert(ignore_permissions=True)


def get_checkout_by_token(token: str | None):
	cleaned = cstr(token).strip()
	if not cleaned:
		return None
	name = frappe.db.get_value(ABANDONED_CHECKOUT_DOCTYPE, {"recovery_token": cleaned}, "name")
	if not name:
		return None
	checkout = frappe.get_doc(ABANDONED_CHECKOUT_DOCTYPE, name)
	if not hmac.compare_digest(cstr(checkout.recovery_token).encode(), cleaned.encode()):
		return None
	return checkout


def get_live_recovery_items(checkout) -> tuple[list[dict], float, str]:
	"""Revalidate checkout lines against live catalogue availability, stock, and prices."""
	requested_quantities = {}
	for row in checkout.lines:
		if cint(row.qty) > 0:
			requested_quantities[row.item_code] = requested_quantities.get(row.item_code, 0) + cint(row.qty)
	prices = get_checkout_prices(checkout)
	currency = prices.currency
	if not requested_quantities:
		return [], 0.0, currency

	live_lines = get_sellable_recovery_lines(requested_quantities, prices)
	if not live_lines:
		return [], 0.0, currency

	item_codes = [line["item_code"] for line in live_lines]
	images = get_item_images(item_codes)
	items = []
	total = 0.0
	for line in live_lines:
		item_code = line["item_code"]
		qty = cint(line["qty"])
		price = flt(line["price"])
		amount = price * qty
		default_price = flt(line.get("default_price"))
		was_amount = default_price * qty if default_price > price else None
		total += amount
		image = images.get(item_code)
		items.append(
			{
				"item_code": item_code,
				"item_name": line["title"],
				"variant": line.get("size") or None,
				"qty": str(qty),
				"amount": amount,
				"was_amount": was_amount,
				"image": urljoin(get_order_email_origin(), image) if image else None,
			}
		)
	return items, total, currency


def get_checkout_prices(checkout) -> MarketPrices:
	"""The prices of the market the shopper checked out in, else the primary market's once it is gone."""
	markets = StorefrontMarkets.load(include_hidden=True)
	return MarketPrices.of(markets.find(checkout.get("market")) or markets.primary)


def get_suppression_reason(
	checkout, audience: str = AUDIENCE_SUBSCRIBERS, *, allow_resend: bool = False
) -> str | None:
	"""Evaluate Shopify-parity recovery suppression rules before delivering an email."""
	if checkout.status != "Abandoned":
		return _("Checkout is no longer abandoned.")
	if not allow_resend and checkout.recovery_email_status == "Sent":
		return _("Recovery email already sent.")
	if not checkout.email or not validate_email_address(checkout.email):
		return _("Missing or invalid email address.")
	if is_recovery_unsubscribed(checkout.email):
		return _("Shopper unsubscribed from recovery emails.")
	if audience == AUDIENCE_SUBSCRIBERS and not is_email_subscribed(checkout.email):
		return _("Shopper is not subscribed to email marketing.")
	if recent_order := find_recent_order_for_checkout(checkout):
		set_checkout_recovered(checkout, recent_order)
		return _("Order already placed.")
	if not allow_resend and has_recent_recovery_send(checkout):
		return _("Recovery email already sent recently.")

	live_items, live_total, _currency = get_live_recovery_items(checkout)
	if not live_items:
		return _("No items remain in stock.")
	if flt(live_total) <= 0:
		return _("Cart has no payable total.")
	return None


def has_recent_recovery_send(checkout) -> bool:
	filters = {
		"email": checkout.email,
		"name": ("!=", checkout.name),
		"recovery_email_status": "Sent",
		"recovery_email_sent_at": (
			">=",
			add_to_date(now_datetime(), hours=-DUPLICATE_SEND_WINDOW_HOURS),
		),
	}
	if checkout.user:
		# A guest may have typed this shopper's email, which must not hold back the shopper's own email.
		filters["user"] = checkout.user
	return bool(frappe.db.exists(ABANDONED_CHECKOUT_DOCTYPE, filters))


def restore_checkout_cart(token: str, forwarded_params: dict | None = None) -> str:
	"""Restore an abandoned checkout's live in-stock items into the caller's session cart."""
	checkout = get_checkout_by_token(token)
	if not checkout or checkout.status == "Expired":
		return url("/cart")
	if checkout.status == "Recovered":
		return url("/account/orders") if not is_guest() else url("/cart")

	requested_quantities = {}
	for row in checkout.lines:
		if cint(row.qty) > 0:
			requested_quantities[row.item_code] = requested_quantities.get(row.item_code, 0) + cint(row.qty)
	attributes_by_item = {row.item_code: row.attributes for row in checkout.lines if row.attributes}
	live_lines = get_sellable_recovery_lines(requested_quantities)
	if not live_lines:
		return url("/cart")

	cart = get_session_cart(create=True)
	existing_quantities = {}
	for row in cart.lines:
		existing_quantities[row.item_code] = existing_quantities.get(row.item_code, 0) + cint(row.qty)
	lines_to_add = []
	for line in live_lines:
		item_code = line["item_code"]
		needed = cint(line["qty"]) - existing_quantities.get(item_code, 0)
		if needed > 0:
			lines_to_add.append(
				{
					"item_code": item_code,
					"qty": needed,
					"attributes": attributes_by_item.get(item_code),
					"selected": 1,
				}
			)
	if lines_to_add:
		cart.add_lines(lines_to_add)
	cart.cap_at_stock()
	reapply_discount_codes(cart, checkout.discount_codes)
	# Shopper restoring their own cart from a recovery link.
	cart.save(ignore_permissions=True)

	frappe.db.set_value(
		ABANDONED_CHECKOUT_DOCTYPE,
		checkout.name,
		{
			"recovery_clicks": cint(checkout.recovery_clicks) + 1,
			"last_activity_at": now_datetime(),
		},
		update_modified=False,
	)

	query = {
		key: cstr(value)
		for key, value in (forwarded_params or {}).items()
		if key.startswith("utm_") and value
	}
	if is_guest() and checkout.email:
		query["checkout[email]"] = checkout.email
	target = url("/cart/checkout")
	return f"{target}?{urlencode(query)}" if query else target


def reapply_discount_codes(cart, raw_codes: str | None):
	for code in (line.strip() for line in cstr(raw_codes).splitlines() if line.strip()):
		try:
			cart.add_discount_code(code)
		except (frappe.ValidationError, DiscountCodeError):
			frappe.clear_last_message()


def resolve_language_code(language: str | None) -> str:
	languages = StorefrontLanguages.load()
	resolved = languages.find(language) or languages.default
	return resolved.code.lower()


def get_sellable_recovery_lines(
	requested_quantities: dict[str, int], prices: MarketPrices | None = None
) -> list[dict]:
	if not requested_quantities:
		return []
	color_size_item = frappe.qb.DocType("Color Size Item")
	style_attribute_variant = frappe.qb.DocType("Style Attribute Variant")
	item = frappe.qb.DocType("Item")
	rows = (
		frappe.qb.from_(color_size_item)
		.join(style_attribute_variant)
		.on(style_attribute_variant.name == color_size_item.parent)
		.join(item)
		.on(item.name == color_size_item.item_code)
		.select(color_size_item.item_code, color_size_item.size, item.item_name)
		.where(
			(color_size_item.parenttype == "Style Attribute Variant")
			& color_size_item.item_code.isin(list(requested_quantities))
			& (style_attribute_variant.is_published == 1)
			& (item.disabled == 0)
		)
		.run(as_dict=True)
	)
	if not rows:
		return []
	row_by_code = {row.item_code: row for row in rows}
	warehouse = frappe.get_cached_value("Commera Settings", "Commera Settings", "ecommerce_warehouse")
	stock_by_code = get_available_stocks(list(row_by_code), warehouse)
	products = LineProducts(list(row_by_code))
	price_by_code = get_cart_prices(list(row_by_code), prices or MarketPrices.current())

	lines = []
	for item_code, requested_qty in requested_quantities.items():
		row = row_by_code.get(item_code)
		if not row:
			continue
		stock_detail = stock_by_code.get(item_code, {})
		in_stock_qty = requested_qty if stock_detail.get("unlimited") else cint(stock_detail.get("stock_qty"))
		if in_stock_qty < 1:
			continue
		default_price, price = price_by_code[item_code]
		if price is None:
			continue
		lines.append(
			{
				"item_code": item_code,
				"size": row.size,
				"title": products.get_title(item_code, row.item_name),
				"qty": min(requested_qty, in_stock_qty),
				"price": price,
				"default_price": default_price,
			}
		)
	return lines
