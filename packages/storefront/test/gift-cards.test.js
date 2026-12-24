import assert from 'node:assert/strict';
import { beforeEach, test } from 'node:test';
import * as commera from '../index.js';
import { add_fake_fetch, add_fake_window } from './fake-fetch.js';

beforeEach(() => {
	add_fake_window();
});

test('index exports gift_cards namespace and camelCase cart helpers', () => {
	assert.equal(typeof commera.gift_cards.check_balance, 'function');
	assert.equal(typeof commera.gift_cards.checkBalance, 'function');
	assert.equal(typeof commera.gift_cards.list_my_gift_cards, 'function');
	assert.equal(typeof commera.gift_cards.listMyGiftCards, 'function');
	assert.equal(typeof commera.gift_cards.get_card_view, 'function');
	assert.equal(typeof commera.gift_cards.getCardView, 'function');
	assert.equal(commera.cart.applyCode, commera.cart.apply_code);
	assert.equal(commera.cart.addGiftCard, commera.cart.add_gift_card);
	assert.equal(commera.cart.removeGiftCard, commera.cart.remove_gift_card);
});

test('check_balance posts the secret code in the request body, never in the query string', async () => {
	const balance = {
		masked_code: '•••• •••• •••• 3V2N',
		last_characters: '3V2N',
		balance: 75,
		initial_value: 100,
		currency: 'USD',
		status: 'Active',
		expires_on: null,
		formatted_balance: '$75.00',
		formatted_initial_value: '$100.00',
	};
	const calls = add_fake_fetch({
		check_balance: { body: { data: balance } },
	});
	const result = await commera.gift_cards.checkBalance('7K9P-M4XQ-R8WT-3V2N');
	assert.deepEqual(result, balance);
	assert.equal(
		calls[0].url,
		'/api/v2/method/commera.api.storefront.gift_cards.check_balance',
	);
	assert.equal(calls[0].options.method, 'POST');
	assert.deepEqual(calls[0].body, { code: '7K9P-M4XQ-R8WT-3V2N' });
});

test('list_my_gift_cards reads the signed-in shopper cards over GET', async () => {
	const cards = [
		{ name: 'GC-2026-00001', balance: 50, url: '/gift-cards/tok' },
	];
	const calls = add_fake_fetch({
		list_my_gift_cards: { body: { data: cards } },
	});
	assert.deepEqual(await commera.gift_cards.listMyGiftCards(), cards);
	assert.equal(
		calls[0].url,
		'/api/v2/method/commera.api.storefront.gift_cards.list_my_gift_cards',
	);
	assert.equal(calls[0].options.method, 'GET');
});

test('get_card_view fetches tokenized gift card details over GET', async () => {
	const view = {
		code: '7K9P-M4XQ-R8WT-3V2N',
		masked_code: '•••• •••• •••• 3V2N',
		qr_svg: '<svg></svg>',
	};
	const calls = add_fake_fetch({
		get_card_view: { body: { data: view } },
	});
	assert.deepEqual(await commera.gift_cards.getCardView('secret-tok'), view);
	assert.equal(
		calls[0].url,
		'/api/v2/method/commera.api.storefront.gift_cards.get_card_view?token=secret-tok',
	);
	assert.equal(calls[0].options.method, 'GET');
});

test('check_balance surfaces anti-enumeration StorefrontError on invalid code', async () => {
	const refusal =
		"We couldn't find an active gift card with that code. Check the code and try again.";
	add_fake_fetch({
		check_balance: {
			status: 417,
			body: {
				errors: [
					{
						type: 'GiftCardRedemptionError',
						message: refusal,
					},
				],
			},
		},
	});
	await assert.rejects(commera.gift_cards.check_balance('BAD-CODE'), {
		name: 'StorefrontError',
		message: refusal,
		exc_type: 'GiftCardRedemptionError',
	});
});
