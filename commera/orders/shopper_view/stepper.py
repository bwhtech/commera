from datetime import datetime

from frappe import _
from frappe.utils.data import getdate, now_datetime

from commera.orders.shopper_view.labels import (
	format_compact_date,
	format_short_date,
	format_time_label,
	has_time_component,
)


def build_stepper(
	badge_key: str,
	placed_on,
	packages: list[dict],
	unfulfilled_items: list[dict],
	payment_summary: dict | None = None,
	returned_on=None,
	now: datetime | None = None,
	is_store_pickup: bool = False,
) -> list[dict]:
	now = now or now_datetime()
	shipped_label = _("Ready for pickup") if is_store_pickup else _("Shipped")
	delivered_label = _("Picked up") if is_store_pickup else _("Delivered")

	if badge_key in ("cancelled", "refunded") or badge_key.startswith("gift_card_"):
		return []

	if badge_key == "returned":
		delivered_dates = [p.get("delivered_at") for p in packages if p.get("delivered_at")]
		delivered_ts = max(delivered_dates) if delivered_dates else None
		refunded = bool(payment_summary and payment_summary.get("state_key") == "refunded")
		refunded_label = payment_summary.get("refunded_on_label", "") if payment_summary else ""
		specs = [
			("delivered", delivered_label, delivered_ts, "done"),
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
				date_label, full_date = format_stepper_timestamp(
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
	ship_sub = ""
	if badge_key == "partly_fulfilled":
		ship_sub = _("Partly ready") if is_store_pickup else _("Partly shipped")

	delivered_count = sum(1 for p in packages if p.get("status") == "delivered" and not p.get("all_returned"))
	deliv_sub = ""
	if badge_key == "partly_delivered":
		deliv_sub = _("1 package") if delivered_count <= 1 else _("{0} packages").format(delivered_count)

	steps_spec = [
		("placed", _("Placed"), "", placed_on),
		("preparing", _("Preparing"), prep_sub, prep_ts),
		("shipped", shipped_label, ship_sub, earliest_ship),
		("delivered", delivered_label, deliv_sub, latest_delivered),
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
			date_label, full_date = format_stepper_timestamp(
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


def format_stepper_timestamp(raw_ts, now: datetime, *, show_time_today: bool = False) -> tuple[str, str]:
	delta_days = (getdate(now) - getdate(raw_ts)).days
	short_date = format_short_date(raw_ts)
	if delta_days == 0:
		if show_time_today and has_time_component(raw_ts):
			time_str = format_time_label(raw_ts)
			return time_str, _("{0}, {1}").format(short_date, time_str)
		return _("Today"), short_date
	return format_compact_date(raw_ts, now), short_date
