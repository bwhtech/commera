import { get as get_request, post } from './request.js';

export async function check_balance(code) {
	return post('gift_cards.check_balance', { code });
}

export async function list_my_gift_cards() {
	return get_request('gift_cards.list_my_gift_cards');
}

export async function get_card_view(token) {
	return get_request('gift_cards.get_card_view', { token });
}

export const checkBalance = check_balance;
export const listMyGiftCards = list_my_gift_cards;
export const getCardView = get_card_view;
