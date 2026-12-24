# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

"""Shared storefront presentation helpers for gift card statuses, ledgers, and recipient subtitles."""

from __future__ import annotations

import frappe
from frappe import _
from frappe.utils.data import cstr

from commera.gift_cards.recipient import is_truthy_flag
from commera.sdk import format as format_sdk

PRIVATE_CARD_RESPONSE_HEADERS = {
	"Cache-Control": "no-store",
	"X-Robots-Tag": "noindex, nofollow",
	"Referrer-Policy": "no-referrer",
}


def get_gift_card_status_presentation(status: str | None) -> dict:
	"""Return localized badge label, tone token, and status banner copy for a gift card status."""
	normalized = cstr(status).strip()
	mapping = {
		"Active": {
			"key": "active",
			"label": _("Active"),
			"badge_class": "bg-surface-green-2 text-ink-green-8",
			"dot_class": "bg-surface-green-6",
			"banner_class": "border-outline-green-3 bg-surface-green-1 text-ink-green-8",
			"banner": None,
			"redeemable": True,
		},
		"Exhausted": {
			"key": "exhausted",
			"label": _("Used"),
			"badge_class": "bg-surface-gray-2 text-ink-gray-7",
			"dot_class": "bg-on-brand/45",
			"banner_class": "border-outline-gray-3 bg-surface-gray-1 text-ink-gray-7",
			"banner": _("This gift card has been fully used."),
			"redeemable": False,
		},
		"Expired": {
			"key": "expired",
			"label": _("Expired"),
			"badge_class": "bg-surface-amber-2 text-ink-amber-9",
			"dot_class": "bg-surface-amber-6",
			"banner_class": "border-outline-amber-3 bg-surface-amber-1 text-ink-amber-9",
			"banner": _("This gift card has expired and can no longer be redeemed."),
			"redeemable": False,
		},
		"Frozen": {
			"key": "frozen",
			"label": _("Frozen"),
			"badge_class": "bg-surface-amber-2 text-ink-amber-9",
			"dot_class": "bg-surface-amber-6",
			"banner_class": "border-outline-amber-3 bg-surface-amber-1 text-ink-amber-9",
			"banner": _("This gift card is temporarily frozen. Please contact the store for help."),
			"redeemable": False,
		},
		"Disabled": {
			"key": "disabled",
			"label": _("Disabled"),
			"badge_class": "bg-surface-gray-2 text-ink-gray-7",
			"dot_class": "bg-on-brand/45",
			"banner_class": "border-outline-gray-3 bg-surface-gray-1 text-ink-gray-7",
			"banner": _("This gift card has been disabled and can no longer be used."),
			"redeemable": False,
		},
		"Scheduled": {
			"key": "scheduled",
			"label": _("Scheduled"),
			"badge_class": "bg-surface-blue-2 text-ink-blue-8",
			"dot_class": "bg-surface-blue-6",
			"banner_class": "border-outline-blue-3 bg-surface-blue-1 text-ink-blue-8",
			"banner": _("This gift card is scheduled for delivery and will activate once delivered."),
			"redeemable": False,
		},
	}
	return mapping.get(
		normalized,
		{
			"key": normalized.lower() or "unknown",
			"label": _(normalized) if normalized else _("Unknown"),
			"badge_class": "bg-surface-gray-2 text-ink-gray-7",
			"dot_class": "bg-on-brand/45",
			"banner_class": "border-outline-gray-3 bg-surface-gray-1 text-ink-gray-7",
			"banner": None,
			"redeemable": False,
		},
	)


def get_transaction_type_label(transaction_type: str | None) -> str:
	labels = {
		"Issue": _("Issued"),
		"Redeem": _("Redeemed"),
		"Refund": _("Refunded"),
		"Credit": _("Balance added"),
		"Debit": _("Balance deducted"),
		"Expire": _("Expired"),
		"Disable": _("Disabled"),
		"Breakage": _("Breakage"),
	}
	key = cstr(transaction_type).strip()
	return labels.get(key, _(key) if key else "")


def format_recipient_summary(raw_attributes: dict | str | None) -> str:
	"""Format a localized one-line recipient subtitle for a gift card line item."""
	if not raw_attributes:
		return ""
	attributes = frappe.parse_json(raw_attributes) if isinstance(raw_attributes, str) else raw_attributes
	if not isinstance(attributes, dict) or not is_truthy_flag(attributes.get("send_to_recipient")):
		return ""
	name = cstr(attributes.get("recipient_name")).strip()
	email = cstr(attributes.get("recipient_email")).strip()
	send_on = cstr(attributes.get("send_on")).strip()
	if not name and not email:
		return ""
	who = f"{name} ({email})" if name and email else (name or email)
	parts = [_("Recipient: {0}").format(who)]
	if send_on:
		formatted_date = format_sdk.date(send_on, "medium") or send_on
		parts.append(_("Sends on {0}").format(formatted_date))
	return " · ".join(parts)


def build_gift_card_page_context(context):
	"""Populate shared context and private security headers for tokenized /gift-cards/<token> pages."""
	from commera import seo
	from commera.branding import get_configured_brand_assets
	from commera.gift_cards.emails import EMAIL_RECEIVED
	from commera.notifications import is_customer_email_enabled
	from commera.sdk import gift_cards as gift_cards_sdk
	from commera.store_frame import get_shop_details

	context.no_cache = 1
	# Set private security headers before lookup so 404 responses also never leak tokens.
	context.response_headers = dict(PRIVATE_CARD_RESPONSE_HEADERS)

	token = cstr(context.get("token") or frappe.form_dict.get("token")).strip()
	gift_card = gift_cards_sdk.get_card_view(token)
	shop_name = cstr(context.get("shop_name") or get_shop_details().get("name")).strip()
	recipient_email_enabled = bool(is_customer_email_enabled(EMAIL_RECEIVED))

	status_view = get_gift_card_status_presentation(gift_card["status"])
	if gift_card["status"] == "Scheduled":
		if recipient_email_enabled and gift_card.get("formatted_send_on"):
			status_view["banner"] = _("This gift card is scheduled for delivery on {0}.").format(
				gift_card["formatted_send_on"]
			)
		elif not recipient_email_enabled:
			status_view["banner"] = (
				_("This gift card activates on {0}.").format(gift_card["formatted_send_on"])
				if gift_card.get("formatted_send_on")
				else _("This gift card is scheduled and will activate on its start date.")
			)

	context.gift_card = gift_card
	context.status_view = status_view
	context.recipient_email_enabled = recipient_email_enabled
	context.template_suffix = gift_card.get("template_suffix")
	context.configured_brand_logo = get_configured_brand_assets().logo
	context.shop_initial = (shop_name[:1] or "C").upper()
	context.seo = seo.build_page_seo({"noindex": 1}, display_name=_("Gift card"))
	return context
