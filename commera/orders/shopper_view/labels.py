import re
from datetime import datetime

from frappe import _
from frappe.utils.data import cstr, get_datetime, getdate, now_datetime

from commera.localization.formatter import Formatter
from commera.orders.return_window import get_next_return_by, get_return_coverage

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


def has_time_component(value) -> bool:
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
