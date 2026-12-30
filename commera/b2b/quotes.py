"""Wholesale quotes backed by submitted ERPNext Sales Quotations (`order_type="Sales"`)."""

from copy import deepcopy
from functools import partial

import frappe
from bwh_payments_core.currency import to_minor_units
from erpnext.accounts.party import render_address
from frappe import _
from frappe.translate import print_language
from frappe.utils import add_days, cint, cstr, flt, fmt_money, getdate, nowdate
from frappe.utils.data import sha256_hash

from commera.analytics.events import log_purchase, set_attribution_fields
from commera.b2b.settings import (
	get_wholesale_customer,
	is_b2b_enabled,
	is_b2b_quotes_enabled,
)
from commera.catalog.images import get_item_images
from commera.checkout.addresses import validate_store_pickup
from commera.checkout.approval import (
	COD_TOTAL_TTL_SECONDS,
	REVIEWED_CHECKOUT_FIELD,
	REVIEWED_TOTAL_FIELD,
	get_checkout_version,
	get_cod_total_key,
	save_cod_review,
)
from commera.checkout.charges import (
	CART_CHARGE_FIELD,
	add_cod_charge,
	get_charge_amount,
	get_cod_charge,
	keep_shipping_rule_last,
)
from commera.checkout.cod import COD_PAYMENT_MODE, get_charge_account_head, is_cod
from commera.checkout.item_price_guard import skip_auto_item_price
from commera.checkout.paid_checkout import (
	ADDRESS_TEXT,
	keep_accepted_addresses,
	keep_accepted_checkout,
	normalize,
	note_checkout_changes,
)
from commera.checkout.placement import (
	copy_purchase_order,
	get_confirmation_url,
	get_order_shopper,
	invoice_settled_order,
	record_checkout_purchase,
	set_delivery_date,
	stamp_order_owner,
)
from commera.checkout.prices import apply_market, get_document_market, price_regular_lines
from commera.checkout.quotation import fix_payment_schedule_dates
from commera.checkout.refusals import CheckoutPriceChangedError, refuse_paid_cart, refuse_payment
from commera.checkout.session import (
	get_pending_cart_payment_requests,
	recheck_cart_checkout,
	release_cart_payment_requests,
	validate_cart_is_not_in_checkout,
	validate_store_gst_address,
)
from commera.checkout.stock import MAX_CART_LINES, validate_items_listed, validate_stock_available
from commera.checkout.taxes import apply_market_taxes
from commera.checkout.totals import get_checkout_summary, get_payable_total
from commera.commera.doctype.commera_cart.commera_cart import (
	clear_ordered_cart,
	get_max_line_quantity,
	get_session_cart,
	parse_attributes,
)
from commera.commera_payment_gateways.connectors import (
	get_available_payment_modes,
	is_phone_collected,
	resolve_payment_mode,
)
from commera.customers.addresses import get_country_list
from commera.customers.party import get_user_email
from commera.events.outbox import fire_event
from commera.localization.address_countries import AddressCountries
from commera.localization.market_prices import MarketPrices
from commera.orders.access import get_order_link, set_order_access_key
from commera.platform import telemetry
from commera.platform.compat import _make_sales_order, get_company_account
from commera.platform.list_query import matches_condition, parse_list_conditions
from commera.platform.session import system_user_session
from commera.platform.store_config import get_store_company
from commera.sdk import STORE_ORDER_TYPE
from commera.sdk.lines import LineProducts
from commera.shipping.coverage import get_store_shipping_rule, ships_to
from commera.taxes.regional import india

DEFAULT_QUOTE_VALIDITY_DAYS = 14
CLOSED_STATUSES = ("Declined", "Superseded", "Expired")

# The admin Quotes list's sortable columns, and its filters as (row key, cast). Default keeps tab order.
QUOTE_SORTS = {
	"default": None,
	"date": "date",
	"buyer": "company_name",
	"units": "unit_count",
	"valid_till": "valid_till",
	"total": "grand_total",
}
QUOTE_FILTER_VALUES = {
	"date": ("date", getdate),
	"grand_total": ("grand_total", flt),
	"status": ("status", cstr),
}


def quote_display_id(name: str | None) -> str:
	raw = cstr(name).strip()
	if raw.startswith("SAL-QTN-"):
		return f"Q-{raw[8:]}"
	if raw.startswith("CART-"):
		return f"Q-{raw[5:]}"
	return raw


def effective_quote_status(quotation) -> str:
	if quotation.get("commera_b2b_sales_order") or quotation.get("commera_b2b_quote_status") == "Accepted":
		return "Accepted"
	status = cstr(quotation.get("commera_b2b_quote_status"))
	if status == "Superseded" or quotation.get("commera_b2b_superseded_by"):
		return "Superseded"
	if status == "Declined" or cint(quotation.docstatus) == 2:
		return "Declined"
	if status == "Quoted" or cint(quotation.docstatus) == 1:
		if quotation.valid_till and getdate(quotation.valid_till) < getdate(nowdate()):
			return "Expired"
		return "Quoted"
	return "Requested"


def is_buyer_for_quote(quotation, customer=None) -> bool:
	if not quotation or not cint(quotation.get("commera_is_b2b_quote")):
		return False
	customer = customer or get_wholesale_customer()
	if not customer or customer.get("commera_b2b_status") != "Approved":
		return False
	return quotation.quotation_to == "Customer" and quotation.party_name == customer.name


def load_buyer_quote(quote_name: str, *, for_update: bool = False):
	if not is_b2b_enabled():
		raise frappe.PermissionError
	customer = get_wholesale_customer()
	if not customer or customer.get("commera_b2b_status") != "Approved":
		raise frappe.PermissionError
	if not frappe.db.exists("Quotation", quote_name):
		frappe.throw(_("Quote not found."), frappe.DoesNotExistError)
	quotation = frappe.get_doc("Quotation", quote_name, for_update=for_update)
	if not is_buyer_for_quote(quotation, customer):
		raise frappe.PermissionError
	return quotation, customer


def get_customer_addresses(customer_name: str) -> list[dict]:
	address_names = frappe.get_all(
		"Dynamic Link",
		filters={"parenttype": "Address", "link_doctype": "Customer", "link_name": customer_name},
		pluck="parent",
	)
	if not address_names:
		return []
	return frappe.get_all(
		"Address",
		filters={"name": ("in", address_names), "disabled": 0},
		fields=[
			"name",
			"address_title",
			"address_type",
			"address_line1",
			"address_line2",
			"city",
			"state",
			"pincode",
			"country",
			"phone",
			"is_primary_address",
			"is_shipping_address",
		],
		order_by="is_primary_address desc, is_shipping_address desc, creation desc",
	)


def pick_address(addresses: list[dict], requested: str | None, flag: str) -> str | None:
	by_name = {addr.name: addr for addr in addresses}
	if requested:
		if requested not in by_name:
			raise frappe.PermissionError
		return requested
	for addr in addresses:
		if cint(addr.get(flag)):
			return addr.name
	return addresses[0].name if addresses else None


def resolve_quote_lines(lines: list[dict] | None, cart) -> list[dict]:
	"""Keep each cart line distinct so identical items with different customizations survive intact."""
	resolved = read_quote_lines(lines, cart)
	if len(resolved) > MAX_CART_LINES:
		frappe.throw(_("A cart holds at most {0} lines.").format(MAX_CART_LINES))
	max_line_quantity = get_max_line_quantity()
	if any(row["qty"] > max_line_quantity for row in resolved):
		frappe.throw(_("You can add at most {0} of an item.").format(max_line_quantity))
	validate_items_listed(row["item_code"] for row in resolved)
	return resolved


def read_quote_lines(lines: list[dict] | None, cart) -> list[dict]:
	if lines is not None:
		resolved = []
		for row in lines:
			item_code = cstr(row.get("item_code")).strip()
			qty = flt(row.get("qty"))
			if not item_code or qty != cint(qty) or qty < 1:
				frappe.throw(_("Each line needs a valid item and whole quantity of at least 1."))
			attrs = parse_attributes(row.get("attributes"))
			resolved.append(
				{
					"item_code": item_code,
					"qty": cint(qty),
					"attributes": frappe.as_json(attrs, indent=None) if attrs else None,
				}
			)
		return resolved
	if not cart:
		return []
	return [
		{
			"item_code": row.item_code,
			"qty": cint(row.qty),
			"attributes": row.attributes or None,
		}
		for row in cart.get_selected_lines()
	]


def get_quote_shipping_account(company: str) -> str:
	account = frappe.get_cached_value("Commera Settings", "Commera Settings", "charge_account_head")
	if account:
		return account
	account = frappe.db.get_value(
		"Account",
		{"company": company, "is_group": 0, "account_name": ("like", "%Freight%")},
		"name",
	)
	if account:
		return account
	account = get_company_account(company, "default_income_account")
	return account or get_charge_account_head()


def set_quote_shipping_row(quotation, amount: float):
	amount = max(flt(amount), 0.0)
	quotation.commera_quote_shipping = amount
	quotation.taxes = [row for row in quotation.taxes if row.get(CART_CHARGE_FIELD) != "shipping_rule"]
	if amount > 0:
		quotation.append(
			"taxes",
			{
				"charge_type": "Actual",
				"account_head": get_quote_shipping_account(quotation.company),
				"description": _("Shipping"),
				"tax_amount": amount,
				CART_CHARGE_FIELD: "shipping_rule",
			},
		)
	keep_shipping_rule_last(quotation)
	for index, row in enumerate(quotation.taxes, start=1):
		row.idx = index


def apply_quote_taxes(quotation, *, refresh_address=False):
	market = get_document_market(quotation)
	apply_market_taxes(quotation, market, switched=refresh_address)
	if india.is_installed() and (quotation.customer_address or quotation.shipping_address_name):
		india.apply_gst_details(quotation)
	set_quote_shipping_row(quotation, flt(quotation.get("commera_quote_shipping")))
	quotation.calculate_taxes_and_totals()


def apply_line_rate(item, new_rate: float):
	"""Preserve list_rate reference while keeping ERPNext's calculated rate exact."""
	new_rate = max(flt(new_rate), 0.0)
	list_rate = flt(item.price_list_rate)
	if list_rate > 0 and new_rate <= list_rate:
		item.discount_amount = flt(list_rate - new_rate, item.precision("discount_amount"))
		item.discount_percentage = 0
		item.rate = new_rate
	else:
		item.price_list_rate = new_rate
		item.discount_amount = 0
		item.discount_percentage = 0
		item.rate = new_rate


def submit_quote_request(
	*,
	lines: list[dict] | None = None,
	po_no: str | None = None,
	needed_by: str | None = None,
	buyer_note: str | None = None,
	billing_address: str | None = None,
	shipping_address: str | None = None,
	clear_cart: bool = True,
) -> dict:
	if not is_b2b_quotes_enabled():
		raise frappe.PermissionError
	customer = get_wholesale_customer()
	if not customer or customer.get("commera_b2b_status") != "Approved":
		raise frappe.PermissionError

	po_clean = cstr(po_no).strip()
	note_clean = cstr(buyer_note).strip()
	if len(po_clean) > 140:
		frappe.throw(_("Use at most 140 characters for your PO number."))
	if len(note_clean) > 2000:
		frappe.throw(_("Use at most 2,000 characters for your note."))
	needed_date = None
	if needed_by:
		needed_date = getdate(needed_by)
		if needed_date < getdate(nowdate()):
			frappe.throw(_("Choose today or a future needed-by date."))

	user = frappe.session.user
	email = get_user_email(user)
	cart = None if lines is not None else get_session_cart(for_update=False)
	quote_lines = resolve_quote_lines(lines, cart)
	if not quote_lines:
		frappe.throw(_("Add at least one item before requesting a quote."))

	addresses = get_customer_addresses(customer.name)
	bill_addr = pick_address(addresses, cstr(billing_address).strip() or None, "is_primary_address")
	ship_addr = pick_address(addresses, cstr(shipping_address).strip() or None, "is_shipping_address")

	company = get_store_company()
	warehouse = frappe.get_cached_value("Commera Settings", "Commera Settings", "ecommerce_warehouse")
	prices = MarketPrices.current()
	contact_person = frappe.db.get_value("Contact", {"email_id": email}, "name")

	with system_user_session(), skip_auto_item_price():
		quotation = frappe.new_doc("Quotation")
		quotation.quotation_to = "Customer"
		quotation.party_name = customer.name
		quotation.company = company
		quotation.order_type = "Sales"
		quotation.ignore_pricing_rule = 1
		quotation.contact_email = email
		quotation.contact_person = contact_person
		quotation.valid_till = add_days(nowdate(), DEFAULT_QUOTE_VALIDITY_DAYS)
		quotation.commera_is_b2b_quote = 1
		quotation.commera_is_wholesale = 1
		quotation.commera_b2b_quote_status = "Requested"
		quotation.commera_b2b_po_no = po_clean or None
		quotation.commera_b2b_needed_by = needed_date
		quotation.commera_b2b_buyer_note = note_clean or None
		if bill_addr:
			quotation.customer_address = bill_addr
		if ship_addr:
			quotation.shipping_address_name = ship_addr

		apply_market(quotation, prices)
		for row in quote_lines:
			quotation.append(
				"items",
				{
					"item_code": row["item_code"],
					"qty": flt(row["qty"]),
					"warehouse": warehouse,
					"custom_line_attributes": row["attributes"],
				},
			)
		# Keep unpriced wholesale items at 0 so the merchant can supply a custom quote rate.
		price_regular_lines(quotation, prices)
		quotation.flags.ignore_permissions = True
		quotation.run_method("set_missing_values")
		for item in quotation.items:
			if flt(item.price_list_rate) > 0 and flt(item.rate) <= 0:
				item.rate = flt(item.price_list_rate)
		validate_store_gst_address(quotation)
		apply_quote_taxes(quotation)
		quotation.insert(ignore_permissions=True)
		quotation.db_set("owner", user, update_modified=False)

	if clear_cart and cart:
		clear_ordered_cart(quotation, user)

	return format_quote_detail(quotation, for_buyer=True)


def get_revision_changes(quotation) -> dict | None:
	prev_name = quotation.get("amended_from")
	if not prev_name or not frappe.db.exists("Quotation", prev_name):
		return None
	prev = frappe.get_doc("Quotation", prev_name)
	prev_by_key = {}
	for row in prev.items:
		key = (row.item_code, cstr(row.get("custom_line_attributes")))
		prev_by_key.setdefault(key, []).append(row)

	line_diffs = []
	for row in quotation.items:
		key = (row.item_code, cstr(row.get("custom_line_attributes")))
		old_row = prev_by_key.get(key, []).pop(0) if prev_by_key.get(key) else None
		if not old_row:
			line_diffs.append({"item_code": row.item_code, "item_name": row.item_name, "kind": "added"})
			continue
		if flt(old_row.rate) != flt(row.rate) or flt(old_row.qty) != flt(row.qty):
			line_diffs.append(
				{
					"item_code": row.item_code,
					"item_name": row.item_name,
					"kind": "changed",
					"old_rate": flt(old_row.rate),
					"new_rate": flt(row.rate),
					"old_qty": flt(old_row.qty),
					"new_qty": flt(row.qty),
				}
			)
	old_total = flt(get_charge_amount(prev))
	new_total = flt(get_charge_amount(quotation))
	return {
		"previous_name": prev.name,
		"previous_display_id": quote_display_id(prev.name),
		"old_total": old_total,
		"new_total": new_total,
		"delta": flt(new_total - old_total, quotation.precision("grand_total")),
		"lines": line_diffs,
	}


def get_latest_quote_in_chain(quote_name: str) -> str:
	current = quote_name
	seen = {current}
	while nxt := frappe.db.get_value("Quotation", current, "commera_b2b_superseded_by"):
		if nxt in seen:
			break
		seen.add(nxt)
		current = nxt
	return current


def format_address_summary(address_name: str | None) -> dict | None:
	if not address_name or not frappe.db.exists("Address", address_name):
		return None
	addr = frappe.db.get_value(
		"Address",
		address_name,
		["name", "address_title", "address_line1", "address_line2", "city", "state", "pincode", "country"],
		as_dict=True,
	)
	if not addr:
		return None
	parts = [addr.address_line1, addr.address_line2, addr.city, addr.state, addr.pincode, addr.country]
	return {
		"name": addr.name,
		"title": addr.address_title or addr.address_line1 or addr.name,
		"lines": [part for part in parts if cstr(part).strip()],
	}


def format_quote_detail(quotation, *, for_buyer: bool = False) -> dict:
	status = effective_quote_status(quotation)
	item_codes = [row.item_code for row in quotation.items]
	products = LineProducts(item_codes)
	images = get_item_images(item_codes)

	formatted_items = []
	total_savings = 0.0
	for row in quotation.items:
		list_rate = flt(row.price_list_rate)
		rate = flt(row.rate)
		qty = flt(row.qty)
		if list_rate > rate:
			total_savings += (list_rate - rate) * qty
		formatted_items.append(
			{
				"name": row.name,
				"item_code": row.item_code,
				"title": products.get_title(row.item_code, row.item_name),
				"image": images.get(row.item_code),
				"qty": cint(qty) if qty == cint(qty) else qty,
				"list_rate": list_rate,
				"rate": rate,
				"amount": flt(row.amount),
				"attributes": parse_attributes(row.get("custom_line_attributes")),
			}
		)

	summary = get_checkout_summary(quotation)
	sales_order = quotation.get("commera_b2b_sales_order") or None
	order_link = None
	if sales_order and frappe.db.exists("Sales Order", sales_order):
		order_link = get_order_link(frappe.get_doc("Sales Order", sales_order))

	superseded_by = quotation.get("commera_b2b_superseded_by") or None
	latest_quote = None
	if superseded_by:
		latest_name = get_latest_quote_in_chain(quotation.name)
		latest_doc = frappe.db.get_value(
			"Quotation", latest_name, ["name", "docstatus", "commera_b2b_quote_status"], as_dict=True
		)
		if latest_doc:
			latest_quote = {
				"name": latest_doc.name,
				"display_id": quote_display_id(latest_doc.name),
				"ready": cint(latest_doc.docstatus) == 1
				and latest_doc.commera_b2b_quote_status in ("Quoted", "Accepted"),
			}

	company_name = (
		frappe.db.get_value("Customer", quotation.party_name, "commera_b2b_company_name")
		or quotation.customer_name
		or quotation.party_name
	)
	require_po = bool(cint(frappe.get_cached_doc("Commera Settings").get("b2b_require_po_number")))
	can_edit = (not for_buyer) and status == "Requested" and cint(quotation.docstatus) == 0
	can_send = can_edit and bool(quotation.items)
	can_revise = (
		(not for_buyer)
		and status in ("Quoted", "Expired")
		and not sales_order
		and cint(quotation.docstatus) == 1
	)
	can_decline = status in ("Requested", "Quoted") and not sales_order
	can_pay = for_buyer and status == "Quoted" and cint(quotation.docstatus) == 1 and not sales_order

	detail = {
		"name": quotation.name,
		"display_id": quote_display_id(quotation.name),
		"status": status,
		"docstatus": cint(quotation.docstatus),
		"customer": quotation.party_name,
		"customer_name": quotation.customer_name or quotation.party_name,
		"company_name": company_name,
		"contact_email": quotation.contact_email or "",
		"date": cstr(quotation.transaction_date),
		"valid_till": cstr(quotation.valid_till) if quotation.valid_till else None,
		"needed_by": cstr(quotation.get("commera_b2b_needed_by"))
		if quotation.get("commera_b2b_needed_by")
		else None,
		"po_no": quotation.get("commera_b2b_po_no") or "",
		"require_po": require_po,
		"buyer_note": quotation.get("commera_b2b_buyer_note") or "",
		"merchant_note": quotation.get("commera_b2b_merchant_note") or "",
		"currency": quotation.currency,
		"shipping_charge": flt(summary.get("shipping")),
		"subtotal": flt(summary.get("subtotal")),
		"savings": flt(total_savings, quotation.precision("grand_total")),
		"tax": flt(
			sum(flt(row.get("amount")) for row in summary.get("taxes") or []),
			quotation.precision("grand_total"),
		),
		"grand_total": flt(summary.get("total")),
		"summary": summary,
		"billing_address": format_address_summary(quotation.customer_address),
		"shipping_address": format_address_summary(quotation.shipping_address_name),
		"is_estimate": not (quotation.customer_address or quotation.shipping_address_name),
		"sales_order": sales_order,
		"order_link": order_link,
		"superseded_by": superseded_by,
		"latest_quote": latest_quote,
		"revision": get_revision_changes(quotation),
		"can_edit": can_edit,
		"can_send": can_send,
		"can_revise": can_revise,
		"can_decline": can_decline,
		"can_pay": can_pay,
		"items": formatted_items,
	}
	if for_buyer and can_pay:
		detail["checkout"] = get_buyer_quote_payment_context(quotation)
	return detail


def get_quote_address_countries(quotation):
	options = AddressCountries.of(get_document_market(quotation)).within(get_country_list())
	rule = get_store_shipping_rule()
	if rule and not quotation.shipping_address_name:
		covered = {row.country for row in frappe.get_cached_doc("Shipping Rule", rule).countries}
		if covered:
			return [row for row in options if row["name"] in covered]
	return options


def has_address_fields(address):
	return all(cstr(address.get(key)).strip() for key in ("address_line1", "city", "country"))


def quoted_address_unavailable(quotation, addresses):
	if quotation.custom_is_store_pickup:
		return False
	countries = AddressCountries.of(get_document_market(quotation))
	by_name = {address.name: address for address in addresses}
	for field in ADDRESS_TEXT:
		if not (name := quotation.get(field)):
			continue
		address = by_name.get(name)
		if not address or not has_address_fields(address):
			return True
		code = frappe.get_cached_value("Country", address.country, "code")
		if not code or not countries.allows(code):
			return True
		if field == "shipping_address_name" and (rule := get_store_shipping_rule()):
			if not ships_to(rule, address.country):
				return True
	return False


def get_buyer_quote_payment_context(quotation) -> dict:
	addresses = get_customer_addresses(quotation.party_name)
	if quoted_address_unavailable(quotation, addresses):
		return {
			"payment_methods": [],
			"needs_address": False,
			"saved_addresses": [],
			"address_error": _("This address is no longer available. Ask the store for a revised quote."),
		}

	from commera.checkout.gateways import get_checkout_payment_methods

	methods = [] if get_charge_amount(quotation) == 0 else get_checkout_payment_methods(quotation)
	payment_methods = []
	for mode in methods:
		title = _("Cash on delivery") if is_cod(mode) else _(mode)
		payment_methods.append(
			{
				"id": mode,
				"title": title,
				"is_cod": is_cod(mode),
				"collects_phone": (not is_cod(mode)) and is_phone_collected(mode),
			}
		)
	needs_address = not quotation.custom_is_store_pickup and not (
		quotation.customer_address and quotation.shipping_address_name
	)
	allowed = (
		{row["name"] for row in get_quote_address_countries(quotation)}
		if needs_address and addresses
		else set()
	)
	return {
		"payment_methods": payment_methods,
		"needs_address": needs_address,
		"saved_addresses": [
			{
				"name": addr.name,
				"label": ", ".join(
					part for part in (addr.address_title, addr.address_line1, addr.city, addr.country) if part
				),
			}
			for addr in addresses
			if has_address_fields(addr) and addr.country in allowed
		],
	}


def quote_row_summary(doc, items_by_parent: dict, images: dict, products: LineProducts) -> dict:
	status = effective_quote_status(doc)
	rows = items_by_parent.get(doc.name, [])
	first = rows[0] if rows else None
	company = doc.get("company_name") or doc.customer_name or doc.party_name
	return {
		"name": doc.name,
		"display_id": quote_display_id(doc.name),
		"status": status,
		"customer": doc.party_name,
		"customer_name": doc.customer_name or doc.party_name,
		"company_name": company,
		"date": cstr(doc.transaction_date),
		"valid_till": cstr(doc.valid_till) if doc.valid_till else None,
		"po_no": doc.get("commera_b2b_po_no") or None,
		"currency": doc.currency,
		"grand_total": flt(doc.rounded_total or doc.grand_total),
		"item_count": len(rows),
		"unit_count": sum(cint(row.qty) for row in rows),
		"first_item_title": products.get_title(first.item_code, first.item_name) if first else "",
		"first_item_image": images.get(first.item_code) if first else None,
		"sales_order": doc.get("commera_b2b_sales_order") or None,
		"is_revised": bool(doc.get("amended_from")),
	}


def classify_tab(status: str) -> str:
	if status == "Requested":
		return "requested"
	if status == "Quoted":
		return "quoted"
	if status == "Accepted":
		return "accepted"
	return "closed"


def hydrate_quote_rows(docs: list[dict]) -> list[dict]:
	if not docs:
		return []
	names = [doc.name for doc in docs]
	items = frappe.get_all(
		"Quotation Item",
		filters={"parent": ("in", names)},
		fields=["parent", "item_code", "item_name", "qty"],
		order_by="idx asc",
	)
	items_by_parent: dict[str, list] = {}
	for row in items:
		items_by_parent.setdefault(row.parent, []).append(row)
	item_codes = list({row.item_code for row in items})
	products = LineProducts(item_codes)
	images = get_item_images(item_codes)
	customers = list({doc.party_name for doc in docs if doc.party_name})
	company_names = {}
	if customers:
		for cust in frappe.get_all(
			"Customer",
			filters={"name": ("in", customers)},
			fields=["name", "commera_b2b_company_name"],
		):
			company_names[cust.name] = cust.commera_b2b_company_name
	for doc in docs:
		doc["company_name"] = company_names.get(doc.party_name) or doc.customer_name or doc.party_name
	return [quote_row_summary(doc, items_by_parent, images, products) for doc in docs]


def list_buyer_quotes(status: str | None = None, page: int = 1, page_size: int = 20) -> dict:
	customer = get_wholesale_customer()
	if not customer or customer.get("commera_b2b_status") != "Approved":
		return {"quotes": [], "total": 0, "all_total": 0, "counts": {}, "ready_quotes": [], "filter": "all"}
	docs = frappe.get_all(
		"Quotation",
		filters={
			"quotation_to": "Customer",
			"party_name": customer.name,
			"commera_is_b2b_quote": 1,
		},
		fields=[
			"name",
			"docstatus",
			"party_name",
			"customer_name",
			"transaction_date",
			"valid_till",
			"currency",
			"grand_total",
			"rounded_total",
			"amended_from",
			"commera_b2b_quote_status",
			"commera_b2b_po_no",
			"commera_b2b_sales_order",
			"commera_b2b_superseded_by",
		],
		order_by="creation desc",
	)
	counts = {"all": len(docs), "quoted": 0, "requested": 0, "accepted": 0, "closed": 0}
	ready = []
	filtered = []
	active = cstr(status).lower() or "all"
	if active not in counts:
		active = "all"
	for doc in docs:
		st = effective_quote_status(doc)
		bucket = classify_tab(st)
		counts[bucket] += 1
		if st == "Quoted":
			ready.append(doc)
		if active == "all" or bucket == active:
			filtered.append((bucket, doc))

	if active == "all":
		priority = {"quoted": 0, "requested": 1, "accepted": 2, "closed": 3}
		filtered.sort(key=lambda pair: priority.get(pair[0], 9))
	ordered_docs = [doc for _, doc in filtered]

	page = max(cint(page), 1)
	page_size = min(max(cint(page_size) or 20, 1), 50)
	start = (page - 1) * page_size
	return {
		"quotes": hydrate_quote_rows(ordered_docs[start : start + page_size]),
		"total": len(ordered_docs),
		"all_total": len(docs),
		"page": page,
		"page_size": page_size,
		"counts": counts,
		"ready_quotes": [
			{"name": d.name, "display_id": quote_display_id(d.name), "valid_till": cstr(d.valid_till) or None}
			for d in ready
		],
		"filter": active,
	}


def list_admin_quotes(
	status: str | None = None,
	search: str | None = None,
	start: int = 0,
	page_length: int = 20,
	sort_by: str = "default",
	sort_order: str = "desc",
	conditions: list | str | None = None,
) -> dict:
	if sort_by not in QUOTE_SORTS:
		frappe.throw(_("Cannot sort by {0}.").format(sort_by))
	conditions = parse_list_conditions(conditions, tuple(QUOTE_FILTER_VALUES))
	docs = frappe.get_all(
		"Quotation",
		filters={"commera_is_b2b_quote": 1},
		fields=[
			"name",
			"docstatus",
			"party_name",
			"customer_name",
			"contact_email",
			"transaction_date",
			"valid_till",
			"currency",
			"grand_total",
			"rounded_total",
			"amended_from",
			"commera_b2b_quote_status",
			"commera_b2b_po_no",
			"commera_b2b_sales_order",
			"commera_b2b_superseded_by",
		],
		order_by="modified desc",
	)
	needle = cstr(search).strip().lower()
	tab_counts = {"requested": 0, "quoted": 0, "accepted": 0, "closed": 0}
	rows = hydrate_quote_rows(docs)
	if needle:
		rows = [
			row
			for row in rows
			if needle in row["name"].lower()
			or needle in row["display_id"].lower()
			or needle in row["customer_name"].lower()
			or needle in row["company_name"].lower()
			or needle in cstr(row.get("po_no")).lower()
		]
	rows = [row for row in rows if matches_quote_conditions(row, conditions)]
	active = cstr(status).lower() or "all"
	filtered = []
	for row in rows:
		bucket = classify_tab(row["status"])
		tab_counts[bucket] += 1
		if active == "all" or bucket == active:
			filtered.append((bucket, row))
	if active == "all" and sort_by == "default":
		priority = {"requested": 0, "quoted": 1, "accepted": 2, "closed": 3}
		filtered.sort(key=lambda pair: priority.get(pair[0], 9))
	ordered_rows = sort_quote_rows([row for _, row in filtered], sort_by, sort_order)
	start = max(cint(start), 0)
	page_length = min(max(cint(page_length) or 20, 1), 100)
	return {
		"quotes": ordered_rows[start : start + page_length],
		"total": len(ordered_rows),
		"tab_counts": tab_counts,
	}


def matches_quote_conditions(row: dict, conditions: list) -> bool:
	for fieldname, operator_name, value in conditions:
		key, cast = QUOTE_FILTER_VALUES[fieldname]
		if not matches_condition(row[key], operator_name, value, cast):
			return False
	return True


def sort_quote_rows(rows: list, sort_by: str, sort_order: str) -> list:
	"""A quote without the value, such as one with no expiry, goes last either way."""
	if sort_by == "default":
		return rows
	key = QUOTE_SORTS[sort_by]
	known = [row for row in rows if row.get(key) not in (None, "")]
	unknown = [row for row in rows if row.get(key) in (None, "")]
	value = (lambda row: cstr(row[key]).casefold()) if sort_by == "buyer" else (lambda row: row[key])
	return sorted(known, key=value, reverse=sort_order == "desc") + unknown


def apply_quote_edits(
	quotation,
	*,
	items: list[dict] | None = None,
	shipping_charge: float | None = None,
	valid_till: str | None = None,
	merchant_note: str | None = None,
):
	if cint(quotation.docstatus) != 0 or effective_quote_status(quotation) != "Requested":
		frappe.throw(_("Only open quote requests can be edited. Revise a sent quote instead."))
	if items is not None:
		by_name = {row.name: row for row in quotation.items}
		for entry in items:
			row = by_name.get(cstr(entry.get("name")))
			if not row:
				continue
			if "qty" in entry and entry["qty"] is not None:
				qty = flt(entry["qty"])
				if qty != cint(qty) or qty < 1:
					frappe.throw(_("Enter a whole quantity of at least 1."))
				row.qty = cint(qty)
			if "rate" in entry and entry["rate"] is not None:
				rate = flt(entry["rate"])
				if rate < 0:
					frappe.throw(_("Unit price cannot be negative."))
				apply_line_rate(row, rate)
	if shipping_charge is not None:
		if flt(shipping_charge) < 0:
			frappe.throw(_("Shipping fee cannot be negative."))
		quotation.commera_quote_shipping = flt(shipping_charge)
	if valid_till is not None:
		clean_date = cstr(valid_till).strip()
		if clean_date:
			parsed = getdate(clean_date)
			if parsed < getdate(nowdate()):
				frappe.throw(_("Choose today or a future expiry date."))
			quotation.valid_till = parsed
	if merchant_note is not None:
		note = cstr(merchant_note).strip()
		if len(note) > 2000:
			frappe.throw(_("Use at most 2,000 characters for your note."))
		quotation.commera_b2b_merchant_note = note or None

	quotation.ignore_pricing_rule = 1
	apply_quote_taxes(quotation)


def save_admin_quote_pricing(
	quote_name: str,
	*,
	items: list[dict] | None = None,
	shipping_charge: float | None = None,
	valid_till: str | None = None,
	merchant_note: str | None = None,
	preview_only: bool = False,
) -> dict:
	quotation = frappe.get_doc("Quotation", quote_name, for_update=not preview_only)
	if not cint(quotation.get("commera_is_b2b_quote")):
		frappe.throw(_("This quotation is not a wholesale quote."))
	if preview_only:
		quotation = frappe.get_doc(quotation.as_dict())
	with skip_auto_item_price():
		apply_quote_edits(
			quotation,
			items=items,
			shipping_charge=shipping_charge,
			valid_till=valid_till,
			merchant_note=merchant_note,
		)
		if not preview_only:
			quotation.save()
	return format_quote_detail(quotation, for_buyer=False)


def send_admin_quote(
	quote_name: str,
	*,
	items: list[dict] | None = None,
	shipping_charge: float | None = None,
	valid_till: str | None = None,
	merchant_note: str | None = None,
) -> dict:
	quotation = frappe.get_doc("Quotation", quote_name, for_update=True)
	if not cint(quotation.get("commera_is_b2b_quote")):
		frappe.throw(_("This quotation is not a wholesale quote."))
	with skip_auto_item_price():
		apply_quote_edits(
			quotation,
			items=items,
			shipping_charge=shipping_charge,
			valid_till=valid_till,
			merchant_note=merchant_note,
		)
		if not quotation.items:
			frappe.throw(_("Add at least one item before sending a quote."))
		if not quotation.valid_till or getdate(quotation.valid_till) < getdate(nowdate()):
			quotation.valid_till = add_days(nowdate(), DEFAULT_QUOTE_VALIDITY_DAYS)
		quotation.commera_b2b_quote_status = "Quoted"
		quotation.save()
		quotation.submit()

	emailed = False
	try:
		from commera.emails.notifications import is_customer_email_enabled, send_quote_ready_email

		if quotation.contact_email and is_customer_email_enabled("quote_ready"):
			send_quote_ready_email(quotation)
			emailed = True
	except Exception:
		frappe.log_error(
			title="Could not send the quote_ready email",
			reference_doctype="Quotation",
			reference_name=quotation.name,
		)
	return {**format_quote_detail(quotation, for_buyer=False), "emailed": emailed}


def revise_admin_quote(quote_name: str) -> dict:
	validate_revisable(frappe.get_doc("Quotation", quote_name))
	old = lock_quote(quote_name)
	validate_revisable(old)

	with skip_auto_item_price():
		old.cancel()
		old.db_set("commera_b2b_quote_status", "Superseded", update_modified=False)

		revised = frappe.copy_doc(old, ignore_no_copy=False)
		revised.amended_from = old.name
		revised.docstatus = 0
		revised.commera_is_b2b_quote = 1
		revised.commera_is_wholesale = 1
		revised.commera_b2b_quote_status = "Requested"
		revised.commera_b2b_po_no = old.get("commera_b2b_po_no") or None
		revised.commera_b2b_sales_order = None
		revised.commera_b2b_superseded_by = None
		revised.commera_quote_shipping = flt(old.get("commera_quote_shipping"))
		if not revised.valid_till or getdate(revised.valid_till) < getdate(nowdate()):
			revised.valid_till = add_days(nowdate(), DEFAULT_QUOTE_VALIDITY_DAYS)
		revised.ignore_pricing_rule = 1
		apply_quote_taxes(revised)
		revised.insert()
		revised.db_set("owner", old.owner, update_modified=False)
		old.db_set("commera_b2b_superseded_by", revised.name, update_modified=False)

	return format_quote_detail(revised, for_buyer=False)


def validate_revisable(quotation):
	if not cint(quotation.get("commera_is_b2b_quote")):
		frappe.throw(_("This quotation is not a wholesale quote."))
	status = effective_quote_status(quotation)
	if (
		status not in ("Quoted", "Expired")
		or cint(quotation.docstatus) != 1
		or quotation.get("commera_b2b_sales_order")
	):
		frappe.throw(_("Only a sent or expired quote without an order can be revised."))


def lock_quote(quote_name: str):
	"""Lock order of every cart edit, so a payment settling meanwhile resolves first: pending payment
	requests, then the Quotation."""
	released = validate_cart_is_not_in_checkout(quote_name)
	quotation = frappe.get_doc("Quotation", quote_name, for_update=True)
	recheck_cart_checkout(quotation, released, allow_submitted=True)
	return quotation


def validate_declinable(quotation):
	if quotation.get("commera_b2b_sales_order"):
		frappe.throw(_("This quote has already been converted to an order."))
	if effective_quote_status(quotation) not in ("Requested", "Quoted"):
		frappe.throw(_("This quote can no longer be declined."))


def decline_quote(quotation, reason: str | None = None, *, by_buyer: bool = False) -> dict:
	"""Checked before and after the lock: releasing a pending payment cancels it at the gateway."""
	validate_declinable(quotation)
	quotation = lock_quote(quotation.name)
	validate_declinable(quotation)

	with system_user_session():
		if cint(quotation.docstatus) == 1:
			quotation.flags.ignore_permissions = True
			quotation.cancel()
		quotation.db_set("commera_b2b_quote_status", "Declined", update_modified=True)
		if text := cstr(reason).strip():
			prefix = _("Buyer declined quote: {0}") if by_buyer else _("Seller declined quote: {0}")
			quotation.add_comment("Comment", prefix.format(text))
	quotation.reload()
	return format_quote_detail(quotation, for_buyer=by_buyer)


def validate_quote_payable(quotation, customer):
	if not is_b2b_quotes_enabled():
		raise frappe.PermissionError
	if not is_buyer_for_quote(quotation, customer):
		raise frappe.PermissionError
	if quotation.get("commera_b2b_sales_order"):
		frappe.throw(_("An order has already been placed for this quote."))
	status = effective_quote_status(quotation)
	if status == "Expired":
		frappe.throw(_("This quote has expired. Request a new quote to continue."))
	if status == "Superseded":
		frappe.throw(_("This quote has been revised. Review the latest version to pay."))
	if status != "Quoted" or cint(quotation.docstatus) != 1:
		frappe.throw(_("Only a sent quote can be paid."))


def quote_charge_terms(quotation):
	def minor(amount):
		return to_minor_units(flt(amount), quotation.currency)

	return (
		minor(quotation.grand_total),
		minor(get_charge_amount(quotation)),
		[
			(
				row.charge_type,
				row.account_head,
				flt(row.rate),
				minor(row.tax_amount),
				cint(row.included_in_print_rate),
			)
			for row in quotation.taxes
		],
	)


def validate_quote_destination(quotation, billing_address=None, shipping_address=None) -> dict:
	"""Only attach an address to a sent quote if its negotiated charges still hold. Returns the
	address fields it set on `quotation`, for save_quote_fields."""
	if quotation.custom_is_store_pickup:
		validate_store_pickup(quotation.custom_store)
		return {}

	addresses = {row.name: row for row in get_customer_addresses(quotation.party_name)}
	countries = AddressCountries.of(get_document_market(quotation))
	updates = {}
	for field, candidate in (
		("shipping_address_name", shipping_address),
		("customer_address", billing_address),
	):
		current = quotation.get(field)
		chosen = cstr(candidate).strip()
		if current and chosen and chosen != current:
			frappe.throw(
				_("Your checkout has changed. Please review it before placing your order."),
				CheckoutPriceChangedError,
			)
		name = current or chosen or cstr(shipping_address).strip()
		if not name:
			frappe.throw(_("Choose a delivery address before paying for this quote."))
		if name not in addresses:
			if not current:
				raise frappe.PermissionError
			frappe.throw(_("This address is no longer available. Ask the store for a revised quote."))
		address = addresses[name]
		if not has_address_fields(address) or not frappe.get_cached_value("Country", address.country, "code"):
			frappe.throw(_("Choose a complete address with a street, city and country."))
		countries.validate(address.country)
		if field == "shipping_address_name":
			rule = get_store_shipping_rule()
			if rule and not ships_to(rule, address.country):
				frappe.throw(
					_("We do not deliver to {0}. Please choose another address.").format(_(address.country))
				)
		text_field = ADDRESS_TEXT[field]
		rendered = render_address(name, check_permissions=False)
		if (
			current
			and quotation.get(text_field)
			and normalize(quotation.get(text_field)) != normalize(rendered)
		):
			frappe.throw(_("This address has changed. Ask the store for a revised quote."))
		if not current or not quotation.get(text_field):
			updates.update({field: name, text_field: rendered})

	# The tax engine skips submitted documents. Price a draft copy without changing the sent quote.
	preview = deepcopy(quotation)
	preview.docstatus = 0
	preview.update(updates)
	with system_user_session(), skip_auto_item_price():
		validate_store_gst_address(preview)
		apply_quote_taxes(preview, refresh_address=True)
	if quote_charge_terms(preview) != quote_charge_terms(quotation):
		frappe.throw(
			_("Taxes or shipping have changed. Ask the store for a revised quote."), CheckoutPriceChangedError
		)
	quotation.update(updates)
	return updates


def save_quote_fields(quotation, updates: dict):
	"""Written once no pending payment can settle: a settled one commits before refusing the checkout."""
	if updates:
		quotation.db_set(updates, update_modified=False)


def start_buyer_quote_payment(
	quote_name: str,
	payment_mode: str,
	*,
	po_no: str | None = None,
	expected_total: float | None = None,
	payment_phone: str | None = None,
	billing_address: str | None = None,
	shipping_address: str | None = None,
) -> dict:
	from commera.checkout.gateways import (
		get_checkout_payment_methods,
		get_gateway_customer,
		validate_mpesa_checkout,
	)
	from commera.checkout.review import validate_free_checkout, validate_invoice_currency

	quotation, customer = load_buyer_quote(quote_name)
	validate_quote_payable(quotation, customer)
	# The paid hook holds its request while it waits for the Quotation, so requests lock first.
	pending_requests = get_pending_cart_payment_requests(quotation.name, for_update=True)
	quotation = frappe.get_doc("Quotation", quotation.name, for_update=True)
	validate_quote_payable(quotation, customer)

	if frappe.db.exists(
		"Gateway Payment Request",
		{"ref_doctype": "Quotation", "ref_docname": quotation.name, "status": "Paid"},
	):
		refuse_paid_cart()

	effective_po = (
		cstr(po_no).strip() if po_no is not None else cstr(quotation.get("commera_b2b_po_no")).strip()
	)
	if len(effective_po) > 140:
		frappe.throw(_("Use at most 140 characters for your PO number."))
	if cint(frappe.get_cached_doc("Commera Settings").get("b2b_require_po_number")) and not effective_po:
		frappe.throw(_("Enter a purchase order number before placing your order."))
	updates = {}
	if effective_po != cstr(quotation.get("commera_b2b_po_no")).strip():
		updates["commera_b2b_po_no"] = effective_po or None
		quotation.commera_b2b_po_no = effective_po or None

	updates.update(validate_quote_destination(quotation, billing_address, shipping_address))
	validate_stock_available(
		[{"variant": {"item_code": row.item_code}, "qty": row.qty} for row in quotation.items],
		from_quotation=True,
	)

	payable_total = get_payable_total(quotation, payment_mode)
	if expected_total is not None and to_minor_units(expected_total, quotation.currency) != to_minor_units(
		payable_total, quotation.currency
	):
		frappe.throw(
			_("Your quote total is {0}. Please review it before placing your order.").format(
				fmt_money(payable_total, currency=quotation.currency)
			),
			title=_("Order Total Changed"),
			exc=CheckoutPriceChangedError,
		)

	if payable_total == 0 and get_charge_amount(quotation) == 0:
		validate_free_checkout(quotation, pending_requests)
		save_quote_fields(quotation, updates)
		place_quote_paid_order(quotation, payment_mode="")
		return {"order_url": get_confirmation_url(quotation.name), "reference_id": quotation.name}

	payment_methods = get_checkout_payment_methods(quotation, strict=True)

	if is_cod(payment_mode):
		if COD_PAYMENT_MODE not in payment_methods:
			refuse_payment(_("Cash on delivery is not available."), quotation.name)
		release_cart_payment_requests(pending_requests, keep_synced_payment=True)
		save_quote_fields(quotation, updates)
		save_quote_cod_confirmation(quotation, payable_total)
		return {
			"order_url": get_confirmation_url(quotation.name, payment_mode=COD_PAYMENT_MODE),
			"reference_id": quotation.name,
		}

	gateway = resolve_payment_mode(payment_mode)
	if not gateway:
		refuse_payment(
			_("Please select a valid payment mode."),
			quotation.name,
			requested=payment_mode,
			available=get_available_payment_modes(),
		)
	if gateway not in payment_methods:
		refuse_payment(
			_("This payment method is not available for your order."),
			quotation.name,
			gateway=gateway,
			currency=quotation.currency,
		)
	validate_invoice_currency(quotation)
	charge_amount = get_charge_amount(quotation)
	gateway_customer = get_gateway_customer(quotation)
	validate_mpesa_checkout(quotation, gateway, charge_amount, gateway_customer, payment_phone)
	release_cart_payment_requests(pending_requests, keep_synced_payment=True)
	save_quote_fields(quotation, updates)
	# A failed gateway attempt must not revive an earlier COD confirmation.
	if quotation.get(REVIEWED_CHECKOUT_FIELD):
		save_cod_review(quotation.name, None)
		frappe.cache.delete_value(get_cod_total_key(quotation.name))

	payment_request = frappe.get_doc(
		{
			"doctype": "Gateway Payment Request",
			"gateway": gateway,
			"amount": charge_amount,
			"currency_code": quotation.currency,
			"company": quotation.company,
			"ref_doctype": quotation.doctype,
			"ref_docname": quotation.name,
			"customer_ref": quotation.party_name,
			"customer_address": quotation.customer_address,
			**gateway_customer,
		}
	).insert(ignore_permissions=True)
	return {"order_url": payment_request.order_url, "reference_id": payment_request.name}


def map_quote_to_sales_order(quotation, payment_mode: str):
	"""Map a submitted quote without letting ERPNext reprice negotiated lines."""
	sales_order = _make_sales_order(quotation.name, ignore_permissions=True)
	sales_order.order_type = STORE_ORDER_TYPE
	sales_order.ignore_pricing_rule = 1
	sales_order.commera_is_wholesale = 1
	sales_order.commera_b2b_quote = quotation.name
	sales_order.custom_ecommerce_payment_mode = payment_mode
	keep_accepted_addresses(sales_order, quotation)
	copy_purchase_order(sales_order, quotation)
	for so_item, q_item in zip(sales_order.items, quotation.items, strict=False):
		so_item.price_list_rate = flt(q_item.price_list_rate)
		so_item.discount_amount = flt(q_item.discount_amount)
		so_item.discount_percentage = 0
		so_item.rate = flt(q_item.rate)
		so_item.custom_line_attributes = q_item.get("custom_line_attributes")
	set_delivery_date(sales_order)
	fix_payment_schedule_dates(sales_order)
	set_attribution_fields(sales_order)
	return sales_order


def place_quote_paid_order(
	quotation,
	payment_mode: str,
	gateway_amount=None,
	gateway_reference=None,
	*,
	gateway_request=None,
):
	"""Convert a settled quote to an order once, including quotes with nothing due."""
	if existing := quotation.get("commera_b2b_sales_order"):
		return frappe.get_doc("Sales Order", existing)

	shopper = get_order_shopper(quotation)
	with print_language(quotation.language), system_user_session(), skip_auto_item_price():
		changes = keep_accepted_checkout(quotation)
		sales_order = map_quote_to_sales_order(quotation, payment_mode)
		sales_order.flags.ignore_permissions = True
		sales_order.flags.commera_paid_capture = gateway_request is not None
		sales_order.insert()
		set_order_access_key(sales_order)
		sales_order.submit()
		note_checkout_changes(sales_order, changes)

		quotation.db_set(
			{"commera_b2b_quote_status": "Accepted", "commera_b2b_sales_order": sales_order.name},
			update_modified=True,
		)

		paid = invoice_settled_order(
			sales_order, payment_mode, gateway_amount, gateway_reference, gateway_request
		)

	stamp_order_owner(sales_order, shopper)
	record_checkout_purchase(sales_order, shopper, payment_mode, paid)
	return sales_order


def get_quote_cod_version(quotation) -> str:
	"""A digest of the quote revision and terms a cash on delivery buyer approves."""
	content = {
		"quote": quotation.name,
		"checkout": get_checkout_version(quotation),
		"currency": (quotation.currency, flt(quotation.conversion_rate)),
		"addresses": (quotation.customer_address, quotation.shipping_address_name),
		"charges": [
			(row.charge_type, row.account_head, row.description, flt(row.rate), flt(row.tax_amount))
			for row in quotation.taxes
		],
		"amount": get_charge_amount(quotation),
	}
	return sha256_hash(frappe.as_json(content))


def save_quote_cod_confirmation(quotation, total: float):
	"""The quotation holds what was approved; the cache key only limits how long the approval lasts."""
	quotation.db_set(
		{REVIEWED_CHECKOUT_FIELD: get_quote_cod_version(quotation), REVIEWED_TOTAL_FIELD: total},
		update_modified=False,
	)
	frappe.cache.set_value(get_cod_total_key(quotation.name), total, expires_in_sec=COD_TOTAL_TTL_SECONDS)


def validate_quote_cod_confirmation(quotation):
	"""Refuse a confirmation that is missing, expired, or given for other terms."""
	is_live = frappe.cache.get_value(get_cod_total_key(quotation.name), expires=True) is not None
	if is_live and quotation.get(REVIEWED_CHECKOUT_FIELD) == get_quote_cod_version(quotation):
		return
	frappe.throw(
		_("Your checkout has changed. Please review it before placing your order."),
		title=_("Checkout Changed"),
		exc=CheckoutPriceChangedError,
	)


def validate_quote_cod_order_total(quotation, sales_order):
	"""The order must cost exactly what the buyer approved, in the currency they approved."""
	currency = quotation.currency
	confirmed_total = flt(quotation.get(REVIEWED_TOTAL_FIELD))
	order_total = get_charge_amount(sales_order)
	if sales_order.currency == currency and to_minor_units(confirmed_total, currency) == to_minor_units(
		order_total, currency
	):
		return
	frappe.throw(
		_("Your order total has changed to {0}. Please review it before placing your order.").format(
			fmt_money(order_total, currency=sales_order.currency)
		),
		title=_("Order Total Changed"),
		exc=CheckoutPriceChangedError,
	)


def place_quote_cod_order(quotation_name: str):
	"""Place a COD Sales Order from a submitted quote, idempotent under row lock."""
	from commera.checkout.gateways import get_checkout_payment_methods

	quotation, customer = load_buyer_quote(quotation_name, for_update=True)
	if existing := quotation.get("commera_b2b_sales_order"):
		return frappe.get_doc("Sales Order", existing)
	validate_quote_payable(quotation, customer)
	if COD_PAYMENT_MODE not in get_checkout_payment_methods(quotation, strict=True):
		refuse_payment(_("Cash on delivery is not available."), quotation.name)

	validate_quote_cod_confirmation(quotation)
	save_quote_fields(quotation, validate_quote_destination(quotation))
	validate_stock_available(
		[{"variant": {"item_code": row.item_code}, "qty": row.qty} for row in quotation.items],
		from_quotation=True,
	)

	shopper = get_order_shopper(quotation)
	with system_user_session(), skip_auto_item_price():
		sales_order = map_quote_to_sales_order(quotation, COD_PAYMENT_MODE)
		cod_charge = get_cod_charge(quotation)
		if cod_charge:
			account_head = frappe.get_cached_value(
				"Commera Settings", "Commera Settings", "charge_account_head"
			)
			add_cod_charge(sales_order, cod_charge, account_head)
		sales_order.calculate_taxes_and_totals()
		validate_quote_cod_order_total(quotation, sales_order)
		frappe.db.after_commit.add(partial(frappe.cache.delete_value, get_cod_total_key(quotation.name)))

		sales_order.flags.ignore_permissions = True
		sales_order.insert()
		# Saving recalculates and runs hooks, so the stored total is checked too; a refusal rolls it back.
		validate_quote_cod_order_total(quotation, sales_order)
		set_order_access_key(sales_order)
		quotation.db_set(
			{"commera_b2b_quote_status": "Accepted", "commera_b2b_sales_order": sales_order.name},
			update_modified=True,
		)

	stamp_order_owner(sales_order, shopper)
	log_purchase(sales_order, visitor_user=shopper)
	fire_event("order_placed", "Sales Order", sales_order.name)
	telemetry.capture("order_received", {"payment_mode": "cod"})
	return sales_order
