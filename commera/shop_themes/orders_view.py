import re
from datetime import datetime
from urllib.parse import quote

import frappe
from frappe import _, _lt
from frappe.utils.data import cint, cstr, flt, get_datetime, getdate, now_datetime

from commera.commera_payment_gateways.shopper_payment import get_order_gateway_details
from commera.discounts.allocations import get_order_discount_rows
from commera.gift_cards.accounting import GIFT_CARD_PAYMENT_MODE
from commera.gift_cards.checkout import is_digital_only_doc
from commera.gift_cards.presentation import format_recipient_summary, get_order_payment_breakdown
from commera.localization import url as localized_url
from commera.localization.formatter import Formatter
from commera.orders.access import OWNER_ACCESS, get_shopper_order_condition
from commera.orders.cancellation import can_cancel_order
from commera.orders.packages import (
	get_delivered_at,
	get_undated_shipments,
	read_order_packages,
	read_package_shipments,
	resolve_package_hold,
	resolve_package_status,
)
from commera.orders.payments import (
	describe_payment_method,
	describe_payment_state,
	read_paid_orders,
)
from commera.orders.return_window import get_next_return_by, get_return_coverage
from commera.orders.returns import read_return_windows
from commera.sdk import account as shopper_account
from commera.sdk.orders import read_order_results
from commera.shipping.pickup import get_directions_url, get_pickup_addresses
from commera.shipping.tracking import read_delivered_scans

# By what one date can say about the units left to return: see get_return_coverage.
RETURN_SUMMARIES = {
	"all": _lt("Returnable until {0}"),
	"some": _lt("Some items returnable until {0}"),
	"vary": _lt("First return window closes {0}"),
}
RETURN_HEADLINES = {
	"all": _lt("Eligible for return until {0}"),
	"some": _lt("Some items are eligible for return until {0}"),
	"vary": _lt("Return dates vary by package. The first is {0}"),
}

LIST_FILTERS = ("all", "attention", "active", "delivered", "closed")
MAX_FILTER_SCAN = 200

CARRIER_STATUS_LABELS = {
	"Out For Delivery": "Out for delivery",
	"In Transit": "In transit",
	"Picked Up": "Picked up",
	"Pickup Scheduled": "Pickup scheduled",
	"Ready To Ship": "Ready to ship",
	"Delivered": "Delivered",
	"Undelivered": "Delivery attempted",
	"RTO": "Returning to sender",
	"On Hold": "On hold",
}


def short_order_id(name: str | int) -> str:
	text = cstr(name)
	match = re.search(r"-(\d+)$", text)
	return f"#{match.group(1)}" if match else f"#{text}"


def normalize_carrier_status(raw: str | None) -> str:
	text = cstr(raw).strip()
	if not text:
		return ""
	return _(CARRIER_STATUS_LABELS.get(text, text))


def format_short_date(value) -> str:
	if not value:
		return ""
	return Formatter.current().date(value, "medium")


def format_return_label(windows: list[dict], labels: dict) -> str:
	coverage = get_return_coverage(windows)
	if not coverage:
		return ""
	return str(labels[coverage]).format(format_short_date(get_next_return_by(windows)))


def format_item_return_dates(item_code: str, windows: list[dict]) -> str:
	"""When each unit of one item must go back, as units in different packages can differ."""
	dates = [
		(window["items"][item_code], format_short_date(window["return_by"]))
		for window in windows
		if window["is_open"] and item_code in window["items"]
	]
	if len(dates) == 1:
		return _("Return by {0}").format(dates[0][1])
	return " · ".join(_("{0} by {1}").format(f"{qty:g}", by) for qty, by in dates)


def format_compact_date(value, now: datetime | None = None) -> str:
	"""Drop the year when it matches the current year (e.g. 'Dec 9'); otherwise full medium date."""
	if not value:
		return ""
	dt = get_datetime(value)
	ref = now or now_datetime()
	if dt.year == ref.year:
		return dt.strftime("%b ") + str(dt.day)
	return format_short_date(dt)


def format_day_label(
	value,
	now: datetime | None = None,
	*,
	lowercase_relative: bool = False,
	include_year: bool = False,
	with_on_prefix: bool = False,
) -> str:
	"""Unified date rule: 'Today'/'Yesterday' within 48 hours; absolute compact or medium date beyond."""
	if not value:
		return ""
	dt = get_datetime(value)
	ref = now or now_datetime()
	delta_days = (getdate(ref) - getdate(dt)).days
	if delta_days == 0:
		return _("today") if lowercase_relative else _("Today")
	if delta_days == 1:
		return _("yesterday") if lowercase_relative else _("Yesterday")
	formatted = format_short_date(dt) if include_year else format_compact_date(dt, ref)
	return _("on {0}").format(formatted) if with_on_prefix else formatted


def _has_time_component(value) -> bool:
	if isinstance(value, datetime):
		return True
	if isinstance(value, str):
		return ":" in value
	return False


def format_time_label(value) -> str:
	if not value:
		return ""
	dt = get_datetime(value)
	hour = dt.hour % 12 or 12
	ampm = "AM" if dt.hour < 12 else "PM"
	return f"{hour}:{dt.minute:02d} {ampm}"


def format_event_timestamp(value, now: datetime | None = None) -> str:
	if not value:
		return ""
	dt = get_datetime(value)
	ref = now or now_datetime()
	time_str = format_time_label(dt)
	delta_days = (getdate(ref) - getdate(dt)).days
	if delta_days == 0:
		return _("Today, {0}").format(time_str)
	if delta_days == 1:
		return _("Yesterday, {0}").format(time_str)
	if dt.year == ref.year:
		day_month = dt.strftime("%b ") + str(dt.day)
		return _("{0}, {1}").format(day_month, time_str)
	return _("{0}, {1}").format(format_short_date(dt), time_str)


def format_money_plain(amount: float, currency: str | None) -> str:
	return Formatter.current().money_text(amount, currency)


def format_item_count(count: int) -> str:
	return _("1 unit") if count == 1 else _("{0} units").format(count)


def build_product_summary(items: list[dict]) -> dict:
	if not items:
		return {"primary_title": _("Order items"), "extra_count": 0, "thumbnails": []}
	primary_title = cstr(items[0].get("title") or items[0].get("item_code"))
	extra_count = max(len(items) - 1, 0)
	thumbnails = [item.get("image") for item in items[:3]]
	return {
		"primary_title": primary_title,
		"extra_count": extra_count,
		"thumbnails": thumbnails,
	}


def _read_orders_package_signals(order_names: list[str]) -> dict[str, dict]:
	"""Batch-read package counts, holds, latest shipment statuses, and delivery dates for list rows."""
	signals = {
		name: {
			"packages_count": 0,
			"delivered_count": 0,
			"shipped_count": 0,
			"out_for_delivery": False,
			"preparing_count": 0,
			"held": None,
			"allocated_qty": 0.0,
			"delivered_at": None,
		}
		for name in order_names
	}
	if not order_names:
		return signals

	dn_items = frappe.get_all(
		"Delivery Note Item",
		filters={"against_sales_order": ["in", order_names], "docstatus": ["<", 2]},
		fields=["parent", "against_sales_order", "qty"],
	)
	if not dn_items:
		return signals

	dn_to_orders: dict[str, set[str]] = {}
	dn_qty_by_order: dict[tuple[str, str], float] = {}
	for row in dn_items:
		dn = cstr(row.parent)
		so = cstr(row.against_sales_order)
		dn_to_orders.setdefault(dn, set()).add(so)
		dn_qty_by_order[(dn, so)] = dn_qty_by_order.get((dn, so), 0.0) + flt(row.qty)

	notes = frappe.get_all(
		"Delivery Note",
		filters={"name": ["in", list(dn_to_orders)], "docstatus": ["<", 2], "is_return": 0},
		fields=[
			"name",
			"docstatus",
			"posting_date",
			"posting_time",
			"modified",
			"custom_fulfilment_status",
			"custom_fulfilment_on_hold",
			"custom_hold_reason",
			"custom_hold_note",
			"custom_held_at",
			"custom_delivered_at",
		],
	)
	if not notes:
		return signals

	shipments_by_dn = read_package_shipments([cstr(n.name) for n in notes])
	scans = read_delivered_scans(get_undated_shipments(notes, shipments_by_dn))

	for note in notes:
		dn_name = cstr(note.name)
		shipment = shipments_by_dn.get(dn_name)
		status = resolve_package_status(note, shipment)
		held = resolve_package_hold(note, shipment)
		is_ofd = bool(shipment and cstr(shipment.custom_shipment_status) == "Out For Delivery")
		delivered_at = get_delivered_at(note, shipment, scans)
		for so_name in dn_to_orders.get(dn_name, ()):
			sig = signals.get(so_name)
			if not sig:
				continue
			sig["packages_count"] += 1
			sig["allocated_qty"] += dn_qty_by_order.get((dn_name, so_name), 0.0)
			if held and not sig["held"]:
				sig["held"] = held
			if status == "delivered":
				sig["delivered_count"] += 1
				if delivered_at and (
					not sig["delivered_at"] or cstr(delivered_at) > cstr(sig["delivered_at"])
				):
					sig["delivered_at"] = delivered_at
			elif status == "fulfilled":
				sig["shipped_count"] += 1
				if is_ofd:
					sig["out_for_delivery"] = True
			else:
				sig["preparing_count"] += 1
	return signals


def _resolve_customer_stage(order: dict, sig: dict) -> dict:
	stage_key = order["stage"]["key"]
	if stage_key == "cancelled":
		return {"key": "cancelled", "label": _("Cancelled")}
	if stage_key == "returned":
		return {"key": "returned", "label": _("Returned")}
	if sig.get("held"):
		return {"key": "on_hold", "label": _("On hold")}
	if stage_key == "delivered":
		return {"key": "delivered", "label": _("Delivered")}
	if stage_key == "partly_fulfilled":
		if sig.get("delivered_count", 0) > 0:
			return {"key": "partly_delivered", "label": _("Partly delivered")}
		return {"key": "partly_fulfilled", "label": _("Partly shipped")}
	if stage_key in ("shipped", "fulfilled"):
		if sig.get("out_for_delivery"):
			return {"key": "out_for_delivery", "label": _("Out for delivery")}
		return {"key": "shipped", "label": _("In transit")}
	if stage_key == "packed":
		return {"key": "packed", "label": _("Packed")}
	if stage_key == "delivery_note_drafted":
		return {"key": "delivery_note_drafted", "label": _("Preparing")}
	if stage_key == "to_fulfil":
		return {"key": "to_fulfil", "label": _("Preparing")}
	if stage_key == "confirmation_pending":
		return {"key": "confirmation_pending", "label": _("Order placed")}
	return order["stage"]


def _resolve_bucket(badge_key: str) -> str:
	if badge_key == "on_hold":
		return "attention"
	if badge_key in ("delivered", "partially_returned"):
		return "delivered"
	if badge_key in ("cancelled", "returned"):
		return "closed"
	return "active"


def _build_list_next_step(
	order: dict, badge: dict, sig: dict, payment_state: dict, return_period: int
) -> tuple[str, bool, str]:
	"""Return `(summary_text, is_urgent, hold_reason)` without echoing the status badge label."""
	key = badge["key"]
	currency = order["currency"]
	total_amount = flt(order.get("rounded_total") or order.get("grand_total"))

	if key == "on_hold" and sig.get("held"):
		reason = cstr(sig["held"].get("reason") or _("Needs your confirmation"))
		return _("Action needed · {0}").format(reason), True, reason

	if key == "cancelled":
		if payment_state["key"] == "refunded":
			return _("Refunded {0}").format(format_money_plain(total_amount, currency)), False, ""
		if payment_state["key"] == "partially_refunded":
			return _("Refund partially issued"), False, ""
		if payment_state["key"] in ("paid", "partially_paid"):
			return _("Refund pending"), False, ""
		return _("Not charged"), False, ""

	if key == "returned":
		if payment_state["key"] == "refunded":
			return _("Refunded {0}").format(format_money_plain(total_amount, currency)), False, ""
		if payment_state["key"] == "partially_refunded":
			return _("Refund partially issued"), False, ""
		return _("Return completed"), False, ""

	if key == "delivered":
		delivered_date = format_day_label(sig.get("delivered_at"), lowercase_relative=True)
		parts = [_("Delivered {0}").format(delivered_date)] if delivered_date else [_("All items delivered")]
		if return_period:
			windows = read_return_windows(order["name"], return_period)
			if label := format_return_label(windows, RETURN_SUMMARIES):
				parts.append(label)
		return " · ".join(parts), False, ""

	if key in ("partly_delivered", "partly_fulfilled"):
		total_qty = sum(flt(item["qty"]) for item in order["items"])
		unfulfilled = max(int(round(total_qty - sig.get("allocated_qty", 0.0))), 0)
		parts = []
		if sig.get("delivered_count"):
			n = sig["delivered_count"]
			parts.append(_("1 package delivered") if n == 1 else _("{0} packages delivered").format(n))
		if sig.get("shipped_count"):
			n = sig["shipped_count"]
			parts.append(_("1 in transit") if n == 1 else _("{0} in transit").format(n))
		if sig.get("preparing_count"):
			n = sig["preparing_count"]
			parts.append(_("1 preparing") if n == 1 else _("{0} preparing").format(n))
		if unfulfilled > 0:
			parts.append(
				_("1 unit awaiting shipment")
				if unfulfilled == 1
				else _("{0} units awaiting shipment").format(unfulfilled)
			)
		return " · ".join(parts) if parts else _("Shipping in separate packages"), False, ""

	if key == "out_for_delivery":
		if payment_state["key"] == "cod":
			return (
				_("Arriving today · Pay {0} on delivery").format(format_money_plain(total_amount, currency)),
				False,
				"",
			)
		return _("Arriving today with courier"), False, ""

	if key == "shipped":
		if payment_state["key"] == "cod":
			return (
				_("On the way · Pay {0} on delivery").format(format_money_plain(total_amount, currency)),
				False,
				"",
			)
		return _("On the way to your address"), False, ""

	if key in ("packed", "delivery_note_drafted"):
		return _("Packing your items for dispatch"), False, ""

	if key == "to_fulfil":
		return _("Confirmed · Ships soon"), False, ""

	if key == "confirmation_pending":
		if payment_state["key"] == "cod":
			return _("Awaiting store confirmation · Cash on delivery"), False, ""
		return _("Awaiting store confirmation"), False, ""

	return "", False, ""


def build_order_list_view(page: int = 1, page_size: int = 10, status_filter: str = "all") -> dict:
	shopper = shopper_account.get_shopper()
	status_filter = status_filter if status_filter in LIST_FILTERS else "all"
	page = max(cint(page), 1)
	page_size = min(max(cint(page_size), 1), 50)

	sales_order = frappe.qb.DocType("Sales Order")
	from pypika import Order as PypikaOrder

	condition = get_shopper_order_condition(shopper)
	all_names = (
		frappe.qb.from_(sales_order)
		.select(sales_order.name)
		.where(condition)
		.orderby(sales_order.creation, order=PypikaOrder.desc)
		.limit(MAX_FILTER_SCAN)
		.run(pluck=True)
	)
	if not all_names:
		return {
			"orders": [],
			"total": 0,
			"all_total": 0,
			"page": 1,
			"page_size": page_size,
			"page_count": 1,
			"filter": status_filter,
			"counts": {k: 0 for k in LIST_FILTERS},
			"attention_orders": [],
		}

	raw_orders = read_order_results(all_names, (), include_tags=False)
	str_names = [cstr(name) for name in all_names if cstr(name) in raw_orders]
	signals = _read_orders_package_signals(str_names)
	so_meta = {
		cstr(r.name): r
		for r in frappe.get_all(
			"Sales Order",
			filters={"name": ["in", str_names]},
			fields=[
				"name",
				"docstatus",
				"currency",
				"conversion_rate",
				"grand_total",
				"rounded_total",
				"custom_ecommerce_payment_mode",
			],
		)
	}
	paid_orders = read_paid_orders(str_names, orders=so_meta)
	return_period = cint(frappe.get_cached_value("Commera Settings", "Commera Settings", "return_period"))

	enriched = []
	counts = {k: 0 for k in LIST_FILTERS}
	attention_orders = []
	for name in str_names:
		order = shopper_account.without_staff_fields(raw_orders[name])
		sig = signals.get(name, {})
		meta = so_meta.get(name)
		payment_state = (
			describe_payment_state(meta, paid_orders) if meta else {"key": "paid", "label": _("Paid")}
		)
		badge = _resolve_customer_stage(order, sig)
		bucket = _resolve_bucket(badge["key"])
		next_step, is_urgent, hold_reason = _build_list_next_step(
			order, badge, sig, payment_state, return_period
		)
		item_count = int(sum(flt(i["qty"]) for i in order["items"]))
		product_summary = build_product_summary(order["items"])
		total_amount = flt(order.get("rounded_total") or order.get("grand_total"))

		row = {
			**order,
			"short_id": short_order_id(name),
			"badge": badge,
			"bucket": bucket,
			"next_step": next_step,
			"hold_reason": hold_reason,
			"is_urgent": is_urgent,
			"item_count": item_count,
			"item_count_label": format_item_count(item_count),
			"product_summary": product_summary,
			"payment_state": payment_state,
			"total_amount": total_amount,
			"is_closed_total": badge["key"] in ("cancelled", "returned"),
		}
		enriched.append(row)
		counts["all"] += 1
		counts[bucket] += 1
		if bucket == "attention":
			attention_orders.append(row)

	filtered = enriched if status_filter == "all" else [r for r in enriched if r["bucket"] == status_filter]
	total = len(filtered)
	page_count = max(((total + page_size - 1) // page_size), 1)
	page = min(page, page_count)
	start = (page - 1) * page_size
	page_rows = filtered[start : start + page_size]

	return {
		"orders": page_rows,
		"total": total,
		"all_total": counts["all"],
		"page": page,
		"page_size": page_size,
		"page_count": page_count,
		"filter": status_filter,
		"counts": counts,
		"attention_orders": attention_orders,
	}


def _read_shipment_events_map(shipment_names: list[str]) -> dict[str, list[dict]]:
	if not shipment_names:
		return {}
	now = now_datetime()
	events_by_shipment: dict[str, list[dict]] = {}
	for ev in frappe.get_all(
		"Shipping Tracking Event",
		filters={"parent": ["in", shipment_names], "parenttype": "Shipment"},
		fields=["parent", "timestamp", "status", "location", "message"],
		order_by="timestamp desc",
	):
		events_by_shipment.setdefault(cstr(ev.parent), []).append(
			{
				"timestamp": cstr(ev.timestamp),
				"time_label": format_event_timestamp(ev.timestamp, now),
				"status": normalize_carrier_status(ev.status),
				"location": cstr(ev.location or ""),
				"message": cstr(ev.message or normalize_carrier_status(ev.status)),
			}
		)
	return events_by_shipment


def _get_support_contact(order_name: str = "") -> dict:
	email = (
		frappe.db.get_single_value("Commera Settings", "support_email")
		if frappe.get_meta("Commera Settings").has_field("support_email")
		else None
	)
	if not email:
		email = frappe.db.get_value(
			"Email Account", {"default_outgoing": 1, "enable_outgoing": 1}, "email_id"
		)
	if email:
		subject = _("Order {0}").format(order_name) if order_name else _("Order support")
		return {
			"email": email,
			"href": f"mailto:{email}?subject={quote(subject)}",
			"is_email": True,
		}
	# Fall back to store contact page so "Contact support" is always a real, working action.
	contact_route = None
	if frappe.db.exists("DocType", "Shop Web Page"):
		contact_route = frappe.db.get_value(
			"Shop Web Page",
			{
				"published": 1,
				"route": [
					"in",
					["contact", "contact-us", "support", "help", "pages/contact", "pages/contact-us"],
				],
			},
			"route",
		)
	href = localized_url(f"/{contact_route.lstrip('/')}") if contact_route else localized_url("/contact")
	return {"email": None, "href": href, "is_email": False}


def _format_stepper_timestamp(raw_ts, now: datetime, *, show_time_today: bool = False) -> tuple[str, str]:
	delta_days = (getdate(now) - getdate(raw_ts)).days
	short_date = format_short_date(raw_ts)
	if delta_days == 0:
		if show_time_today and _has_time_component(raw_ts):
			time_str = format_time_label(raw_ts)
			return time_str, _("{0}, {1}").format(short_date, time_str)
		return _("Today"), short_date
	return format_compact_date(raw_ts, now), short_date


def _build_stepper(
	badge_key: str,
	placed_on,
	packages: list[dict],
	unfulfilled_items: list[dict],
	payment_summary: dict | None = None,
	returned_on=None,
	now: datetime | None = None,
) -> list[dict]:
	now = now or now_datetime()

	if badge_key == "cancelled":
		return []

	if badge_key == "returned":
		delivered_dates = [p.get("delivered_at") for p in packages if p.get("delivered_at")]
		delivered_ts = max(delivered_dates) if delivered_dates else None
		refunded = bool(payment_summary and payment_summary.get("state_key") == "refunded")
		refunded_label = payment_summary.get("refunded_on_label", "") if payment_summary else ""
		specs = [
			("delivered", _("Delivered"), delivered_ts, "done"),
			("returned", _("Returned"), returned_on or delivered_ts, "done" if refunded else "current"),
			("refunded", _("Refunded"), None, "done" if refunded else "upcoming"),
		]
		steps = []
		for key, label, raw_ts, state in specs:
			date_label = ""
			full_date = ""
			if key == "refunded" and refunded and refunded_label:
				date_label = format_compact_date(refunded_label, now) if refunded_label else ""
				full_date = refunded_label
			elif raw_ts and state in ("done", "current"):
				date_label, full_date = _format_stepper_timestamp(
					raw_ts, now, show_time_today=(key == "delivered")
				)
			steps.append(
				{
					"key": key,
					"label": label,
					"sublabel": "",
					"state": state,
					"sr_state": _("Completed")
					if state == "done"
					else (_("Current step") if state == "current" else _("Upcoming")),
					"date": date_label,
					"full_date": full_date,
				}
			)
		return steps

	rank_map = {
		"confirmation_pending": 0,
		"to_fulfil": 1,
		"delivery_note_drafted": 1,
		"packed": 1,
		"on_hold": 1,
		"partly_fulfilled": 2,
		"shipped": 2,
		"fulfilled": 2,
		"out_for_delivery": 2,
		"partly_delivered": 3,
		"delivered": 3,
	}
	current = rank_map.get(badge_key, 0)

	shipped_dates = [p.get("fulfilled_at") for p in packages if p.get("fulfilled_at")]
	delivered_dates = [p.get("delivered_at") for p in packages if p.get("delivered_at")]
	created_dates = [p.get("created_at") for p in packages if p.get("created_at")]

	earliest_ship = min(shipped_dates) if shipped_dates else None
	latest_delivered = max(delivered_dates) if delivered_dates else None

	# Preparing date: earliest package creation or placement/confirmation date,
	# clamped chronologically between placed_on and earliest shipment/delivery.
	prep_ts = min(created_dates) if created_dates else (placed_on if current >= 1 else None)
	if prep_ts and earliest_ship and getdate(prep_ts) > getdate(earliest_ship):
		prep_ts = earliest_ship
	if prep_ts and latest_delivered and getdate(prep_ts) > getdate(latest_delivered):
		prep_ts = latest_delivered
	if prep_ts and placed_on and getdate(prep_ts) < getdate(placed_on):
		prep_ts = placed_on

	# Fixed 4-step mental model: Placed -> Preparing -> Shipped -> Delivered.
	# Each step keeps its own factual date (Shipped always uses earliest_ship; partial delivery sits on Delivered).
	prep_sub = _("On hold") if badge_key == "on_hold" else ""
	ship_sub = _("Partly shipped") if badge_key == "partly_fulfilled" else ""

	delivered_count = sum(1 for p in packages if p.get("status") == "delivered" and not p.get("all_returned"))
	deliv_sub = ""
	if badge_key == "partly_delivered":
		deliv_sub = _("1 package") if delivered_count <= 1 else _("{0} packages").format(delivered_count)

	steps_spec = [
		("placed", _("Placed"), "", placed_on),
		("preparing", _("Preparing"), prep_sub, prep_ts),
		("shipped", _("Shipped"), ship_sub, earliest_ship),
		("delivered", _("Delivered"), deliv_sub, latest_delivered),
	]
	has_unshipped = bool(unfulfilled_items)
	result = []
	for idx, (key, label, sublabel, raw_ts) in enumerate(steps_spec):
		if idx < current or (badge_key == "delivered" and idx <= 3):
			# On split orders with items still awaiting shipment, show Shipped as partial rather than fully checked.
			state = "partial" if (key == "shipped" and has_unshipped) else "done"
		elif idx == current:
			state = "hold" if (badge_key == "on_hold" and idx == 1) else "current"
		else:
			state = "upcoming"

		show_date = state in ("done", "partial", "current") and bool(raw_ts)
		date_label = ""
		full_date = ""
		if show_date:
			# Show time of day for same-day Shipped/Delivered milestones; compact date for earlier days.
			date_label, full_date = _format_stepper_timestamp(
				raw_ts, now, show_time_today=(key in ("shipped", "delivered"))
			)

		sr_state = {
			"done": _("Completed"),
			"partial": _("Partly completed"),
			"current": _("Current step"),
			"hold": _("Paused — action needed"),
			"upcoming": _("Upcoming"),
		}[state]

		result.append(
			{
				"key": key,
				"label": label,
				"sublabel": sublabel if state in ("current", "hold") else "",
				"state": state,
				"sr_state": sr_state,
				"date": date_label,
				"full_date": full_date,
			}
		)
	return result


def _get_pickup_store(store: str) -> dict | None:
	if not store:
		return None
	address = get_pickup_addresses([store]).get(store)
	if not address:
		return {
			"title": store,
			"address_line1": "",
			"address_line2": "",
			"city": "",
			"state": "",
			"pincode": "",
			"country": "",
			"phone": "",
			"directions_url": None,
		}
	return {
		"title": cstr(address.get("address_title") or store),
		"address_line1": cstr(address.get("address_line1") or ""),
		"address_line2": cstr(address.get("address_line2") or ""),
		"city": cstr(address.get("city") or ""),
		"state": cstr(address.get("state") or ""),
		"pincode": cstr(address.get("pincode") or ""),
		"country": cstr(address.get("country") or ""),
		"phone": cstr(address.get("phone") or ""),
		"directions_url": get_directions_url(address.get("custom_store_location")) or None,
	}


def build_order_detail_view(order_id: str, order_key: str | None = None) -> dict:
	order = shopper_account.get_order(order_id, order_key)
	order_name = cstr(order["name"])
	is_owner = order["access"] == OWNER_ACCESS
	is_limited = order["access"] == "limited"

	so_doc = frappe.get_doc("Sales Order", order_name)
	packages_raw, unfulfilled_raw = read_order_packages(
		order_name, so_doc.items, order_status=so_doc.custom_ecommerce_status
	)

	shipment_names = [p["shipment"] for p in packages_raw if p.get("shipment")]
	shipment_statuses = {}
	if shipment_names:
		for sh in frappe.get_all(
			"Shipment",
			filters={"name": ["in", shipment_names]},
			fields=["name", "custom_shipment_status"],
		):
			shipment_statuses[cstr(sh.name)] = cstr(sh.custom_shipment_status)
	events_by_shipment = _read_shipment_events_map(shipment_names)

	invoice_url = None
	return_info = {
		"can_return": False,
		"return_by": None,
		"return_by_label": "",
		"return_headline": "",
		"windows": [],
		"reasons": [],
		"returned_items": [],
		"pending_items": [],
	}
	if is_owner and not order["is_cancelled"]:
		invoice_url = shopper_account.get_invoice_url(order_name)
		raw_ret = shopper_account.get_return_options(order_name)
		return_info = {
			**raw_ret,
			"return_by_label": format_short_date(raw_ret["return_by"]),
			"return_headline": format_return_label(raw_ret["windows"], RETURN_HEADLINES),
		}

	returned_set = set(return_info.get("returned_items") or [])
	pending_return_set = set(return_info.get("pending_items") or [])

	items_by_line = {cstr(item["line_id"]): item for item in order["items"]}
	items_by_code = {cstr(item["item_code"]): item for item in order["items"]}

	def hydrate_line(raw_line: dict) -> dict:
		base = (
			items_by_line.get(cstr(raw_line.get("so_detail")))
			or items_by_code.get(cstr(raw_line.get("item_code")))
			or {}
		)
		qty = flt(raw_line.get("qty"))
		rate = flt(raw_line.get("rate") or base.get("rate"))
		amount = flt(raw_line.get("amount")) if raw_line.get("amount") is not None else flt(qty * rate)
		code = cstr(raw_line.get("item_code") or base.get("item_code"))
		return {
			"line_id": cstr(raw_line.get("so_detail") or base.get("line_id") or code),
			"item_code": code,
			"title": base.get("title") or code,
			"size": base.get("size"),
			"image": base.get("image"),
			"qty": int(qty) if qty.is_integer() else qty,
			"rate": rate,
			"amount": amount,
			"is_returned": code in returned_set,
			"is_return_pending": code in pending_return_set,
			"recipient_summary": (None if is_limited else format_recipient_summary(base.get("attributes"))),
		}

	unfulfilled_items = (
		[]
		if order["is_cancelled"] or order["stage"]["key"] == "returned"
		else [hydrate_line(l) for l in unfulfilled_raw]
	)
	digital_items = (
		[]
		if order["is_cancelled"]
		else [
			hydrate_line(
				{
					"so_detail": cstr(row.name),
					"item_code": row.item_code,
					"qty": row.qty,
					"rate": row.rate,
					"amount": row.amount,
				}
			)
			for row in so_doc.items
			if cint(row.get("commera_is_gift_card"))
		]
	)

	packages = []
	held_packages = []
	total_packages = len(packages_raw)
	has_unfulfilled = bool(unfulfilled_items)

	for pkg in packages_raw:
		sh_name = pkg.get("shipment")
		sh_status = shipment_statuses.get(sh_name, "") if sh_name else ""
		events = events_by_shipment.get(sh_name, []) if sh_name else []
		pkg_lines = [hydrate_line(line) for line in pkg.get("lines") or []]
		pkg_qty_total = int(sum(flt(l["qty"]) for l in pkg_lines))
		all_returned = bool(pkg_lines) and all(l["is_returned"] for l in pkg_lines)
		is_unshipped_hold = (
			bool(pkg.get("held")) and pkg["status"] == "in_progress" and not pkg.get("tracking")
		)

		if all_returned:
			pkg_badge = {"key": "returned", "label": _("Returned")}
			delivered_date = format_short_date(pkg.get("delivered_at"))
			pkg_subtitle = (
				_("Originally delivered {0}").format(delivered_date)
				if delivered_date
				else _("Items returned")
			)
		elif pkg.get("held"):
			pkg_badge = {"key": "on_hold", "label": _("On hold")}
			pkg_subtitle = cstr(pkg["held"].get("reason") or _("Held at fulfilment"))
			held_packages.append(
				{
					"no": pkg["no"],
					"reason": cstr(pkg["held"].get("reason") or _("On hold")),
					"note": cstr(pkg["held"].get("note") or ""),
				}
			)
		elif pkg["status"] == "delivered":
			pkg_badge = {"key": "delivered", "label": _("Delivered")}
			delivered_date = format_day_label(pkg.get("delivered_at"), lowercase_relative=True)
			pkg_subtitle = _("Delivered {0}").format(delivered_date) if delivered_date else _("Delivered")
		elif pkg["status"] == "fulfilled":
			if sh_status == "Out For Delivery":
				pkg_badge = {"key": "out_for_delivery", "label": _("Out for delivery")}
				pkg_subtitle = _("Out with courier")
			else:
				pkg_badge = {"key": "shipped", "label": _("In transit")}
				pkg_subtitle = _("No delivery estimate yet")
		else:
			pkg_badge = {"key": "delivery_note_drafted", "label": _("Preparing")}
			pkg_subtitle = _("Being packed for dispatch")

		# Consistent package naming: never promise "of 2" when unfulfilled items are still unallocated!
		if is_unshipped_hold and total_packages == 1:
			pkg_title = _("Items on hold")
		elif total_packages > 1 and not has_unfulfilled:
			pkg_title = _("Package {0} of {1}").format(pkg["no"], total_packages)
		elif total_packages > 1:
			pkg_title = _("Package {0}").format(pkg["no"])
		elif all_returned:
			pkg_title = _("Returned package")
		else:
			pkg_title = _("Package")

		# Suppress redundant package badge on single-package or single-group hold cards where title/header already shows it.
		show_badge = (total_packages > 1 or has_unfulfilled) and not (
			is_unshipped_hold and total_packages == 1
		)

		packages.append(
			{
				"id": pkg["id"],
				"no": pkg["no"],
				"total_packages": total_packages,
				"title": pkg_title,
				"status": pkg["status"],
				"badge": pkg_badge,
				"show_badge": show_badge,
				"all_returned": all_returned,
				"subtitle": pkg_subtitle,
				"held": pkg.get("held"),
				"tracking": pkg.get("tracking"),
				"show_track_cta": bool(
					pkg.get("tracking") and pkg["tracking"].get("url") and not all_returned
				),
				"events": events,
				"latest_event": events[0] if events else None,
				"older_events": events[1:] if len(events) > 1 else [],
				"lines": pkg_lines,
				"item_count_label": format_item_count(pkg_qty_total),
				"created_at": pkg.get("created_at"),
				"fulfilled_at": pkg.get("fulfilled_at"),
				"delivered_at": pkg.get("delivered_at"),
			}
		)

	sig = {
		"packages_count": len(packages),
		"delivered_count": sum(1 for p in packages if p["status"] == "delivered" and not p["all_returned"]),
		"shipped_count": sum(1 for p in packages if p["status"] == "fulfilled"),
		"out_for_delivery": any(p["badge"]["key"] == "out_for_delivery" for p in packages),
		"preparing_count": sum(1 for p in packages if p["status"] == "in_progress"),
		"held": held_packages[0] if held_packages else None,
		"allocated_qty": sum(flt(l["qty"]) for p in packages for l in p["lines"]),
		"delivered_at": max((p["delivered_at"] for p in packages if p.get("delivered_at")), default=None),
	}
	badge = _resolve_customer_stage(order, sig)

	paid_orders = read_paid_orders([order_name], orders={order_name: so_doc})
	payment_totals = paid_orders.get(order_name) or frappe._dict(received=0.0, refunded=0.0, refunded_on=None)
	payment_state = describe_payment_state(so_doc, paid_orders)
	total_amount = flt(order.get("rounded_total") or order.get("grand_total"))
	refunded_amount = flt(payment_totals.get("refunded"))
	paid_amount = flt(payment_totals.get("received"))
	cod_due_amount = (
		max(total_amount - paid_amount, 0.0)
		if (payment_state["key"] == "cod" and not order["is_cancelled"] and badge["key"] != "returned")
		else 0.0
	)
	payment_method = None if is_limited else describe_payment_method(order.get("payment_mode"))
	receipt = {} if is_limited else get_order_gateway_details([order_name]).get(order_name, {})

	payment_summary = {
		"state_key": payment_state["key"],
		"label": payment_state["label"],
		"method": payment_method,
		"paid_amount": paid_amount,
		"refunded_amount": refunded_amount,
		"net_paid": max(paid_amount - refunded_amount, 0.0),
		"refunded_on_label": format_short_date(payment_totals.get("refunded_on"))
		if payment_totals.get("refunded_on")
		else "",
		"cod_due_amount": cod_due_amount,
		"is_not_charged": payment_state["key"] == "not_charged",
		"receipt": receipt.get("receipt"),
		"receipt_label": receipt.get("receipt_label"),
		"paid_from": receipt.get("paid_from"),
	}

	# Reconciled order discounts + tax ratio for accurate return refund estimates
	discount_rows = get_order_discount_rows(so_doc)
	items_subtotal = flt(order.get("total"))
	exclusive_tax_total = sum(flt(t["amount"]) for t in order.get("taxes") or [] if not t.get("included"))
	order_discount_total = sum(flt(d["amount"]) for d in discount_rows)
	net_merchandise_total = max(items_subtotal - order_discount_total + exclusive_tax_total, 0.0)
	refund_multiplier = (net_merchandise_total / items_subtotal) if items_subtotal > 0 else 1.0
	has_return_tax_adjustment = exclusive_tax_total > 0 or order_discount_total > 0

	returnable_items = []
	if is_owner and return_info.get("can_return"):
		for item in order["items"]:
			code = cstr(item["item_code"])
			if code in returned_set or code in pending_return_set:
				continue
			eligible_qty = flt(return_info["eligible"].get(code))
			if eligible_qty > 0:
				rate = flt(item["rate"])
				returnable_items.append(
					{
						"item_code": code,
						"title": item["title"],
						"size": item.get("size"),
						"image": item.get("image"),
						"max_qty": int(eligible_qty) if eligible_qty.is_integer() else eligible_qty,
						"rate": rate,
						"refund_per_unit": round(rate * refund_multiplier, 2),
						"return_by_label": format_item_return_dates(code, return_info["windows"]),
					}
				)

	can_return = bool(returnable_items)
	can_cancel = is_owner and can_cancel_order(
		so_doc, check_owner=False, has_held_packages=bool(held_packages)
	)

	cancelled_on_phrase = (
		format_day_label(so_doc.modified, lowercase_relative=True, include_year=True, with_on_prefix=True)
		if order["is_cancelled"]
		else ""
	)
	cancelled_on_label = format_short_date(so_doc.modified) if order["is_cancelled"] else ""
	returned_on = None
	if badge["key"] == "returned":
		ret_notes = frappe.get_all(
			"Delivery Note Item",
			filters={"against_sales_order": order_name, "docstatus": 1, "qty": ["<", 0]},
			fields=["parent"],
			limit=1,
		)
		if ret_notes:
			returned_on = frappe.db.get_value("Delivery Note", ret_notes[0].parent, "posting_date")

	hero_headline, hero_subline = _build_hero_copy(
		order,
		badge,
		sig,
		packages,
		unfulfilled_items,
		payment_summary,
		return_info,
		can_cancel,
		cancelled_on_phrase,
	)
	stepper = _build_stepper(
		badge["key"],
		order["placed_on"],
		packages,
		unfulfilled_items,
		payment_summary=payment_summary,
		returned_on=returned_on,
	)

	unfulfilled_qty_total = int(sum(flt(i["qty"]) for i in unfulfilled_items))
	cancelled_items = (
		[
			hydrate_line(
				{
					"item_code": i["item_code"],
					"so_detail": i["line_id"],
					"qty": i["qty"],
					"rate": i["rate"],
					"amount": i["amount"],
				}
			)
			for i in order["items"]
		]
		if order["is_cancelled"]
		else []
	)
	cancelled_qty_total = int(sum(flt(i["qty"]) for i in cancelled_items))

	hold_is_address = bool(held_packages and "address" in cstr(held_packages[0].get("reason", "")).lower())

	is_digital_only = is_digital_only_doc(so_doc)
	is_store_pickup = bool(cint(so_doc.get("custom_is_store_pickup")))
	pickup_store = (
		None
		if (is_limited or not is_store_pickup)
		else _get_pickup_store(cstr(so_doc.get("custom_store") or ""))
	)
	delivery_option = (
		None if (is_limited or order["is_cancelled"]) else cstr(so_doc.get("custom_delivery_option") or "")
	)
	recipient_name = None
	if not is_limited and not is_store_pickup and order.get("shipping_address"):
		recipient_name = cstr(
			order.get("customer_name") or order["shipping_address"].get("address_title") or ""
		)

	payment_breakdown = (
		{
			"has_gift_cards": False,
			"gift_cards": [],
			"gift_card_total": 0.0,
			"gateway_payments": [],
			"gateway_total": 0.0,
			"remaining_due": 0.0,
		}
		if is_limited
		else get_order_payment_breakdown(so_doc)
	)
	has_gift_card_tender = bool(
		payment_breakdown.get("has_gift_cards") and flt(payment_breakdown.get("gift_card_total")) > 0
	)
	gateway_payments = payment_breakdown.get("gateway_payments") or []
	gateway_label = gateway_payments[0]["label"] if gateway_payments else None
	if (
		not gateway_label
		and payment_summary["method"]
		and order.get("payment_mode") != GIFT_CARD_PAYMENT_MODE
	):
		gateway_label = payment_summary["method"]

	# Specific cancel confirmation message using real payment state and amount.
	if payment_summary["paid_amount"] > 0:
		paid_str = format_money_plain(payment_summary["paid_amount"], order["currency"])
		if has_gift_card_tender and gateway_label and flt(payment_breakdown.get("gateway_total")) > 0:
			cancel_notice = _(
				"This cannot be undone. {0} will be refunded across your original payment methods (gift card and {1})."
			).format(paid_str, gateway_label)
		elif payment_summary["method"]:
			cancel_notice = _("This cannot be undone. {0} will be refunded via {1}.").format(
				paid_str, payment_summary["method"]
			)
		else:
			cancel_notice = _(
				"This cannot be undone. {0} will be refunded to your original payment method once processed."
			).format(paid_str)
	else:
		cancel_notice = _("This cannot be undone. No payment has been collected for this order.")
	if digital_items:
		cancel_notice = f"{cancel_notice} {_('Any gift cards bought in this order will be disabled.')}"

	digital_qty_total = int(sum(flt(i["qty"]) for i in digital_items))

	return {
		"order": order,
		"short_id": short_order_id(order_name),
		"is_owner": is_owner,
		"is_limited": is_limited,
		"is_digital_only": is_digital_only,
		"is_store_pickup": is_store_pickup,
		"pickup_store": pickup_store,
		"is_terminal": badge["key"] in ("cancelled", "returned"),
		"badge": badge,
		"hero_headline": hero_headline,
		"hero_subline": hero_subline,
		"stepper": stepper,
		"hold_alert": held_packages[0] if held_packages else None,
		"hold_is_address": hold_is_address,
		"packages": packages,
		"digital_items": digital_items,
		"digital_count_label": format_item_count(digital_qty_total),
		"unfulfilled_items": unfulfilled_items,
		"unfulfilled_count_label": format_item_count(unfulfilled_qty_total),
		"cancelled_items": cancelled_items,
		"cancelled_count_label": format_item_count(cancelled_qty_total),
		"discount_rows": discount_rows,
		"total_amount": total_amount,
		"payment_summary": payment_summary,
		"payment_breakdown": payment_breakdown,
		"delivery_option": delivery_option,
		"recipient_name": recipient_name,
		"invoice_url": invoice_url,
		"can_cancel": can_cancel,
		"cancel_notice": cancel_notice,
		"can_return": can_return,
		"returnable_items": returnable_items,
		"has_return_tax_adjustment": has_return_tax_adjustment,
		"return_info": return_info,
		"support": _get_support_contact(order_name),
		"cancelled_on_label": cancelled_on_label,
	}


def _build_hero_copy(
	order: dict,
	badge: dict,
	sig: dict,
	packages: list[dict],
	unfulfilled_items: list[dict],
	payment_summary: dict,
	return_info: dict,
	can_cancel: bool,
	cancelled_on_label: str = "",
) -> tuple[str, str]:
	key = badge["key"]
	currency = order["currency"]

	if key == "on_hold":
		hold_reason = cstr((sig.get("held") or {}).get("reason") or "").lower()
		subline = (
			_("We'll resume packing as soon as your delivery address is confirmed")
			if "address" in hold_reason
			else _("We'll resume packing once this hold is resolved")
		)
		return (_("Fulfilment paused"), subline)
	if key == "cancelled":
		date_clause = (
			_("Cancelled {0}").format(cancelled_on_label) if cancelled_on_label else _("Order cancelled")
		)
		p_key = payment_summary["state_key"]
		if p_key == "refunded":
			return (
				date_clause,
				_("Refund of {0} has been issued").format(
					format_money_plain(payment_summary["refunded_amount"], currency)
				),
			)
		if p_key == "partially_refunded":
			return (
				date_clause,
				_("{0} refunded so far").format(
					format_money_plain(payment_summary["refunded_amount"], currency)
				),
			)
		if p_key in ("paid", "partially_paid"):
			return (date_clause, _("Your refund is being processed"))
		return (date_clause, _("This order was cancelled before shipment"))
	if key == "returned":
		if payment_summary["state_key"] == "refunded":
			amount_str = format_money_plain(payment_summary["refunded_amount"], currency)
			if payment_summary["refunded_on_label"]:
				subline = _("{0} refunded on {1}").format(amount_str, payment_summary["refunded_on_label"])
			else:
				subline = _("{0} refunded").format(amount_str)
			return (_("Order returned and refunded"), subline)
		return (_("Order returned"), _("Your returned items have been received"))
	if key == "delivered":
		delivered_phrase = format_day_label(
			sig.get("delivered_at"), lowercase_relative=True, include_year=True, with_on_prefix=True
		)
		headline = (
			_("Delivered {0}").format(delivered_phrase)
			if delivered_phrase
			else _("Your order has been delivered")
		)
		if return_info.get("can_return") and return_info.get("return_headline"):
			return headline, return_info["return_headline"]
		return headline, _("All items in this order have been delivered")
	if key in ("partly_delivered", "partly_fulfilled"):
		delivered_n = sig.get("delivered_count", 0)
		shipped_n = sig.get("shipped_count", 0)
		if unfulfilled_items:
			headline = _("Your order is arriving separately")
		elif len(packages) > 1:
			headline = _("Your order is arriving in {0} packages").format(len(packages))
		else:
			headline = _("Part of your order has shipped")
		bits = []
		if delivered_n:
			bits.append(
				_("1 package delivered")
				if delivered_n == 1
				else _("{0} packages delivered").format(delivered_n)
			)
		if shipped_n:
			bits.append(_("1 in transit") if shipped_n == 1 else _("{0} in transit").format(shipped_n))
		if unfulfilled_items:
			unfulfilled_qty = int(sum(flt(i["qty"]) for i in unfulfilled_items))
			bits.append(
				_("1 unit awaiting shipment")
				if unfulfilled_qty == 1
				else _("{0} units awaiting shipment").format(unfulfilled_qty)
			)
		return headline, " · ".join(bits)
	if key == "out_for_delivery":
		courier = packages[0]["tracking"]["courier"] if packages and packages[0].get("tracking") else ""
		latest_msg = (
			cstr(packages[0]["latest_event"].get("message") or "")
			if packages and packages[0].get("latest_event")
			else ""
		)
		eta_match = re.search(r"(expected\b[^.]+)", latest_msg, re.IGNORECASE)
		eta_text = eta_match.group(1).strip() if eta_match else ""
		if eta_text and packages and packages[0].get("latest_event"):
			# Avoid repeating the promoted ETA verbatim in the latest scan headline right below.
			cleaned = re.sub(
				r"\s*[\u2014\u2013-]\s*expected\b[^.]+", "", latest_msg, flags=re.IGNORECASE
			).strip()
			if cleaned:
				packages[0]["latest_event"]["message"] = cleaned
		# Avoid repeating "today" right underneath the "Arriving today" headline.
		eta_display = re.sub(r"\btoday\s+", "", eta_text, flags=re.IGNORECASE).strip() if eta_text else ""
		if courier and eta_display:
			sub = _("{0} · {1}").format(courier, eta_display)
		elif courier:
			sub = _("{0} · heading to your address").format(courier)
		elif eta_display:
			sub = eta_display[0].upper() + eta_display[1:]
		else:
			sub = _("Out with the courier")
		return _("Arriving today"), sub
	if key == "shipped":
		return _("Your order is on the way"), ""
	if key in ("packed", "delivery_note_drafted"):
		return (
			_("Preparing to ship"),
			_("Packing your items — tracking details will follow once dispatched"),
		)
	if key == "to_fulfil":
		placed_day = format_day_label(order.get("placed_on"))
		confirmed_prefix = _("Confirmed {0}").format(placed_day) if placed_day else _("Confirmed")
		sub = (
			_("{0} · You can cancel before preparation starts").format(confirmed_prefix)
			if can_cancel
			else confirmed_prefix
		)
		return _("Preparing to ship"), sub
	if key == "confirmation_pending":
		sub = (
			_("We'll confirm your order shortly · You can cancel before preparation starts")
			if can_cancel
			else _("We've received your order and will confirm it shortly")
		)
		return _("Order placed"), sub
	return badge["label"], ""
