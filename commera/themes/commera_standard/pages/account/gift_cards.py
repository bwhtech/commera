import frappe
from frappe import _
from frappe.utils.data import cstr

from commera.discovery import seo
from commera.gift_cards.presentation import (
	get_gift_card_status_presentation,
	get_transaction_type_label,
)
from commera.gift_cards.settings import get_gift_card_context
from commera.sdk import format as format_sdk
from commera.sdk import gift_cards as gift_cards_sdk

no_cache = True


def get_context(context):
	context.no_cache = 1
	gift_cards_context = get_gift_card_context()
	context.gift_cards_enabled = gift_cards_context["enabled"]
	context.balance_checker_enabled = gift_cards_context["balance_checker_enabled"]

	shopper_email = (
		cstr(frappe.db.get_value("User", frappe.session.user, "email") or frappe.session.user).strip().lower()
	)

	cards = []
	if context.gift_cards_enabled:
		for card in gift_cards_sdk.list_my_gift_cards():
			transactions = [
				{
					**transaction,
					"type_label": get_transaction_type_label(transaction["transaction_type"]),
					"formatted_date": format_sdk.date(transaction["processed_at"], "medium")
					if transaction.get("processed_at")
					else "",
					"signed_amount_html": format_sdk.signed_money_html(
						transaction["amount"], transaction["currency"]
					),
				}
				for transaction in card.get("transactions") or []
			]
			recipient_email = cstr(card.get("recipient_email")).strip().lower()
			cards.append(
				{
					**card,
					"recipient_is_self": bool(recipient_email and recipient_email == shopper_email),
					"status_view": get_gift_card_status_presentation(card["status"]),
					"transactions": transactions,
				}
			)

	context.gift_cards = cards
	context.seo = seo.build_page_seo({"noindex": 1}, display_name=_("Gift cards"))
	return context
