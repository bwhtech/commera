"""Shared read-side analytics helpers and queries (no dependency on commera.api.*)."""

from __future__ import annotations

import frappe
from frappe.query_builder import Case, Order
from frappe.query_builder.functions import Abs, Coalesce, Count, Min, NullIf, Sum
from frappe.utils import create_batch
from frappe.utils.data import add_days, cint, date_diff, flt, getdate
from pypika.terms import PseudoColumn

from commera.analytics import facebook, ga4
from commera.orders.queries import is_webshop_order
from commera.platform.store_config import get_ecommerce_warehouse

KNOWN_PROVIDER_ERRORS = {
	"meta": "Meta denied pixel stats — the token needs ads_read AND the pixel's connected ad account assigned to the system user",
	"ga4": "Service account has no access to the GA4 property — grant Viewer to the service-account email",
}
FUNNEL_STAGES = (
	("viewed_product", "Viewed Product", "view_item"),
	("added_to_cart", "Added to Cart", "add_to_cart"),
	("reached_checkout", "Reached Checkout", "begin_checkout"),
	("purchased", "Purchased", "purchase"),
)
ABANDONED_CARTS_LIMIT = 20
# source x medium x campaign is a guest-controlled grouping, so the cap bounds the distinct groups
TRAFFIC_SOURCES_LIMIT = 50
# engagement sorts by conversion rate, so rank a wider by-views pool first, then slice
ENGAGEMENT_CANDIDATE_LIMIT = 100
ITEM_SOURCES_LIMIT = 10
RECENT_ORDERS_LIMIT = 5
MAX_WINDOW_DAYS = 1096


def get_window(from_date, to_date):
	start = getdate(from_date)
	end_inclusive = getdate(to_date)
	if start > end_inclusive:
		frappe.throw(frappe._("From Date cannot be after To Date."))
	if date_diff(end_inclusive, start) + 1 > MAX_WINDOW_DAYS:
		frappe.throw(frappe._("Date range cannot exceed {0} days.").format(MAX_WINDOW_DAYS))
	# to_date is inclusive: creation < to_date + 1 day
	return start, add_days(end_inclusive, 1)


def get_previous_window(from_date, to_date):
	period_days = date_diff(to_date, from_date) + 1
	previous_to = add_days(getdate(from_date), -1)
	return add_days(previous_to, 1 - period_days), previous_to


def get_rate(numerator, denominator):
	return round(numerator / denominator * 100, 1) if denominator else 0.0


def get_days(start, end):
	if date_diff(end, start) > MAX_WINDOW_DAYS:
		frappe.throw(frappe._("Date range cannot exceed {0} days.").format(MAX_WINDOW_DAYS))
	days = []
	day = start
	while day < end:
		days.append(str(day))
		day = add_days(day, 1)
	return days


def in_window(field, start, end):
	return (field >= start) & (field < end)


def distinct_sessions(analytics_event):
	return Count(analytics_event.session_id).distinct()


def distinct_purchase_sessions(analytics_event):
	return Count(Case().when(analytics_event.event == "purchase", analytics_event.session_id)).distinct()


def get_item_details(item_codes):
	if not item_codes:
		return {}
	rows = frappe.get_all("Item", filters={"name": ("in", item_codes)}, fields=["name", "item_name"])
	return {row.name: row for row in rows}


def is_provider_configured(provider, settings):
	if provider == "ga4":
		return bool(
			settings.enable_ga4
			and settings.ga4_measurement_id
			and settings.ga4_property_id
			and settings.get_password("ga4_service_account_json", raise_exception=False)
		)
	return bool(
		settings.enable_facebook
		and settings.fb_pixel_id
		and settings.get_password("fb_access_token", raise_exception=False)
	)


def get_provider_summary(provider):
	"""(summary, error) — the external read-backs raise on bad credentials; degrade instead of 500ing."""
	fetch_summary = ga4.get_summary if provider == "ga4" else facebook.get_summary
	try:
		return fetch_summary(), None
	except Exception as exception:
		status_code = getattr(getattr(exception, "response", None), "status_code", None)
		message = str(exception)
		if status_code in (400, 403) or "400" in message or "403" in message:
			return None, KNOWN_PROVIDER_ERRORS[provider]
		return None, message[:140] or exception.__class__.__name__


def get_provider_health(provider, configured):
	# unconfigured short-circuits: calling get_summary would report a misleading zero-total ok
	if not configured:
		return {"configured": False, "ok": False, "purchases_30d": None, "error": None}
	summary, error = get_provider_summary(provider)
	if error:
		return {"configured": True, "ok": False, "purchases_30d": None, "error": error}
	purchase_key = "purchase" if provider == "ga4" else "Purchase"
	return {
		"configured": True,
		"ok": True,
		"purchases_30d": cint(summary["totals"][purchase_key]),
		"error": None,
	}


def get_gift_card_order_exclusions(order_names: list[str]) -> dict[str, dict]:
	"""Return gift card line totals and line counts for orders containing gift card items."""
	unique_names = list(dict.fromkeys(name for name in order_names if name))
	if not unique_names:
		return {}
	sales_order_item = frappe.qb.DocType("Sales Order Item")
	is_gift_card = Coalesce(sales_order_item.commera_is_gift_card, 0)
	line_amount = Coalesce(NullIf(sales_order_item.base_net_amount, 0), sales_order_item.base_amount)
	gift_card_lines_expr = Sum(Case().when(is_gift_card == 1, 1).else_(0))

	exclusions: dict[str, dict] = {}
	for chunk in create_batch(unique_names, 500):
		rows = (
			frappe.qb.from_(sales_order_item)
			.select(
				sales_order_item.parent.as_("sales_order"),
				Sum(Case().when(is_gift_card == 1, line_amount).else_(0)).as_("gift_card_amount"),
				gift_card_lines_expr.as_("gift_card_lines"),
				Sum(Case().when(is_gift_card == 0, 1).else_(0)).as_("merchandise_lines"),
			)
			.where(sales_order_item.parent.isin(chunk))
			.groupby(sales_order_item.parent)
			.having(gift_card_lines_expr > 0)
			.run(as_dict=True)
		)
		for row in rows:
			exclusions[row.sales_order] = {
				"gift_card_amount": flt(row.gift_card_amount),
				"gift_card_lines": cint(row.gift_card_lines),
				"merchandise_lines": cint(row.merchandise_lines),
			}
	return exclusions


def get_gift_card_returned_amounts(order_names: list[str]) -> dict[str, float]:
	"""Return credited gift card item totals from submitted return Sales Invoices per Sales Order."""
	unique_names = list(dict.fromkeys(name for name in order_names if name))
	if not unique_names:
		return {}
	sales_invoice = frappe.qb.DocType("Sales Invoice")
	sales_invoice_item = frappe.qb.DocType("Sales Invoice Item")
	line_amount = Abs(Coalesce(NullIf(sales_invoice_item.base_net_amount, 0), sales_invoice_item.base_amount))

	returned: dict[str, float] = {}
	for chunk in create_batch(unique_names, 500):
		rows = (
			frappe.qb.from_(sales_invoice_item)
			.inner_join(sales_invoice)
			.on(sales_invoice.name == sales_invoice_item.parent)
			.select(sales_invoice_item.sales_order, Sum(line_amount).as_("returned_amount"))
			.where(
				(sales_invoice.docstatus == 1)
				& (sales_invoice.is_return == 1)
				& (sales_invoice_item.sales_order.isin(chunk))
				& (Coalesce(sales_invoice_item.commera_is_gift_card, 0) == 1)
			)
			.groupby(sales_invoice_item.sales_order)
			.run(as_dict=True)
		)
		for row in rows:
			returned[row.sales_order] = flt(row.returned_amount)
	return returned


def get_merchandise_order_revenue(row, exclusions: dict[str, dict]) -> tuple[float, bool]:
	"""Return (merchandise_revenue, counts_as_merchandise_order) after excluding gift card items."""
	info = exclusions.get(row.name)
	if not info or not info["gift_card_lines"]:
		return flt(row.base_grand_total), True
	if info["merchandise_lines"] == 0:
		return 0.0, False
	return max(flt(row.base_grand_total) - flt(info["gift_card_amount"]), 0.0), True


def get_merchandise_order_refund(
	order_name: str,
	raw_refund: float,
	order_revenue: float,
	is_merchandise_order: bool,
	exclusions: dict[str, dict],
	gift_card_returned: dict[str, float],
) -> float:
	"""Exclude gift card liability refunds from merchandise refund totals."""
	if not is_merchandise_order:
		return 0.0
	refund = flt(raw_refund)
	if order_name not in exclusions:
		return refund
	merchandise_refund = max(refund - flt(gift_card_returned.get(order_name, 0.0)), 0.0)
	return min(merchandise_refund, max(flt(order_revenue), 0.0))


def summarize_merchandise_orders(rows) -> tuple[float, int]:
	if not rows:
		return 0.0, 0
	exclusions = get_gift_card_order_exclusions([row.name for row in rows])
	total_revenue = 0.0
	order_count = 0
	for row in rows:
		revenue, is_merchandise = get_merchandise_order_revenue(row, exclusions)
		if is_merchandise:
			total_revenue += revenue
			order_count += 1
	return total_revenue, order_count


def get_gift_card_window_summary(start, end) -> dict:
	"""Gift card activity for [start, end) plus current outstanding liability across all cards."""
	from commera.gift_cards.gl import summarize_reporting_amounts
	from commera.gift_cards.queries import list_currency_amounts, merge_unconverted
	from commera.platform.store_config import get_store_company, get_store_currency

	card = frappe.qb.DocType("Commera Gift Card")
	transaction = frappe.qb.DocType("Commera Gift Card Transaction")
	company = get_store_company()
	store_currency = get_store_currency(company) if company else ""

	liability_rows = (
		frappe.qb.from_(card)
		.select(
			card.currency,
			Sum(Case().when(card.balance > 0, card.balance).else_(0)).as_("outstanding_liability"),
		)
		.groupby(card.currency)
		.orderby(card.currency, order=Order.asc)
		.run(as_dict=True)
	)
	activity_rows = (
		frappe.qb.from_(transaction)
		.left_join(card)
		.on(card.name == transaction.gift_card)
		.select(
			transaction.currency,
			Sum(
				Case()
				.when(
					(transaction.transaction_type == "Issue") & (card.source == "Purchased"),
					transaction.amount,
				)
				.else_(0)
			).as_("sold"),
			Sum(
				Case()
				.when(
					(transaction.transaction_type == "Issue") & (card.source == "Manual"), transaction.amount
				)
				.else_(0)
			).as_("manually_issued"),
			Sum(Case().when(transaction.transaction_type == "Redeem", Abs(transaction.amount)).else_(0)).as_(
				"redeemed"
			),
			Sum(
				Case()
				.when(transaction.transaction_type == "Unredeemed balance", Abs(transaction.amount))
				.else_(0)
			).as_("recognized_breakage"),
		)
		.where(in_window(transaction.processed_at, start, end))
		.groupby(transaction.currency)
		.run(as_dict=True)
	)
	outstanding_rows = [(row.currency, row.outstanding_liability) for row in liability_rows]
	summaries = {
		"outstanding_liability": summarize_reporting_amounts(outstanding_rows, store_currency),
		**{
			metric: summarize_reporting_amounts(
				[(row.currency, row[metric]) for row in activity_rows], store_currency
			)
			for metric in ("sold", "manually_issued", "redeemed", "recognized_breakage")
		},
	}
	return {
		**{metric: summary["amount"] for metric, summary in summaries.items()},
		"outstanding_by_currency": list_currency_amounts(outstanding_rows),
		**merge_unconverted(**summaries),
	}


def read_period_order_kpis(start, end):
	sales_order = frappe.qb.DocType("Sales Order")
	order_rows = (
		frappe.qb.from_(sales_order)
		.select(sales_order.name, sales_order.base_grand_total, sales_order.customer)
		.where(is_webshop_order(sales_order))
		.where(in_window(sales_order.transaction_date, start, end))
		.run(as_dict=True)
	)
	exclusions = get_gift_card_order_exclusions([row.name for row in order_rows])
	total_sales = 0.0
	orders = 0
	customers = set()
	for row in order_rows:
		revenue, is_merchandise = get_merchandise_order_revenue(row, exclusions)
		if not is_merchandise:
			continue
		total_sales += revenue
		orders += 1
		if row.customer:
			customers.add(row.customer)
	returning_customers = 0
	if customers:
		returning_rows = (
			frappe.qb.from_(sales_order)
			.select(Count(sales_order.customer).distinct())
			.where(is_webshop_order(sales_order))
			.where(sales_order.transaction_date < start)
			.where(sales_order.customer.isin(list(customers)))
			.run()
		)
		returning_customers = cint(returning_rows[0][0]) if returning_rows else 0
	return flt(total_sales), orders, len(customers), returning_customers


def format_period_kpis(total_sales, orders, customers, returning_customers, sessions, purchase_sessions):
	return {
		"total_sales": total_sales,
		"orders": orders,
		"sessions": sessions,
		"conversion_rate": get_rate(purchase_sessions, sessions),
		"aov": round(total_sales / orders, 2) if orders else 0.0,
		"returning_customer_rate": get_rate(returning_customers, customers),
	}


def get_period_kpis(from_date, to_date):
	start, end = get_window(from_date, to_date)
	total_sales, orders, customers, returning_customers = read_period_order_kpis(start, end)
	analytics_event = frappe.qb.DocType("Storefront Analytics Event")
	sessions, purchase_sessions = (
		frappe.qb.from_(analytics_event)
		.select(distinct_sessions(analytics_event), sessions_with(analytics_event, "purchase"))
		.where(in_window(analytics_event.creation, start, end))
		.where(analytics_event.session_id.isnotnull())
		.run()
	)[0]
	return format_period_kpis(
		total_sales, orders, customers, returning_customers, cint(sessions), cint(purchase_sessions)
	)


def sessions_with(analytics_event, event):
	"""How many sessions logged `event`, counted in the database."""
	return Count(Case().when(analytics_event.event == event, analytics_event.session_id)).distinct()


def get_funnel(from_date: str, to_date: str, device: str | None = None):
	# clients send lowercase device keys; the Select field stores title case
	device = device.title() if device else None
	start, end = get_window(from_date, to_date)
	analytics_event = frappe.qb.DocType("Storefront Analytics Event")
	query = (
		frappe.qb.from_(analytics_event)
		.select(
			distinct_sessions(analytics_event),
			*(sessions_with(analytics_event, event) for _key, _label, event in FUNNEL_STAGES),
		)
		.where(in_window(analytics_event.creation, start, end))
		.where(analytics_event.session_id.isnotnull())
	)
	if device:
		query = query.where(analytics_event.device == device)
	total, *stage_counts = query.run()[0]
	stages = [{"key": "sessions", "label": "Sessions", "count": cint(total)}]
	for (key, label, _event), count in zip(FUNNEL_STAGES, stage_counts, strict=True):
		stages.append({"key": key, "label": label, "count": cint(count)})
	return {"stages": stages}


def get_landing_pages(from_date: str, to_date: str, limit: int = 8):
	"""Sessions by the page they first viewed, and how many of them bought. Page views that tie for
	first count for every path they name."""
	start, end = get_window(from_date, to_date)
	analytics_event = frappe.qb.DocType("Storefront Analytics Event")
	in_period = in_window(analytics_event.creation, start, end) & analytics_event.session_id.isnotnull()
	purchased = (
		frappe.qb.from_(analytics_event)
		.select(analytics_event.session_id)
		.where(analytics_event.event == "purchase")
		.where(in_period)
	)
	first_view = (
		frappe.qb.from_(analytics_event)
		.select(analytics_event.session_id, Min(analytics_event.creation).as_("first_creation"))
		.where(analytics_event.event == "page_view")
		.where(in_period)
		.groupby(analytics_event.session_id)
	).as_("first_view")
	landing = frappe.qb.DocType("Storefront Analytics Event").as_("landing")
	path = Coalesce(landing.path, "/")
	rows = (
		frappe.qb.from_(landing)
		.join(first_view)
		.on((landing.session_id == first_view.session_id) & (landing.creation == first_view.first_creation))
		.select(
			path.as_("landing_path"),
			Count(landing.session_id).distinct().as_("sessions"),
			Count(Case().when(landing.session_id.isin(purchased), landing.session_id))
			.distinct()
			.as_("purchases"),
		)
		.where(landing.event == "page_view")
		.groupby(path)
		.orderby(PseudoColumn("sessions"), order=Order.desc)
		.orderby(PseudoColumn("landing_path"))
		.limit(cint(limit) or 8)
	).run(as_dict=True)
	return [
		{
			"path": row.landing_path,
			"sessions": cint(row.sessions),
			"conversion_rate": get_rate(cint(row.purchases), cint(row.sessions)),
		}
		for row in rows
	]


def get_top_products(from_date: str, to_date: str, sort_by: str = "revenue", limit: int = 10):
	if sort_by not in ("revenue", "units"):
		frappe.throw(frappe._("sort_by must be revenue or units"))
	start, end = get_window(from_date, to_date)
	sales_order = frappe.qb.DocType("Sales Order")
	order_item = frappe.qb.DocType("Sales Order Item")
	units, revenue = Sum(order_item.qty), Sum(order_item.base_amount)
	rows = (
		frappe.qb.from_(order_item)
		.join(sales_order)
		.on(order_item.parent == sales_order.name)
		.select(order_item.item_code, units, revenue)
		.where(is_webshop_order(sales_order))
		.where(in_window(sales_order.transaction_date, start, end))
		.where(Coalesce(order_item.commera_is_gift_card, 0) == 0)
		.groupby(order_item.item_code)
		.orderby(units if sort_by == "units" else revenue, order=Order.desc)
		.limit(cint(limit) or 10)
		.run()
	)
	details = get_item_details([row[0] for row in rows])
	return [
		{
			"item_code": row[0],
			"item_name": details.get(row[0], {}).get("item_name") or row[0],
			"units": cint(row[1]),
			"revenue": flt(row[2]),
		}
		for row in rows
	]


def get_product_engagement(from_date: str, to_date: str, limit: int = 15):
	start, end = get_window(from_date, to_date)
	analytics_event = frappe.qb.DocType("Storefront Analytics Event")
	views = Count(Case().when(analytics_event.event == "view_item", analytics_event.name))
	adds = Count(Case().when(analytics_event.event == "add_to_cart", analytics_event.name))
	rows = (
		frappe.qb.from_(analytics_event)
		.select(analytics_event.item_code, views, adds)
		.where(in_window(analytics_event.creation, start, end))
		.where(analytics_event.event.isin(["view_item", "add_to_cart"]))
		.where(analytics_event.item_code.isnotnull())
		.groupby(analytics_event.item_code)
		.orderby(views, order=Order.desc)
		.limit(ENGAGEMENT_CANDIDATE_LIMIT)
		.run()
	)
	item_codes = [row[0] for row in rows]
	purchased_units = {}
	if item_codes:
		# scanning items_json of every purchase session is too expensive; SO Item units are equivalent
		sales_order = frappe.qb.DocType("Sales Order")
		order_item = frappe.qb.DocType("Sales Order Item")
		purchased_rows = (
			frappe.qb.from_(order_item)
			.join(sales_order)
			.on(order_item.parent == sales_order.name)
			.select(order_item.item_code, Sum(order_item.qty))
			.where(is_webshop_order(sales_order))
			.where(in_window(sales_order.transaction_date, start, end))
			.where(order_item.item_code.isin(item_codes))
			.groupby(order_item.item_code)
			.run()
		)
		purchased_units = {row[0]: cint(row[1]) for row in purchased_rows}
	details = get_item_details(item_codes)
	engagement = []
	for item_code, view_count, add_count in rows:
		view_count, add_count = cint(view_count), cint(add_count)
		purchases = purchased_units.get(item_code, 0)
		engagement.append(
			{
				"item_code": item_code,
				"item_name": details.get(item_code, {}).get("item_name") or item_code,
				"views": view_count,
				"adds": add_count,
				"purchases": purchases,
				"cart_to_view_rate": get_rate(add_count, view_count),
				"purchase_to_view_rate": get_rate(purchases, view_count),
			}
		)
	engagement.sort(key=lambda row: (row["purchase_to_view_rate"], row["views"]), reverse=True)
	return engagement[: cint(limit) or 15]


def get_stock_movement(from_date: str, to_date: str):
	"""How stock moved through the shop warehouse each day, and the level it left behind."""
	warehouse = get_ecommerce_warehouse()
	start, end = get_window(from_date, to_date)
	days = get_days(start, end)
	if not warehouse:
		return {"warehouse": None, "labels": days, "units_in": [], "units_out": [], "on_hand": []}

	stock_ledger = frappe.qb.DocType("Stock Ledger Entry")
	incoming = Sum(Case().when(stock_ledger.actual_qty > 0, stock_ledger.actual_qty).else_(0))
	outgoing = Sum(Case().when(stock_ledger.actual_qty < 0, -stock_ledger.actual_qty).else_(0))
	movement = (
		frappe.qb.from_(stock_ledger)
		.select(stock_ledger.posting_date, incoming.as_("units_in"), outgoing.as_("units_out"))
		.where(stock_ledger.warehouse == warehouse)
		.where(stock_ledger.is_cancelled == 0)
		.where(stock_ledger.posting_date >= start)
		.where(stock_ledger.posting_date < end)
		.groupby(stock_ledger.posting_date)
	).run(as_dict=True)

	by_day = {str(row.posting_date): row for row in movement}
	units_in = [flt(by_day[day].units_in) if day in by_day else 0.0 for day in days]
	units_out = [flt(by_day[day].units_out) if day in by_day else 0.0 for day in days]

	# Bin only knows today, so the level on each past day is walked back from it through the ledger.
	bin_table = frappe.qb.DocType("Bin")
	on_hand_now = (
		frappe.qb.from_(bin_table).select(Sum(bin_table.actual_qty)).where(bin_table.warehouse == warehouse)
	).run()
	closing = flt(on_hand_now[0][0]) if on_hand_now else 0.0

	since_window = (
		frappe.qb.from_(stock_ledger)
		.select(Sum(stock_ledger.actual_qty))
		.where(stock_ledger.warehouse == warehouse)
		.where(stock_ledger.is_cancelled == 0)
		.where(stock_ledger.posting_date >= end)
	).run()
	closing -= flt(since_window[0][0]) if since_window else 0.0

	on_hand = []
	for index in reversed(range(len(days))):
		on_hand.append(closing)
		closing -= units_in[index] - units_out[index]
	on_hand.reverse()

	return {
		"warehouse": warehouse,
		"labels": days,
		"units_in": units_in,
		"units_out": units_out,
		"on_hand": on_hand,
	}
