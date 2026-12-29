import frappe
from frappe import _

from commera.gift_cards.presentation import get_gift_card_status_presentation
from commera.gift_cards.settings import get_gift_card_context
from commera.localization import url
from commera.sdk import gift_cards as gift_cards_sdk

no_cache = 1


def get_context(context):
	context.no_cache = 1
	if frappe.session.user == "Guest":
		frappe.flags.redirect_location = f"{url('/account/login')}?redirect-to={url('/account/gift-cards')}"
		raise frappe.Redirect(302)

	gift_cards_context = get_gift_card_context()
	context.gift_cards_enabled = gift_cards_context["enabled"]
	context.gift_cards = (
		[
			{**card, "status_view": get_gift_card_status_presentation(card["status"])}
			for card in gift_cards_sdk.list_my_gift_cards()
		]
		if context.gift_cards_enabled
		else []
	)
	context.title = _("Gift cards")
	context.show_breadcrumb = False
