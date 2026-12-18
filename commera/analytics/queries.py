"""Shared read-side analytics helpers and queries (no dependency on commera.api.*)."""

from __future__ import annotations

from collections import defaultdict

import frappe
from frappe.query_builder import Case, Order
from frappe.query_builder.functions import Cast_, Count, Sum
from frappe.utils.data import add_days, cint, date_diff, flt, getdate

from commera.analytics import facebook, ga4
from commera.sdk import STORE_ORDER_TYPE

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


def is_webshop_order(sales_order):
	"""Drafts count: a COD order is placed as a draft and is real revenue; only cancelled orders are out."""
	return (sales_order.docstatus < 2) & (sales_order.order_type == STORE_ORDER_TYPE)


def get_ecommerce_warehouse():
	return frappe.get_cached_value("Commera Settings", "Commera Settings", "ecommerce_warehouse")


def get_window(from_date, to_date):
	# to_date is inclusive: creation < to_date + 1 day
	return getdate(from_date), add_days(getdate(to_date), 1)


def get_previous_window(from_date, to_date):
	period_days = date_diff(to_date, from_date) + 1
	previous_to = add_days(getdate(from_date), -1)
	return add_days(previous_to, 1 - period_days), previous_to


def get_rate(numerator, denominator):
	return round(numerator / denominator * 100, 1) if denominator else 0.0


def get_days(start, end):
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


def read_period_order_kpis(start, end):
	sales_order = frappe.qb.DocType("Sales Order")
	previous_buyers = (
		frappe.qb.from_(sales_order)
		.select(sales_order.customer)
		.where(is_webshop_order(sales_order))
		.where(sales_order.transaction_date < start)
	)
	order_row = (
		frappe.qb.from_(sales_order)
		.select(
			Sum(sales_order.base_grand_total),
			Count(sales_order.name),
			Count(sales_order.customer).distinct(),
			Count(Case().when(sales_order.customer.isin(previous_buyers), sales_order.customer)).distinct(),
		)
		.where(is_webshop_order(sales_order))
		.where(in_window(sales_order.transaction_date, start, end))
		.run()
	)[0]
	return flt(order_row[0]), cint(order_row[1]), cint(order_row[2]), cint(order_row[3])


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
	rows = (
		frappe.qb.from_(analytics_event)
		.select(analytics_event.event, analytics_event.session_id)
		.where(in_window(analytics_event.creation, start, end))
		.where(analytics_event.session_id.isnotnull())
		.run()
	)
	sessions = set()
	purchases = set()
	for event, session_id in rows:
		sessions.add(session_id)
		if event == "purchase":
			purchases.add(session_id)
	return format_period_kpis(
		total_sales, orders, customers, returning_customers, len(sessions), len(purchases)
	)


def get_funnel(from_date: str, to_date: str, device: str | None = None):
	# clients send lowercase device keys; the Select field stores title case
	device = device.title() if device else None
	start, end = get_window(from_date, to_date)
	analytics_event = frappe.qb.DocType("Storefront Analytics Event")
	query = (
		frappe.qb.from_(analytics_event)
		.select(analytics_event.event, analytics_event.session_id)
		.where(in_window(analytics_event.creation, start, end))
		.where(analytics_event.session_id.isnotnull())
	)
	if device:
		query = query.where(analytics_event.device == device)
	total_sessions = set()
	stage_sessions: dict[str, set] = defaultdict(set)
	tracked = {event for _key, _label, event in FUNNEL_STAGES}
	for event, session_id in query.run():
		total_sessions.add(session_id)
		if event in tracked:
			stage_sessions[event].add(session_id)
	stages = [{"key": "sessions", "label": "Sessions", "count": len(total_sessions)}]
	for key, label, event in FUNNEL_STAGES:
		stages.append({"key": key, "label": label, "count": len(stage_sessions.get(event, ()))})
	return {"stages": stages}


def get_landing_pages(from_date: str, to_date: str, limit: int = 8):
	start, end = get_window(from_date, to_date)
	analytics_event = frappe.qb.DocType("Storefront Analytics Event")
	purchased = {
		row[0]
		for row in (
			frappe.qb.from_(analytics_event)
			.select(analytics_event.session_id)
			.distinct()
			.where(analytics_event.event == "purchase")
			.where(in_window(analytics_event.creation, start, end))
			.where(analytics_event.session_id.isnotnull())
			.run()
		)
	}
	char_type = "TEXT" if frappe.db.db_type == "postgres" else "CHAR"
	pv_rows = (
		frappe.qb.from_(analytics_event)
		.select(analytics_event.session_id, Cast_(analytics_event.creation, char_type), analytics_event.path)
		.where(analytics_event.event == "page_view")
		.where(in_window(analytics_event.creation, start, end))
		.where(analytics_event.session_id.isnotnull())
		.orderby(analytics_event.creation, order=Order.asc)
		.run()
	)
	first_ts: dict[str, str] = {}
	landing_paths: dict[str, set[str]] = {}
	for session_id, ts_str, raw_path in pv_rows:
		prev = first_ts.get(session_id)
		if prev is None:
			first_ts[session_id] = ts_str
			landing_paths[session_id] = {"/" if raw_path is None else raw_path}
		elif ts_str == prev:
			landing_paths[session_id].add("/" if raw_path is None else raw_path)

	sessions_by_path: dict[str, int] = defaultdict(int)
	purchases_by_path: dict[str, int] = defaultdict(int)
	for session_id, paths in landing_paths.items():
		is_buyer = session_id in purchased
		for path in paths:
			sessions_by_path[path] += 1
			if is_buyer:
				purchases_by_path[path] += 1

	ranked = sorted(sessions_by_path.items(), key=lambda kv: kv[1], reverse=True)[: cint(limit) or 8]
	return [
		{
			"path": path,
			"sessions": count,
			"conversion_rate": get_rate(purchases_by_path.get(path, 0), count),
		}
		for path, count in ranked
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
		on_hand.insert(0, closing)
		closing -= units_in[index] - units_out[index]

	return {
		"warehouse": warehouse,
		"labels": days,
		"units_in": units_in,
		"units_out": units_out,
		"on_hand": on_hand,
	}
