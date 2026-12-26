from frappe import _

from commera.gift_cards.settings import get_gift_card_context

no_cache = 1


def get_context(context):
	context.no_cache = 1
	context.balance_checker_enabled = get_gift_card_context()["balance_checker_enabled"]
	context.title = _("Check gift card balance")
	context.show_breadcrumb = False
