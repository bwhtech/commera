import frappe
from frappe import _
from frappe.utils.data import add_days, cint, cstr, flt, getdate, nowdate

from commera.api.payments import (
	COD_PAYMENT_MODE,
	fix_payment_schedule_dates,
	set_delivery_date,
	stamp_order_owner,
)
from commera.b2b.accounts import check_b2b_credit_limit
from commera.b2b.pricing import validate_b2b_order_constraints
from commera.b2b.settings import (
	INVOICE_PAYMENT_MODE,
	can_request_quote,
	can_use_invoice_checkout,
	get_b2b_settings,
	get_buyer_customer,
	get_effective_payment_terms,
)
from commera.cart_prices import apply_market, price_regular_lines
from commera.commera_ecommerce.doctype.commera_cart.commera_cart import (
	clear_ordered_cart,
	get_quantities_by_item_code,
	get_session_cart,
)
from commera.compat import _make_sales_order
from commera.core import get_party, get_user_email, system_user_session
from commera.item_price_guard import skip_auto_item_price
from commera.localization.market_prices import MarketPrices
from commera.order_access import get_order_link, set_order_access_key
from commera.plugin_events import fire_event
from commera.sdk import STORE_ORDER_TYPE
from commera.sdk.lines import LineProducts
from commera.utils import get_item_images, get_store_company

DEFAULT_QUOTE_VALIDITY_DAYS = 14
BUYER_QUOTE_PRIORITY = {"quoted": 0, "requested": 1, "accepted": 2, "closed": 3}


def quote_display_id(name: str | None) -> str:
	"""Friendly B2B quote identifier (Q-00018) while keeping the underlying Quotation name for routing."""
	raw = cstr(name).strip()
	if raw.startswith("CART-"):
		return f"Q-{raw[5:]}"
	return raw


def ensure_invoice_payment_mode() -> str:
	"""Ensure the Invoice Mode of Payment exists before stamping a Net Terms order."""
	if frappe.db.exists("Mode of Payment", INVOICE_PAYMENT_MODE):
		return INVOICE_PAYMENT_MODE
	from commera.migrate import add_payment_mode

	with system_user_session():
		add_payment_mode(INVOICE_PAYMENT_MODE, "Bank")
	return INVOICE_PAYMENT_MODE


def submit_quote_request(
	*,
	lines: list[dict] | None = None,
	po_no: str | None = None,
	needed_by: str | None = None,
	buyer_note: str | None = None,
	shipping_address: str | None = None,
	clear_cart: bool = True,
) -> dict:
	"""Create an ERPNext Sales Quotation from the buyer's cart or lines for merchant review."""
	if not can_request_quote():
		frappe.throw(_("Quote requests are not available for your account."), frappe.PermissionError)

	user = frappe.session.user
	email = get_user_email(user)
	party = get_party(user=user, create=True)
	customer_info = get_buyer_customer(user)
	cart = None if lines else get_session_cart(for_update=False)
	quote_lines = _resolve_quote_lines(lines, cart)
	if not quote_lines:
		frappe.throw(_("Add at least one item before requesting a quote."))

	company = get_store_company()
	warehouse = frappe.get_cached_value("Commera Settings", "Commera Settings", "ecommerce_warehouse")
	prices = MarketPrices.current()
	payment_terms = get_effective_payment_terms(customer_info)

	with system_user_session(), skip_auto_item_price():
		quotation = frappe.new_doc("Quotation")
		quotation.quotation_to = party.doctype
		quotation.party_name = party.name
		quotation.company = company
		# Uses Sales (not Shopping Cart) so open cart lookups never collide with an RFQ.
		quotation.order_type = "Sales"
		quotation.contact_email = email
		quotation.contact_person = frappe.db.get_value("Contact", {"email_id": email}, "name")
		quotation.valid_till = add_days(nowdate(), DEFAULT_QUOTE_VALIDITY_DAYS)
		if payment_terms:
			quotation.payment_terms_template = payment_terms
		quotation.custom_is_b2b_quote = 1
		quotation.custom_b2b_quote_status = "Requested"
		quotation.custom_b2b_po_no = cstr(po_no).strip() or None
		quotation.custom_b2b_needed_by = getdate(needed_by) if needed_by else None
		quotation.custom_b2b_buyer_note = cstr(buyer_note).strip() or None
		if shipping_address:
			quotation.shipping_address_name = shipping_address
			quotation.customer_address = shipping_address

		apply_market(quotation, prices)
		for row in quote_lines:
			quotation.append(
				"items",
				{
					"item_code": row["item_code"],
					"qty": flt(row["qty"]),
					"warehouse": warehouse,
				},
			)
		price_regular_lines(quotation, prices)
		quotation.flags.ignore_permissions = True
		quotation.run_method("set_missing_values")
		quotation.calculate_taxes_and_totals()
		validate_b2b_order_constraints(quotation, for_quote=True)
		quotation.insert(ignore_permissions=True)
		quotation.db_set("owner", user, update_modified=False)

	if clear_cart and cart:
		clear_ordered_cart(quotation, user)

	return format_quote_detail(quotation)


def _resolve_quote_lines(lines: list[dict] | None, cart) -> list[dict]:
	if lines:
		parsed = frappe.parse_json(lines) if isinstance(lines, str) else lines
		result = []
		for row in parsed or []:
			code = cstr(row.get("item_code")).strip()
			qty = flt(row.get("qty"))
			if code and qty > 0:
				result.append({"item_code": code, "qty": qty})
		return result
	if not cart or not cart.lines:
		return []
	return [
		{"item_code": code, "qty": qty}
		for code, qty in get_quantities_by_item_code(cart.get_selected_lines()).items()
		if qty > 0
	]


def effective_quote_status(quote) -> str:
	status = cstr(quote.get("custom_b2b_quote_status")) or "Requested"
	if status == "Quoted" and quote.get("valid_till") and getdate(quote.get("valid_till")) < getdate(nowdate()):
		return "Expired"
	if cint(quote.get("docstatus")) == 2 and status not in ("Declined", "Expired"):
		return "Declined"
	return status


def _quote_status_bucket(status: str) -> str:
	if status == "Quoted":
		return "quoted"
	if status == "Requested":
		return "requested"
	if status == "Accepted":
		return "accepted"
	return "closed"


def _summarize_quote_lines(quote_names: list[str]) -> dict[str, dict]:
	if not quote_names:
		return {}
	rows = frappe.get_all(
		"Quotation Item",
		filters={"parent": ("in", quote_names), "parenttype": "Quotation"},
		fields=["parent", "item_code", "item_name", "idx"],
		order_by="parent asc, idx asc",
	)
	grouped: dict[str, list] = {}
	for row in rows:
		grouped.setdefault(row.parent, []).append(row)
	first_codes = [items[0].item_code for items in grouped.values() if items]
	products = LineProducts(first_codes)
	images = get_item_images(first_codes)
	summaries = {}
	for parent, items in grouped.items():
		first = items[0]
		summaries[parent] = {
			"primary_title": products.get_title(first.item_code, first.item_name) or first.item_name,
			"extra_count": max(len(items) - 1, 0),
			"thumbnail": images.get(first.item_code),
			"line_count": len(items),
		}
	return summaries


def list_buyer_quotes(page: int = 1, page_size: int = 20, status: str | None = None) -> dict:
	"""All B2B quotes belonging to the signed-in buyer's Customer."""
	if frappe.session.user == "Guest":
		raise frappe.PermissionError
	party = get_party(create=False)
	active_filter = cstr(status).strip().lower() or "all"
	if active_filter not in ("all", "quoted", "requested", "accepted", "closed"):
		active_filter = "all"
	empty_counts = {"all": 0, "quoted": 0, "requested": 0, "accepted": 0, "closed": 0}
	if not party:
		return {
			"quotes": [],
			"total": 0,
			"all_total": 0,
			"counts": empty_counts,
			"filter": active_filter,
			"ready_quotes": [],
			"page": 1,
			"page_size": page_size,
			"page_count": 1,
		}

	page = max(cint(page), 1)
	page_size = min(max(cint(page_size), 1), 50)
	filters = {"party_name": party.name, "custom_is_b2b_quote": 1}
	all_rows = frappe.get_all(
		"Quotation",
		filters=filters,
		fields=[
			"name",
			"transaction_date",
			"valid_till",
			"grand_total",
			"currency",
			"total_qty",
			"docstatus",
			"custom_b2b_quote_status",
			"custom_b2b_po_no",
			"custom_b2b_sales_order",
			"payment_terms_template",
			"creation",
		],
		order_by="creation desc",
	)
	counts = dict(empty_counts)
	filtered = []
	ready_quotes = []
	for row in all_rows:
		eff = effective_quote_status(row)
		bucket = _quote_status_bucket(eff)
		counts["all"] += 1
		counts[bucket] += 1
		if eff == "Quoted":
			ready_quotes.append(
				{
					"name": row.name,
					"display_id": quote_display_id(row.name),
					"valid_till": cstr(row.valid_till) if row.valid_till else None,
				}
			)
		if active_filter == "all" or bucket == active_filter:
			filtered.append((row, eff, bucket))

	if active_filter == "all":
		filtered.sort(key=lambda entry: BUYER_QUOTE_PRIORITY.get(entry[2], 9))

	total = len(filtered)
	page_count = max((total + page_size - 1) // page_size, 1)
	offset = (page - 1) * page_size
	page_rows = filtered[offset : offset + page_size]
	summaries = _summarize_quote_lines([row.name for row, _eff, _bucket in page_rows])

	return {
		"quotes": [
			{
				"name": row.name,
				"display_id": quote_display_id(row.name),
				"status": eff,
				"date": cstr(row.transaction_date),
				"valid_till": cstr(row.valid_till) if row.valid_till else None,
				"total": flt(row.grand_total),
				"currency": row.currency,
				"item_count": flt(row.total_qty),
				"po_no": row.custom_b2b_po_no or None,
				"sales_order": row.custom_b2b_sales_order or None,
				"payment_terms": row.payment_terms_template or None,
				**summaries.get(row.name, {"primary_title": None, "extra_count": 0, "thumbnail": None, "line_count": 0}),
			}
			for row, eff, _bucket in page_rows
		],
		"total": total,
		"all_total": counts["all"],
		"counts": counts,
		"filter": active_filter,
		"ready_quotes": ready_quotes,
		"page": page,
		"page_size": page_size,
		"page_count": page_count,
	}


def get_buyer_quote(quote_name: str) -> dict:
	quotation = _load_buyer_quote(quote_name)
	return format_quote_detail(quotation)


def _load_buyer_quote(quote_name: str):
	if frappe.session.user == "Guest":
		raise frappe.PermissionError
	party = get_party(create=False)
	if not party:
		raise frappe.PermissionError
	quotation = frappe.get_doc("Quotation", quote_name)
	if not cint(quotation.get("custom_is_b2b_quote")) or quotation.party_name != party.name:
		raise frappe.PermissionError
	return quotation


def format_quote_detail(quotation) -> dict:
	item_codes = [row.item_code for row in quotation.items]
	products = LineProducts(item_codes)
	images = get_item_images(item_codes)
	status = effective_quote_status(quotation)
	formatted_items = []
	total_savings = 0.0
	for row in quotation.items:
		list_rate = flt(row.price_list_rate) or flt(row.rate)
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
				"qty": qty,
				"price_list_rate": list_rate,
				"list_rate": list_rate,
				"rate": rate,
				"amount": flt(row.amount),
			}
		)
	can_accept = status == "Quoted" and cint(quotation.docstatus) == 1 and not quotation.get("custom_b2b_sales_order")
	credit_shortfall = 0.0
	credit_available = None
	if can_accept and quotation.payment_terms_template:
		from commera.b2b.accounts import get_customer_credit_summary

		credit = get_customer_credit_summary(quotation.party_name, quotation.company)
		if credit["credit_limit"] > 0 and not credit["bypass"]:
			credit_available = flt(credit["available"])
			credit_shortfall = max(flt(quotation.grand_total) - credit_available, 0.0)
	return {
		"name": quotation.name,
		"display_id": quote_display_id(quotation.name),
		"status": status,
		"docstatus": cint(quotation.docstatus),
		"customer": quotation.party_name,
		"customer_name": quotation.customer_name or quotation.party_name,
		"contact_email": quotation.contact_email,
		"date": cstr(quotation.transaction_date),
		"valid_till": cstr(quotation.valid_till) if quotation.valid_till else None,
		"needed_by": cstr(quotation.custom_b2b_needed_by) if quotation.get("custom_b2b_needed_by") else None,
		"po_no": quotation.get("custom_b2b_po_no") or None,
		"buyer_note": quotation.get("custom_b2b_buyer_note") or "",
		"merchant_note": quotation.get("custom_b2b_merchant_note") or "",
		"payment_terms": quotation.payment_terms_template or None,
		"currency": quotation.currency,
		"subtotal": flt(quotation.net_total),
		"savings": flt(total_savings, 2),
		"tax": flt(quotation.total_taxes_and_charges),
		"grand_total": flt(quotation.grand_total),
		"sales_order": quotation.get("custom_b2b_sales_order") or None,
		"can_accept": can_accept,
		"can_decline": status in ("Requested", "Quoted") and not quotation.get("custom_b2b_sales_order"),
		"credit_shortfall": flt(credit_shortfall, 2),
		"credit_available": credit_available,
		"items": formatted_items,
	}


def convert_quote_to_sales_order(quotation, *, po_no: str | None = None, shopper: str | None = None) -> dict:
	"""Convert a submitted Quoted B2B Quotation into a Commera Sales Order."""
	status = effective_quote_status(quotation)
	if quotation.get("custom_b2b_sales_order"):
		so = frappe.get_doc("Sales Order", quotation.custom_b2b_sales_order)
		return {"sales_order": so.name, "order_link": get_order_link(so), "quote": format_quote_detail(quotation)}
	if status == "Expired":
		frappe.throw(_("This quote has expired. Please request a new quote."))
	if status != "Quoted" or cint(quotation.docstatus) != 1:
		frappe.throw(_("Only a sent quote can be converted to an order."))

	settings = get_b2b_settings()
	effective_po = cstr(po_no).strip() or cstr(quotation.get("custom_b2b_po_no")).strip()
	if settings.require_po_number and not effective_po:
		frappe.throw(_("Please enter a Purchase Order (PO) number to accept this quote."))

	use_invoice = bool(settings.allow_invoice_checkout and quotation.payment_terms_template)
	payment_mode = ensure_invoice_payment_mode() if use_invoice else COD_PAYMENT_MODE
	if use_invoice:
		check_b2b_credit_limit(
			quotation.party_name,
			quotation.company,
			flt(quotation.grand_total),
			currency=quotation.currency,
			for_quote=True,
		)

	with system_user_session(), skip_auto_item_price():
		sales_order = _make_sales_order(quotation.name, ignore_permissions=True)
		sales_order.order_type = STORE_ORDER_TYPE
		sales_order.custom_ecommerce_payment_mode = payment_mode
		if effective_po:
			sales_order.po_no = effective_po
			sales_order.po_date = getdate(nowdate())
		if quotation.payment_terms_template:
			sales_order.payment_terms_template = quotation.payment_terms_template
		set_delivery_date(sales_order)
		fix_payment_schedule_dates(sales_order)
		sales_order.flags.ignore_permissions = True
		sales_order.insert()
		set_order_access_key(sales_order)
		sales_order.submit()

		quotation.db_set("custom_b2b_quote_status", "Accepted")
		quotation.db_set("custom_b2b_sales_order", sales_order.name)
		if effective_po:
			quotation.db_set("custom_b2b_po_no", effective_po)

	owner = shopper or quotation.owner
	if owner and owner != "Guest":
		stamp_order_owner(sales_order, owner)
	fire_event("order_placed", "Sales Order", sales_order.name)

	quotation.reload()
	return {
		"sales_order": sales_order.name,
		"order_link": get_order_link(sales_order),
		"quote": format_quote_detail(quotation),
	}


def accept_buyer_quote(quote_name: str, po_no: str | None = None) -> dict:
	quotation = _load_buyer_quote(quote_name)
	return convert_quote_to_sales_order(quotation, po_no=po_no, shopper=frappe.session.user)


def decline_buyer_quote(quote_name: str, reason: str | None = None) -> dict:
	quotation = _load_buyer_quote(quote_name)
	if quotation.get("custom_b2b_sales_order"):
		frappe.throw(_("This quote has already been converted to an order."))
	if effective_quote_status(quotation) not in ("Requested", "Quoted"):
		frappe.throw(_("This quote can no longer be declined."))

	with system_user_session():
		quotation.db_set("custom_b2b_quote_status", "Declined")
		if reason := cstr(reason).strip():
			quotation.add_comment("Comment", _("Buyer declined quote: {0}").format(reason))
	quotation.reload()
	return format_quote_detail(quotation)
