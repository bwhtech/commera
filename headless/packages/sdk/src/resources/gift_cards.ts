import type { CommeraTransport, RequestContext } from "../transport.js";
import type { GiftCardBalance, GiftCardView, ShopperGiftCard } from "../types/account.js";

export interface GiftCardsResource {
	check_balance(code: string, context?: RequestContext): Promise<GiftCardBalance>;
	list_mine(context?: RequestContext): Promise<ShopperGiftCard[]>;
	get_card_view(token: string, context?: RequestContext): Promise<GiftCardView>;
}

export function create_gift_cards_resource(transport: CommeraTransport): GiftCardsResource {
	return {
		check_balance(code, context) {
			return transport.post<GiftCardBalance>("gift_cards.check_balance", { code }, context);
		},
		list_mine(context) {
			return transport.get<ShopperGiftCard[]>("gift_cards.list_my_gift_cards", undefined, context);
		},
		get_card_view(token, context) {
			return transport.get<GiftCardView>("gift_cards.get_card_view", { token }, context);
		},
	};
}
