# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

"""Storefront HTTP API for gift card balance checks, shopper wallet, and tokenized card views."""

from __future__ import annotations

import frappe
from frappe.rate_limiter import rate_limit
from frappe.utils.data import cstr

from commera.api.storefront import rate_limited_guest_api
from commera.sdk import gift_cards as gift_cards_sdk
from commera.sdk.types import GiftCardBalance, GiftCardView, ShopperGiftCard


# POST avoids logging secret gift card codes in URL query strings or reverse-proxy access logs.
@rate_limited_guest_api("POST", limit=10, seconds=600)
@frappe.read_only()
def check_balance(code: str) -> GiftCardBalance:
	return gift_cards_sdk.check_balance(cstr(code).strip())


@frappe.whitelist(methods=["GET"])
@rate_limit(limit=300, seconds=60, user_based=True)
@frappe.read_only()
def list_my_gift_cards() -> list[ShopperGiftCard]:
	return gift_cards_sdk.list_my_gift_cards()


@rate_limited_guest_api("GET", limit=30, seconds=600)
@frappe.read_only()
def get_card_view(token: str) -> GiftCardView:
	set_private_card_headers()
	return gift_cards_sdk.get_card_view(cstr(token).strip())


def set_private_card_headers() -> None:
	headers = getattr(frappe.local, "response_headers", None)
	if headers is None:
		return
	headers["Cache-Control"] = "no-store"
	headers["X-Robots-Tag"] = "noindex, nofollow"
	headers["Referrer-Policy"] = "no-referrer"
