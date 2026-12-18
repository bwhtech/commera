"""Public demo sandbox configuration, constants, and reset schedule helpers."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import frappe

DEMO_MERCHANT_USER = "merchant@demo.commera.cloud"
DEMO_WHOLESALE_USER = "wholesale@demo.commera.cloud"
DEMO_SHOPPER_USER = "shopper@demo.commera.cloud"
DEMO_COMPANY_NAME = "Kora & Loom Retail Pvt. Ltd."
DEMO_COMPANY_GSTIN = "29AABCK4821F1ZO"
DEMO_BUYER_GSTIN_MH = "27AABCM7319K1Z8"
DEMO_BUYER_GSTIN_DL = "07AABCK9154D1ZM"
DEMO_WHOLESALE_PRICE_LIST = "Wholesale Selling"
DEMO_THEME_COOKIE = "commera_demo_theme"
RESET_INTERVAL_HOURS = 3

PROTECTED_DEMO_USERS = frozenset(
	{
		"Administrator",
		"Guest",
		DEMO_MERCHANT_USER,
		DEMO_WHOLESALE_USER,
		DEMO_SHOPPER_USER,
	}
)

DEMO_THEMES_META = (
	{
		"name": "Commera Standard",
		"label": "Commera Standard",
		"tagline": "Clean flagship Sections theme",
		"surface": "#FAF8F5",
		"accent": "#1C1917",
		"swatch": "#E7E2DA",
		"is_builder": False,
	},
	{
		"name": "Atelier Editorial",
		"label": "Atelier Editorial",
		"tagline": "Warm terracotta & serif magazine",
		"surface": "#FAF6F1",
		"accent": "#A84A2F",
		"swatch": "#F0E6DA",
		"is_builder": True,
	},
	{
		"name": "Obsidian Studio",
		"label": "Obsidian Studio",
		"tagline": "High-contrast dark luxury gallery",
		"surface": "#0E0F11",
		"accent": "#D4AF6A",
		"swatch": "#1A1B1F",
		"is_builder": True,
	},
	{
		"name": "Botanical Craft",
		"label": "Botanical Craft",
		"tagline": "Calm sage & organic apothecary",
		"surface": "#F3F6F1",
		"accent": "#2E5B40",
		"swatch": "#E1EAE0",
		"is_builder": True,
	},
)

DEMO_COUPONS = (
	{"code": "WELCOME10", "label": "10% off order"},
	{"code": "FLAT500", "label": "₹500 off ₹2,500+"},
	{"code": "FREESHIP", "label": "Free shipping"},
)


def is_demo_mode() -> bool:
	return bool(frappe.conf.get("commera_demo_mode"))


def get_reset_schedule() -> dict:
	"""Next scheduled reset aligned to UTC 3-hour boundaries so every visitor sees one steady clock."""
	now = datetime.now(UTC)
	interval = int(frappe.conf.get("commera_demo_reset_hours") or RESET_INTERVAL_HOURS)
	next_hour = ((now.hour // interval) + 1) * interval
	base_day = now.replace(hour=0, minute=0, second=0, microsecond=0)
	next_reset = base_day + timedelta(hours=next_hour)
	seconds_remaining = max(0, int((next_reset - now).total_seconds()))
	last_reset_at = frappe.cache.get_value("commera_demo:last_reset_at") or frappe.conf.get(
		"commera_demo_last_reset_at"
	)
	return {
		"interval_hours": interval,
		"next_reset_at": next_reset.isoformat(),
		"next_reset_epoch": int(next_reset.timestamp()),
		"seconds_remaining": seconds_remaining,
		"last_reset_at": last_reset_at or "",
	}
