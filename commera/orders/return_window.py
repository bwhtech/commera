# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt
"""Each parcel has its own return window, from its delivery date to the end of the day `return_period` days
later, in the store's time zone. Another parcel never moves it."""

from datetime import date, datetime, time

import frappe
from frappe.utils.data import add_days, cint, getdate


def get_return_period() -> int:
	return cint(frappe.get_cached_value("Commera Settings", "Commera Settings", "return_period"))


def get_last_return_date(delivered_at: datetime | None, return_period: int) -> date | None:
	"""None before delivery, and when the store takes no online returns."""
	if not delivered_at or cint(return_period) <= 0:
		return None
	return getdate(add_days(getdate(delivered_at), cint(return_period)))


def is_window_open(last_return_date: date | None) -> bool:
	return bool(last_return_date) and getdate() <= last_return_date


def group_return_windows(lines_by_item: dict) -> list[dict]:
	"""The units still to return, by the day their window closes, soonest first."""
	windows = {}
	for item_code, lines in lines_by_item.items():
		for line, qty in lines:
			if line.last_return_date:
				items = windows.setdefault(line.last_return_date, {})
				items[item_code] = items.get(item_code, 0) + qty
	return [
		{
			"return_by": datetime.combine(last_date, time(23, 59, 59)),
			"is_open": is_window_open(last_date),
			"items": windows[last_date],
		}
		for last_date in sorted(windows)
	]


def get_next_return_by(windows: list[dict]) -> datetime | None:
	"""The first window still open to close: the only date that holds for every unit it can cover."""
	return next((window["return_by"] for window in windows if window["is_open"]), None)


def get_return_coverage(windows: list[dict]) -> str | None:
	"""What one return date can say: "all" units, only "some" of them, or dates that "vary"."""
	open_count = sum(window["is_open"] for window in windows)
	if not open_count:
		return None
	if open_count > 1:
		return "vary"
	return "all" if len(windows) == 1 else "some"
