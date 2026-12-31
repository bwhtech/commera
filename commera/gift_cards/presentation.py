# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

"""Theme-agnostic gift card presentation: semantic tones, hosted page context, and payment breakdowns."""

from __future__ import annotations

import frappe
from frappe import _
from frappe.utils.data import cstr, flt

from commera.checkout.charges import get_charge_amount
from commera.gift_cards.allocations import get_doc_precision, get_gift_card_allocations
from commera.gift_cards.codes import mask_gift_card_code
from commera.gift_cards.recipient import is_truthy_flag
from commera.sdk import format as format_sdk

PRIVATE_CARD_RESPONSE_HEADERS = {
	"Cache-Control": "no-store",
	"X-Robots-Tag": "noindex, nofollow",
	"Referrer-Policy": "no-referrer",
}


def apply_private_card_headers(headers: dict | None = None) -> dict:
	"""Apply no-store / noindex / no-referrer security headers to a response dict or frappe.local."""
	target = headers if headers is not None else getattr(frappe.local, "response_headers", None)
	if target is not None:
		target.update(PRIVATE_CARD_RESPONSE_HEADERS)
	return dict(PRIVATE_CARD_RESPONSE_HEADERS)


def get_gift_card_status_presentation(status: str | None) -> dict:
	"""Return localized status label, theme-agnostic semantic tone, banner copy, and redeemability."""
	normalized = cstr(status).strip()
	mapping = {
		"Active": {
			"key": "active",
			"label": _("Active"),
			"tone": "success",
			"banner": None,
			"redeemable": True,
		},
		"Exhausted": {
			"key": "exhausted",
			"label": _("Used"),
			"tone": "neutral",
			"banner": _("This gift card has been fully used."),
			"redeemable": False,
		},
		"Expired": {
			"key": "expired",
			"label": _("Expired"),
			"tone": "warning",
			"banner": _("This gift card has expired and can no longer be redeemed."),
			"redeemable": False,
		},
		"Frozen": {
			"key": "frozen",
			"label": _("Frozen"),
			"tone": "warning",
			"banner": _("This gift card is temporarily frozen. Please contact the store for help."),
			"redeemable": False,
		},
		"Disabled": {
			"key": "disabled",
			"label": _("Disabled"),
			"tone": "neutral",
			"banner": _("This gift card has been disabled and can no longer be used."),
			"redeemable": False,
		},
		"Scheduled": {
			"key": "scheduled",
			"label": _("Scheduled"),
			"tone": "info",
			"banner": _("This gift card is scheduled for delivery and will activate once delivered."),
			"redeemable": False,
		},
	}
	return mapping.get(
		normalized,
		{
			"key": normalized.lower() or "unknown",
			"label": _(normalized) if normalized else _("Unknown"),
			"tone": "neutral",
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
		"Unredeemed balance": _("Unredeemed balance"),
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
	"""Populate shared context and private security headers for all /gift-cards/<token> routes."""
	from commera.discovery import seo
	from commera.emails.notifications import is_customer_email_enabled
	from commera.gift_cards.emails import EMAIL_RECEIVED
	from commera.sdk import gift_cards as gift_cards_sdk
	from commera.storefront.branding import get_configured_brand_assets
	from commera.storefront.frame import get_shop_details

	context.no_cache = 1
	# Set private security headers before lookup so 404 responses also never leak tokens.
	context.response_headers = apply_private_card_headers()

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
	context.title = _("Gift card")
	context.show_breadcrumb = False
	context.seo = seo.build_page_seo({"noindex": 1}, display_name=_("Gift card"))
	# The page address holds the card's secret token, so no tag may repeat it.
	context.seo["url"] = ""
	context.seo["alternates"] = []
	return context


def get_order_payment_breakdown(sales_order, *, invoice=None) -> dict:
	"""Return masked gift card and gateway payment lines for order emails, pages, and PDF invoices."""
	from commera.gift_cards.accounting import GIFT_CARD_PAYMENT_MODE
	from commera.orders.payments import describe_payment_method, read_order_payments_detail

	empty = {
		"has_gift_cards": False,
		"gift_cards": [],
		"gift_card_total": 0.0,
		"gateway_payments": [],
		"gateway_total": 0.0,
		"remaining_due": 0.0,
	}
	if not sales_order:
		return empty

	precision = get_doc_precision(sales_order)
	allocations = [
		row for row in get_gift_card_allocations(sales_order) if flt(row.get("amount"), precision) > 0
	]
	if not allocations and flt(sales_order.get("commera_gift_card_amount"), precision) <= 0:
		return empty

	gift_cards = []
	for row in allocations:
		masked = cstr(row.get("masked_code")) or mask_gift_card_code(row.get("last_characters"))
		gift_cards.append(
			{
				"gift_card": cstr(row.get("gift_card")),
				"masked_code": masked,
				"last_characters": cstr(row.get("last_characters")),
				"label": _("Gift card ({0})").format(masked),
				"amount": flt(row.get("amount"), precision),
			}
		)
	gift_card_total = flt(
		sum(row["amount"] for row in gift_cards) or sales_order.get("commera_gift_card_amount"),
		precision,
	)

	order_total = flt(get_charge_amount(invoice or sales_order), precision)
	gateway_payments = []
	if getattr(sales_order, "doctype", None) == "Sales Order" and sales_order.get("name"):
		for row in read_order_payments_detail(sales_order.name):
			if row.get("method") == GIFT_CARD_PAYMENT_MODE or flt(row.get("amount"), precision) <= 0:
				continue
			gateway_payments.append({"label": cstr(row["method"]), "amount": flt(row["amount"], precision)})

	payment_mode = cstr(sales_order.get("custom_ecommerce_payment_mode")).strip()
	if (
		not gateway_payments
		and payment_mode
		and payment_mode not in (GIFT_CARD_PAYMENT_MODE, "COD")
		and flt(order_total - gift_card_total, precision) > 0
	):
		gateway_payments.append(
			{
				"label": describe_payment_method(payment_mode) or payment_mode,
				"amount": flt(order_total - gift_card_total, precision),
			}
		)

	gateway_total = flt(sum(row["amount"] for row in gateway_payments), precision)
	if invoice is not None:
		remaining_due = max(flt(invoice.outstanding_amount, precision), 0.0)
	else:
		remaining_due = max(flt(order_total - gift_card_total - gateway_total, precision), 0.0)

	return {
		"has_gift_cards": True,
		"gift_cards": gift_cards,
		"gift_card_total": gift_card_total,
		"gateway_payments": gateway_payments,
		"gateway_total": gateway_total,
		"remaining_due": remaining_due,
	}


def get_refund_payment_method_details(payment_entry_name: str | None) -> dict:
	"""Return method label and gift card flag for a refund Payment Entry."""
	from commera.gift_cards.accounting import GIFT_CARD_PAYMENT_MODE
	from commera.gift_cards.queries import GIFT_CARD_DOCTYPE, TRANSACTION_DOCTYPE

	if not payment_entry_name:
		return {"method": None, "is_gift_card": False, "masked_code": None}
	entry = frappe.db.get_value(
		"Payment Entry", payment_entry_name, ["posting_date", "mode_of_payment"], as_dict=True
	)
	if not entry:
		return {"method": None, "is_gift_card": False, "masked_code": None}
	if entry.mode_of_payment != GIFT_CARD_PAYMENT_MODE:
		return {
			"method": entry.mode_of_payment,
			"is_gift_card": False,
			"masked_code": None,
			"posting_date": entry.posting_date,
		}
	card_name = frappe.db.get_value(
		TRANSACTION_DOCTYPE,
		{"payment_entry": payment_entry_name, "transaction_type": ("in", ["Refund", "Issue"])},
		"gift_card",
	)
	last_characters = (
		frappe.db.get_value(GIFT_CARD_DOCTYPE, card_name, "last_characters") if card_name else None
	)
	masked = mask_gift_card_code(last_characters) if last_characters else None
	label = _("Gift card ({0})").format(masked) if masked else _("Gift Card")
	return {
		"method": label,
		"is_gift_card": True,
		"masked_code": masked,
		"posting_date": entry.posting_date,
	}
