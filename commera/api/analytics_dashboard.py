"""Read-side aggregates for the storefront analytics Desk dashboard (System Manager only)."""

from collections import defaultdict

import frappe
from frappe.query_builder import Case
from frappe.query_builder.functions import Count, Max, Sum
from frappe.utils.data import add_days, add_to_date, cint, flt, get_datetime, getdate, now_datetime

from commera.analytics import queries
from commera.analytics.queries import (
	ABANDONED_CARTS_LIMIT,
	ENGAGEMENT_CANDIDATE_LIMIT,
	FUNNEL_STAGES,
	ITEM_SOURCES_LIMIT,
	KNOWN_PROVIDER_ERRORS,
	RECENT_ORDERS_LIMIT,
	TRAFFIC_SOURCES_LIMIT,
	distinct_purchase_sessions,
	distinct_sessions,
	format_period_kpis,
	get_days,
	get_gift_card_order_exclusions,
	get_item_details,
	get_merchandise_order_revenue,
	get_period_kpis,
	get_previous_window,
	get_provider_health,
	get_provider_summary,
	get_rate,
	get_window,
	in_window,
	is_provider_configured,
	is_webshop_order,
	read_period_order_kpis,
	summarize_merchandise_orders,
)
from commera.platform.roles import COMMERA_ADMIN
from commera.platform.store_config import get_store_currency

__all__ = [
	"ABANDONED_CARTS_LIMIT",
	"ENGAGEMENT_CANDIDATE_LIMIT",
	"FUNNEL_STAGES",
	"ITEM_SOURCES_LIMIT",
	"KNOWN_PROVIDER_ERRORS",
	"RECENT_ORDERS_LIMIT",
	"TRAFFIC_SOURCES_LIMIT",
	"distinct_purchase_sessions",
	"distinct_sessions",
	"get_abandoned_carts",
	"get_days",
	"get_device_split",
	"get_external_summaries",
	"get_funnel",
	"get_item_analytics",
	"get_item_details",
	"get_landing_pages",
	"get_live_view",
	"get_overview",
	"get_period_kpis",
	"get_previous_window",
	"get_product_engagement",
	"get_provider_health",
	"get_provider_summary",
	"get_rate",
	"get_sales_heatmap",
	"get_sales_timeseries",
	"get_stock_movement",
	"get_top_products",
	"get_tracking_health",
	"get_traffic_sources",
	"get_window",
	"in_window",
	"is_provider_configured",
]


@frappe.whitelist()
def get_overview(from_date: str, to_date: str):
	frappe.only_for("System Manager")
	cur_start, cur_end = get_window(from_date, to_date)
	previous_from, previous_to = get_previous_window(from_date, to_date)
	prev_start, prev_end = get_window(previous_from, previous_to)
	cur_orders = read_period_order_kpis(cur_start, cur_end)
	prev_orders = read_period_order_kpis(prev_start, prev_end)

	analytics_event = frappe.qb.DocType("Storefront Analytics Event")
	is_cur_expr = Case().when(analytics_event.creation >= cur_start, 1).else_(0)
	rows = (
		frappe.qb.from_(analytics_event)
		.select(is_cur_expr, analytics_event.event, analytics_event.session_id)
		.where((analytics_event.creation >= prev_start) & (analytics_event.creation < cur_end))
		.where(analytics_event.session_id.isnotnull())
		.run()
	)
	cur_sessions, prev_sessions = set(), set()
	cur_purchases, prev_purchases = set(), set()
	for is_cur, event, session_id in rows:
		if is_cur:
			cur_sessions.add(session_id)
			if event == "purchase":
				cur_purchases.add(session_id)
		else:
			prev_sessions.add(session_id)
			if event == "purchase":
				prev_purchases.add(session_id)

	current = format_period_kpis(*cur_orders, len(cur_sessions), len(cur_purchases))
	previous = format_period_kpis(*prev_orders, len(prev_sessions), len(prev_purchases))
	return {
		# base_grand_total is company currency; Global Defaults is a separate setting and mislabels the tiles.
		"currency": get_store_currency(),
		"kpis": {key: {"value": current[key], "previous": previous[key]} for key in current},
	}


@frappe.whitelist()
def get_sales_timeseries(from_date: str, to_date: str):
	frappe.only_for("System Manager")
	start, end = get_window(from_date, to_date)
	sales_order = frappe.qb.DocType("Sales Order")
	order_rows = (
		frappe.qb.from_(sales_order)
		.select(sales_order.name, sales_order.transaction_date, sales_order.base_grand_total)
		.where(is_webshop_order(sales_order))
		.where(in_window(sales_order.transaction_date, start, end))
		.run(as_dict=True)
	)
	exclusions = get_gift_card_order_exclusions([row.name for row in order_rows])
	sales_by_day: dict[str, float] = defaultdict(float)
	orders_by_day: dict[str, int] = defaultdict(int)
	for row in order_rows:
		revenue, is_merchandise = get_merchandise_order_revenue(row, exclusions)
		if not is_merchandise:
			continue
		day_key = str(row.transaction_date)
		sales_by_day[day_key] += revenue
		orders_by_day[day_key] += 1
	labels, sales, orders = [], [], []
	day = start
	while day < end:
		day_key = str(day)
		labels.append(day_key)
		sales.append(flt(sales_by_day.get(day_key, 0.0)))
		orders.append(cint(orders_by_day.get(day_key, 0)))
		day = add_days(day, 1)
	return {"labels": labels, "sales": sales, "orders": orders}


@frappe.whitelist()
def get_funnel(from_date: str, to_date: str, device: str | None = None):
	frappe.only_for("System Manager")
	return queries.get_funnel(from_date, to_date, device=device)


@frappe.whitelist()
def get_live_view():
	frappe.only_for("System Manager")
	now = now_datetime()
	analytics_event = frappe.qb.DocType("Storefront Analytics Event")
	visitors_now = (
		frappe.qb.from_(analytics_event)
		.select(distinct_sessions(analytics_event))
		.where(analytics_event.creation >= add_to_date(now, minutes=-5))
		.run()
	)[0][0]
	recent_rows = (
		frappe.qb.from_(analytics_event)
		.select(analytics_event.event, analytics_event.session_id)
		.where(analytics_event.creation >= add_to_date(now, minutes=-10))
		.where(analytics_event.event.isin(["add_to_cart", "begin_checkout", "purchase"]))
		.run()
	)
	recent_sessions = {"add_to_cart": set(), "begin_checkout": set(), "purchase": set()}
	for event, session_id in recent_rows:
		if session_id:
			recent_sessions[event].add(session_id)
	today = getdate(now)
	today_sessions = (
		frappe.qb.from_(analytics_event)
		.select(distinct_sessions(analytics_event))
		.where(analytics_event.creation >= today)
		.run()
	)[0][0]
	sales_order = frappe.qb.DocType("Sales Order")
	today_orders = (
		frappe.qb.from_(sales_order)
		.select(sales_order.name, sales_order.base_grand_total)
		.where(is_webshop_order(sales_order))
		.where(sales_order.transaction_date == today)
		.run(as_dict=True)
	)
	today_sales, today_order_count = summarize_merchandise_orders(today_orders)
	return {
		"visitors_now": cint(visitors_now),
		"today": {"sessions": cint(today_sessions), "orders": today_order_count, "sales": flt(today_sales)},
		"active_carts": len(recent_sessions["add_to_cart"] - recent_sessions["purchase"]),
		"checking_out": len(recent_sessions["begin_checkout"] - recent_sessions["purchase"]),
	}


@frappe.whitelist()
def get_top_products(from_date: str, to_date: str, sort_by: str = "revenue", limit: int = 10):
	frappe.only_for("System Manager")
	return queries.get_top_products(from_date, to_date, sort_by=sort_by, limit=limit)


@frappe.whitelist()
def get_product_engagement(from_date: str, to_date: str, limit: int = 15):
	frappe.only_for("System Manager")
	return queries.get_product_engagement(from_date, to_date, limit=limit)


@frappe.whitelist()
def get_traffic_sources(from_date: str, to_date: str):
	frappe.only_for("System Manager")
	start, end = get_window(from_date, to_date)
	analytics_event = frappe.qb.DocType("Storefront Analytics Event")
	rows = (
		frappe.qb.from_(analytics_event)
		.select(
			analytics_event.utm_source,
			analytics_event.utm_medium,
			analytics_event.utm_campaign,
			analytics_event.event,
			analytics_event.session_id,
			analytics_event.value,
		)
		.where(in_window(analytics_event.creation, start, end))
		.run()
	)
	sessions_by_group: dict[tuple[str, str, str], set] = {}
	purchases_by_group: dict[tuple[str, str, str], set] = defaultdict(set)
	revenue_by_group: dict[tuple[str, str, str], float] = defaultdict(float)
	for utm_source, utm_medium, utm_campaign, event, session_id, value in rows:
		group = (utm_source or "Direct", utm_medium or "", utm_campaign or "")
		group_sessions = sessions_by_group.get(group)
		if group_sessions is None:
			group_sessions = sessions_by_group[group] = set()
		if session_id is not None:
			group_sessions.add(session_id)
		if event == "purchase":
			if session_id is not None:
				purchases_by_group[group].add(session_id)
			if value:
				revenue_by_group[group] += flt(value)

	# guests control utm_* values, so distinct groups are unbounded without a cap
	ranked = sorted(sessions_by_group.items(), key=lambda item: len(item[1]), reverse=True)[
		:TRAFFIC_SOURCES_LIMIT
	]
	return [
		{
			"source": source,
			"medium": medium,
			"campaign": campaign,
			"sessions": (session_count := len(sids)),
			"orders": (order_count := len(purchases_by_group.get((source, medium, campaign), ()))),
			"revenue": flt(revenue_by_group.get((source, medium, campaign), 0.0)),
			"conversion_rate": get_rate(order_count, session_count),
		}
		for (source, medium, campaign), sids in ranked
	]


@frappe.whitelist()
def get_device_split(from_date: str, to_date: str):
	frappe.only_for("System Manager")
	start, end = get_window(from_date, to_date)
	analytics_event = frappe.qb.DocType("Storefront Analytics Event")
	rows = (
		frappe.qb.from_(analytics_event)
		.select(analytics_event.device, analytics_event.event, analytics_event.session_id)
		.where(in_window(analytics_event.creation, start, end))
		.run()
	)
	sessions_by_device: dict[str, set] = {}
	purchases_by_device: dict[str, set] = defaultdict(set)
	for raw_device, event, session_id in rows:
		device = raw_device or "Unknown"
		device_sessions = sessions_by_device.get(device)
		if device_sessions is None:
			device_sessions = sessions_by_device[device] = set()
		if session_id is not None:
			device_sessions.add(session_id)
			if event == "purchase":
				purchases_by_device[device].add(session_id)
	ranked = sorted(sessions_by_device.items(), key=lambda item: len(item[1]), reverse=True)
	return [
		{
			"device": device,
			"sessions": (session_count := len(sids)),
			"conversion_rate": get_rate(len(purchases_by_device.get(device, ())), session_count),
		}
		for device, sids in ranked
	]


@frappe.whitelist()
def get_landing_pages(from_date: str, to_date: str, limit: int = 8):
	frappe.only_for(("System Manager", COMMERA_ADMIN))
	return queries.get_landing_pages(from_date, to_date, limit=limit)


@frappe.whitelist()
def get_abandoned_carts(from_date: str, to_date: str):
	frappe.only_for("System Manager")
	start, end = get_window(from_date, to_date)
	analytics_event = frappe.qb.DocType("Storefront Analytics Event")
	cart_sessions = (
		frappe.qb.from_(analytics_event)
		.select(analytics_event.session_id.as_("session_id"))
		.distinct()
		.where(analytics_event.event == "add_to_cart")
		.where(in_window(analytics_event.creation, start, end))
		.where(analytics_event.session_id.isnotnull())
	)
	event_rows = frappe.qb.DocType("Storefront Analytics Event").as_("cart_event")
	adds = Count(Case().when(event_rows.event == "add_to_cart", event_rows.name))
	session_rows = (
		frappe.qb.from_(cart_sessions)
		.join(event_rows)
		.on(event_rows.session_id == cart_sessions.session_id)
		.select(
			event_rows.session_id,
			adds,
			Sum(Case().when(event_rows.event == "add_to_cart", event_rows.value)),
			Max(event_rows.creation),
			Count(Case().when(event_rows.event == "purchase", event_rows.name)),
			Max(event_rows.visitor_user),
		)
		.where(in_window(event_rows.creation, start, end))
		.groupby(event_rows.session_id)
		.run()
	)
	stale_before = add_to_date(now_datetime(), hours=-1)
	abandoned, recovered = [], []
	for session_id, add_count, cart_value, last_activity, purchase_count, visitor_user in session_rows:
		cart = {
			"session_id": session_id,
			"items_count": cint(add_count),
			"value": flt(cart_value),
			"last_activity": get_datetime(last_activity),
			"visitor_user": visitor_user,
			"status": "Recovered" if cint(purchase_count) else "Abandoned",
		}
		if cart["status"] == "Recovered":
			recovered.append(cart)
		elif cart["last_activity"] <= stale_before:
			abandoned.append(cart)
	listed = sorted(abandoned + recovered, key=lambda cart: cart["last_activity"], reverse=True)
	listed = listed[:ABANDONED_CARTS_LIMIT]
	quotations_by_session = {}
	if listed:
		quotation_rows = frappe.get_all(
			"Quotation",
			filters={
				"custom_analytics_session_id": ("in", [cart["session_id"] for cart in listed]),
				"docstatus": 0,
				"order_type": "Shopping Cart",
			},
			fields=["name", "custom_analytics_session_id", "contact_email", "party_name"],
			order_by="modified desc",
		)
		for quotation in quotation_rows:
			quotations_by_session.setdefault(quotation.custom_analytics_session_id, quotation)
	carts = []
	for cart in listed:
		quotation = quotations_by_session.get(cart["session_id"])
		status = cart["status"]
		if status == "Abandoned" and (cart["visitor_user"] or (quotation and quotation.contact_email)):
			status = "Recoverable"
		carts.append(
			{
				"session_id": cart["session_id"],
				"customer": (quotation and quotation.party_name) or cart["visitor_user"],
				"email": (quotation and quotation.contact_email) or cart["visitor_user"],
				"items_count": cart["items_count"],
				"value": cart["value"],
				"last_activity": cart["last_activity"].isoformat(),
				"status": status,
				"quotation": quotation.name if quotation else None,
			}
		)
	return {
		"stats": {
			"count": len(abandoned),
			"value": flt(sum(cart["value"] for cart in abandoned)),
			"rate": get_rate(len(abandoned), len(abandoned) + len(recovered)),
		},
		"carts": carts,
	}


@frappe.whitelist()
def get_sales_heatmap(from_date: str, to_date: str):
	frappe.only_for("System Manager")
	start, end = get_window(from_date, to_date)
	sales_order = frappe.qb.DocType("Sales Order")
	rows = (
		frappe.qb.from_(sales_order)
		.select(sales_order.creation)
		.where(is_webshop_order(sales_order))
		.where(in_window(sales_order.creation, start, end))
		.run()
	)
	matrix = [[0] * 24 for _ in range(7)]
	for (creation,) in rows:
		timestamp = get_datetime(creation)
		matrix[timestamp.weekday()][timestamp.hour] += 1
	return {"matrix": matrix, "max": max(cell for row in matrix for cell in row)}


@frappe.whitelist()
def get_tracking_health():
	frappe.only_for("System Manager")
	now = now_datetime()
	analytics_event = frappe.qb.DocType("Storefront Analytics Event")
	first_party_row = (
		frappe.qb.from_(analytics_event)
		.select(
			Count(Case().when(analytics_event.creation >= add_to_date(now, hours=-24), analytics_event.name)),
			Count(Case().when(analytics_event.event == "purchase", analytics_event.name)),
		)
		.where(analytics_event.creation >= add_days(now, -30))
		.run()
	)[0]
	settings = frappe.get_cached_doc("Analytics Settings")
	return {
		"first_party": {"events_24h": cint(first_party_row[0]), "purchases_30d": cint(first_party_row[1])},
		"ga4": get_provider_health("ga4", is_provider_configured("ga4", settings)),
		"meta": get_provider_health("meta", is_provider_configured("meta", settings)),
	}


@frappe.whitelist()
def get_external_summaries():
	frappe.only_for("System Manager")
	settings = frappe.get_cached_doc("Analytics Settings")
	summaries = {}
	for provider in ("ga4", "meta"):
		if not is_provider_configured(provider, settings):
			summaries[provider] = {"configured": False, "summary": None, "error": None}
			continue
		summary, error = get_provider_summary(provider)
		summaries[provider] = {"configured": True, "summary": summary, "error": error}
	return summaries


@frappe.whitelist()
def get_item_analytics(item_code: str, from_date: str, to_date: str):
	frappe.only_for("System Manager")
	item_name = frappe.db.get_value("Item", item_code, "item_name")
	if not item_name:
		frappe.throw(frappe._("Item {0} does not exist").format(item_code))
	start, end = get_window(from_date, to_date)
	analytics_event = frappe.qb.DocType("Storefront Analytics Event")
	# Python day-bucketing because Postgres has no DATE() function for a qb groupby
	event_rows = (
		frappe.qb.from_(analytics_event)
		.select(
			analytics_event.event,
			analytics_event.creation,
			analytics_event.device,
			analytics_event.utm_source,
			analytics_event.utm_medium,
		)
		.where(in_window(analytics_event.creation, start, end))
		.where(analytics_event.item_code == item_code)
		.where(analytics_event.event.isin(["view_item", "add_to_cart"]))
		.run()
	)
	views = adds = 0
	views_by_day, adds_by_day, views_by_device, source_stats = {}, {}, {}, {}
	for event, creation, device, utm_source, utm_medium in event_rows:
		day = str(get_datetime(creation).date())
		stats = source_stats.setdefault((utm_source or "Direct", utm_medium or ""), {"views": 0, "adds": 0})
		if event == "view_item":
			views += 1
			views_by_day[day] = views_by_day.get(day, 0) + 1
			views_by_device[device or "Unknown"] = views_by_device.get(device or "Unknown", 0) + 1
			stats["views"] += 1
		else:
			adds += 1
			adds_by_day[day] = adds_by_day.get(day, 0) + 1
			stats["adds"] += 1
	checkouts = (
		frappe.qb.from_(analytics_event)
		.select(Count(analytics_event.name))
		.where(in_window(analytics_event.creation, start, end))
		.where(analytics_event.event == "begin_checkout")
		# accepted approximation: begin_checkout snapshots carry the code inside items_json
		.where(analytics_event.items_json.like(f"%{item_code}%"))
		.run()
	)[0][0]
	sales_order = frappe.qb.DocType("Sales Order")
	order_item = frappe.qb.DocType("Sales Order Item")
	order_rows = (
		frappe.qb.from_(order_item)
		.join(sales_order)
		.on(order_item.parent == sales_order.name)
		.select(
			order_item.parent,
			sales_order.transaction_date,
			Sum(order_item.qty),
			Sum(order_item.base_amount),
		)
		.where(is_webshop_order(sales_order))
		.where(in_window(sales_order.transaction_date, start, end))
		.where(order_item.item_code == item_code)
		.groupby(order_item.parent, sales_order.transaction_date)
		.run()
	)
	units_sold = cint(sum(cint(row[2]) for row in order_rows))
	revenue = flt(sum(flt(row[3]) for row in order_rows))
	units_by_day = {}
	for row in order_rows:
		day = str(row[1])
		units_by_day[day] = units_by_day.get(day, 0) + cint(row[2])
	recent_orders = sorted(order_rows, key=lambda row: row[1], reverse=True)[:RECENT_ORDERS_LIMIT]
	store_units = (
		frappe.qb.from_(order_item)
		.join(sales_order)
		.on(order_item.parent == sales_order.name)
		.select(Sum(order_item.qty))
		.where(is_webshop_order(sales_order))
		.where(in_window(sales_order.transaction_date, start, end))
		.run()
	)[0][0]
	store_views = (
		frappe.qb.from_(analytics_event)
		.select(Count(analytics_event.name))
		.where(in_window(analytics_event.creation, start, end))
		.where(analytics_event.event == "view_item")
		.run()
	)[0][0]
	days = get_days(start, end)
	top_sources = sorted(source_stats.items(), key=lambda entry: entry[1]["views"], reverse=True)
	return {
		"item_code": item_code,
		"item_name": item_name,
		"totals": {
			"views": views,
			"adds": adds,
			"checkouts": cint(checkouts),
			"units_sold": units_sold,
			"revenue": revenue,
			"cart_to_view_rate": get_rate(adds, views),
			"purchase_to_view_rate": get_rate(units_sold, views),
			"store_avg_purchase_to_view_rate": get_rate(cint(store_units), cint(store_views)),
		},
		"daily": {
			"labels": days,
			"views": [views_by_day.get(day, 0) for day in days],
			"adds": [adds_by_day.get(day, 0) for day in days],
			"units": [units_by_day.get(day, 0) for day in days],
		},
		"devices": [
			{"device": device, "views": view_count}
			for device, view_count in sorted(
				views_by_device.items(), key=lambda entry: entry[1], reverse=True
			)
		],
		"sources": [
			{"source": source, "medium": medium, "views": stats["views"], "adds": stats["adds"]}
			for (source, medium), stats in top_sources[:ITEM_SOURCES_LIMIT]
		],
		"recent_orders": [
			{"order": row[0], "date": str(row[1]), "qty": cint(row[2]), "amount": flt(row[3])}
			for row in recent_orders
		],
	}


@frappe.whitelist()
def get_stock_movement(from_date: str, to_date: str):
	"""How stock moved through the shop warehouse each day, and the level it left behind."""
	frappe.only_for(("System Manager", COMMERA_ADMIN))
	return queries.get_stock_movement(from_date, to_date)
