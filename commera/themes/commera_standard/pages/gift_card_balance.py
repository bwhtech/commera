from frappe import _

from commera.discovery import seo
from commera.gift_cards.settings import get_gift_card_context

no_cache = True


def get_context(context):
	context.no_cache = 1
	gift_cards_context = get_gift_card_context()
	context.balance_checker_enabled = gift_cards_context["balance_checker_enabled"]
	context.seo = seo.build_page_seo({"noindex": 1}, display_name=_("Check gift card balance"))
	return context
