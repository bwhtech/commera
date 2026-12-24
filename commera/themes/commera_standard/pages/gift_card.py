from commera.gift_cards.presentation import build_gift_card_page_context

no_cache = True


def get_context(context):
	return build_gift_card_page_context(context)
