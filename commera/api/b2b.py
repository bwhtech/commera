import frappe
from frappe import _
from frappe.rate_limiter import rate_limit
from frappe.utils.data import cint, cstr, flt

from commera.api.payments import cart_write_lock, save_cart_quotation, validate_cart_is_not_in_checkout
from commera.api.permission import has_app_permission
from commera.b2b.accounts import apply_for_b2b_account, get_customer_credit_summary
from commera.b2b.pricing import get_item_moqs, get_volume_pricing_tiers
from commera.b2b.quotes import (
	accept_buyer_quote,
	decline_buyer_quote,
	get_buyer_quote,
	list_buyer_quotes,
	submit_quote_request,
)
from commera.b2b.settings import get_b2b_context as _get_b2b_context
from commera.b2b.settings import is_approved_b2b_buyer, is_b2b_enabled
from commera.core import get_party
from commera.localization.market_prices import MarketPrices
from commera.sdk.cart import get_open_cart_quotation
from commera.utils import get_available_stocks, get_item_images, get_quantity_available


# Storefront B2B context for guests and signed-in buyers; read-only and rate limited.
@frappe.whitelist(allow_guest=True, methods=["GET"])  # nosemgrep: guest-whitelisted-method
@rate_limit(limit=300, seconds=60)
def get_b2b_context() -> dict:
	ctx = _get_b2b_context()
	if ctx.get("is_approved_buyer"):
		party = get_party(create=False)
		if party:
			ctx["credit"] = get_customer_credit_summary(party.name)
	return ctx


# Self-serve wholesale account registration; creates a Pending/Approved Company Customer.
@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep: guest-whitelisted-method
@rate_limit(limit=10, seconds=60 * 60)
def apply_for_b2b(
	company_name: str,
	contact_name: str,
	email: str | None = None,
	phone: str | None = None,
	tax_id: str | None = None,
	notes: str | None = None,
) -> dict:
	return apply_for_b2b_account(
		company_name=company_name,
		contact_name=contact_name,
		email=email,
		phone=phone,
		tax_id=tax_id,
		notes=notes,
	)


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=60, seconds=60 * 60)
def set_checkout_po_number(po_no: str | None = None) -> dict:
	"""Attach or clear a Purchase Order number on the buyer's open checkout cart."""
	if frappe.session.user == "Guest":
		raise frappe.PermissionError
	if not is_b2b_enabled():
		frappe.throw(_("B2B mode is not enabled for this store."))
	quotation = get_open_cart_quotation()
	if not quotation:
		frappe.throw(_("Enter your address first."), frappe.DoesNotExistError)
	clean_po = cstr(po_no).strip()[:140]
	with cart_write_lock(quotation):
		validate_cart_is_not_in_checkout(quotation.name)
		quotation.custom_b2b_po_no = clean_po or None
		save_cart_quotation(quotation)
	return {"po_no": clean_po}


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=30, seconds=60 * 60)
def submit_quote(
	po_no: str | None = None,
	needed_by: str | None = None,
	buyer_note: str | None = None,
	shipping_address: str | None = None,
	lines: list | str | None = None,
) -> dict:
	return submit_quote_request(
		lines=lines,
		po_no=po_no,
		needed_by=needed_by,
		buyer_note=buyer_note,
		shipping_address=shipping_address,
	)


@frappe.whitelist(methods=["GET"])
@rate_limit(limit=120, seconds=60)
def list_quotes(page: int = 1, page_size: int = 20) -> dict:
	return list_buyer_quotes(page=page, page_size=page_size)


@frappe.whitelist(methods=["GET"])
@rate_limit(limit=120, seconds=60)
def get_quote(quote_name: str) -> dict:
	return get_buyer_quote(cstr(quote_name))


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=30, seconds=60 * 60)
def accept_quote(quote_name: str, po_no: str | None = None) -> dict:
	return accept_buyer_quote(cstr(quote_name), po_no=po_no)


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=30, seconds=60 * 60)
def decline_quote(quote_name: str, reason: str | None = None) -> dict:
	return decline_buyer_quote(cstr(quote_name), reason=reason)


@frappe.whitelist(methods=["GET"])
@rate_limit(limit=120, seconds=60)
def get_quick_order_items(query: str | None = None, page: int = 1, page_size: int = 24) -> dict:
	"""Flat SKU catalog table for the B2B Quick Order Pad with wholesale prices, stock, and MOQ."""
	if frappe.session.user == "Guest":
		raise frappe.PermissionError
	if not is_b2b_enabled():
		frappe.throw(_("B2B mode is not enabled for this store."))
	if not (is_approved_b2b_buyer() or has_app_permission()):
		frappe.throw(_("Your B2B account must be approved to use Quick Order."), frappe.PermissionError)

	page = max(cint(page), 1)
	page_size = min(max(cint(page_size), 1), 50)
	search = cstr(query).strip()

	csi = frappe.qb.DocType("Color Size Item")
	sav = frappe.qb.DocType("Style Attribute Variant")
	item = frappe.qb.DocType("Item")

	base_q = (
		frappe.qb.from_(csi)
		.join(sav)
		.on((sav.name == csi.parent) & (csi.parenttype == "Style Attribute Variant"))
		.join(item)
		.on(item.name == csi.item_code)
		.where((sav.is_published == 1) & (item.disabled == 0))
	)
	if search:
		pattern = f"%{search}%"
		base_q = base_q.where(
			item.name.like(pattern)
			| item.item_name.like(pattern)
			| sav.display_name.like(pattern)
			| item.brand.like(pattern)
		)

	rows = (
		base_q.select(
			csi.item_code,
			csi.size,
			sav.name.as_("variant_id"),
			sav.display_name,
			sav.route,
			sav.attribute_value,
			item.item_name,
			item.brand,
		)
		.orderby(item.item_name)
		.orderby(csi.item_code)
		.limit(page_size + 1)
		.offset((page - 1) * page_size)
		.run(as_dict=True)
	)
	has_more = len(rows) > page_size
	rows = rows[:page_size]
	if not rows:
		return {
			"items": [],
			"currency": MarketPrices.current().currency,
			"page": page,
			"page_size": page_size,
			"has_more": False,
		}

	codes = [row.item_code for row in rows]
	prices = MarketPrices.current()
	sale_rates, compare_at_rates = prices.get_base_rates(codes)
	warehouse = frappe.get_cached_value("Commera Settings", "Commera Settings", "ecommerce_warehouse")
	stocks = get_available_stocks(codes, warehouse) if warehouse else {}
	images = get_item_images(codes)
	moqs = get_item_moqs(codes)
	tiers = get_volume_pricing_tiers(codes, currency=prices.currency)

	items = []
	for row in rows:
		rate = prices.price(sale_rates.get(row.item_code), compare_at_rates.get(row.item_code))
		if rate is None:
			continue
		stock = stocks.get(row.item_code, {})
		items.append(
			{
				"item_code": row.item_code,
				"title": row.display_name or row.item_name,
				"variant_label": " / ".join(
					part for part in (row.attribute_value, row.size) if part and part != "Standard"
				),
				"brand": row.brand or "",
				"handle": row.route,
				"image": images.get(row.item_code),
				"price": flt(rate),
				"compare_at_price": prices.compare_at(rate, compare_at_rates.get(row.item_code)),
				"currency": prices.currency,
				"min_order_qty": cint(moqs.get(row.item_code, 1)) or 1,
				"volume_pricing": tiers.get(row.item_code, []),
				"available": bool(stock.get("in_stock")),
				"quantity_available": get_quantity_available(stock),
			}
		)

	return {
		"items": items,
		"currency": prices.currency,
		"page": page,
		"page_size": page_size,
		"has_more": has_more,
	}
