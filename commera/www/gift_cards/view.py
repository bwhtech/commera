import frappe
from frappe import _
from frappe.utils.data import cstr

from commera.gift_cards.presentation import (
	PRIVATE_CARD_RESPONSE_HEADERS,
	get_gift_card_status_presentation,
)
from commera.sdk import gift_cards as gift_cards_sdk

no_cache = 1


def get_context(context):
	context.no_cache = 1
	headers = getattr(frappe.local, "response_headers", None)
	if headers is not None:
		headers.update(PRIVATE_CARD_RESPONSE_HEADERS)

	token = cstr(frappe.form_dict.get("token")).strip()
	gift_card = gift_cards_sdk.get_card_view(token)
	context.gift_card = gift_card
	context.status_view = get_gift_card_status_presentation(gift_card["status"])
	context.title = _("Gift card")
	context.show_breadcrumb = False
