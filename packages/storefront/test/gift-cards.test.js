import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { beforeEach, test } from 'node:test';
import * as commera from '../index.js';
import { add_fake_fetch, add_fake_window } from './fake-fetch.js';

const RECIPIENT_CASES = JSON.parse(
	readFileSync(
		new URL('./gift-card-recipient-cases.json', import.meta.url),
		'utf8',
	),
);

function local_date_from_iso(iso) {
	const [year, month, day] = iso.split('-').map(Number);
	return new Date(year, month - 1, day);
}

beforeEach(() => {
	add_fake_window();
});

test('index exports canonical snake_case gift_cards and cart interfaces', () => {
	assert.equal(typeof commera.gift_cards.check_balance, 'function');
	assert.equal(typeof commera.gift_cards.list_my_gift_cards, 'function');
	assert.equal(typeof commera.gift_cards.get_card_view, 'function');
	assert.equal(typeof commera.gift_cards.validate_recipient_draft, 'function');
	assert.equal(
		typeof commera.gift_cards.build_recipient_attributes,
		'function',
	);
	assert.equal(typeof commera.gift_cards.format_recipient_summary, 'function');
	assert.equal(typeof commera.gift_cards.local_iso_date, 'function');
	assert.equal(commera.gift_cards.MAX_RECIPIENT_NAME_LENGTH, 140);
	assert.equal(commera.gift_cards.MAX_RECIPIENT_MESSAGE_LENGTH, 250);
	assert.equal(commera.gift_cards.MAX_SCHEDULE_DAYS, 365);

	assert.equal(typeof commera.cart.apply_code, 'function');
	assert.equal(typeof commera.cart.remove_gift_card, 'function');
	assert.equal(commera.cart.add_gift_card, undefined);
	assert.equal(commera.cart.applyCode, undefined);
	assert.equal(commera.gift_cards.checkBalance, undefined);
});

test('check_balance posts the secret code in the request body, never in the query string', async () => {
	const balance = {
		masked_code: '•••• •••• •••• 3V2N',
		last_characters: '3V2N',
		balance: 75,
		initial_value: 100,
		currency: 'USD',
		status: 'Active',
		status_label: 'Active',
		status_tone: 'success',
		redeemable: true,
		expires_on: null,
		formatted_balance: '$75.00',
		formatted_initial_value: '$100.00',
	};
	const calls = add_fake_fetch({
		check_balance: { body: { data: balance } },
	});
	const result = await commera.gift_cards.check_balance('7K9P-M4XQ-R8WT-3V2N');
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
	assert.deepEqual(await commera.gift_cards.list_my_gift_cards(), cards);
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
	assert.deepEqual(await commera.gift_cards.get_card_view('secret-tok'), view);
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

for (const item of RECIPIENT_CASES.validation_cases) {
	test(`shared recipient validation fixture: ${item.name}`, () => {
		const now = local_date_from_iso(RECIPIENT_CASES.reference_today);
		const result = commera.gift_cards.validate_recipient_draft(item.draft, {
			now,
		});
		assert.equal(result.ok, item.ok);
		if (!item.ok) {
			assert.equal(result.field, item.field);
			assert.equal(result.message, item.message);
		}
	});
}

test('validate_recipient_draft enforces name and message length bounds and uses custom translator', () => {
	const name_check = commera.gift_cards.validate_recipient_draft({
		send_to_recipient: true,
		recipient_email: 'aanya@example.com',
		recipient_name: 'a'.repeat(141),
	});
	assert.equal(name_check.ok, false);
	assert.equal(name_check.field, 'recipient_name');
	assert.match(name_check.message, /140/);

	const msg_check = commera.gift_cards.validate_recipient_draft(
		{
			send_to_recipient: true,
			recipient_email: 'aanya@example.com',
			recipient_message: 'm'.repeat(251),
		},
		{ translate: (text, n) => `AR:${text.replace('{0}', String(n))}` },
	);
	assert.equal(msg_check.ok, false);
	assert.equal(msg_check.field, 'recipient_message');
	assert.match(msg_check.message, /^AR:.*250/);
});

test('build_recipient_attributes emits canonical string schema and trims values', () => {
	assert.equal(
		commera.gift_cards.build_recipient_attributes({ send_to_recipient: false }),
		null,
	);
	assert.deepEqual(
		commera.gift_cards.build_recipient_attributes(
			{
				send_to_recipient: true,
				recipient_email: '  aanya@example.com ',
				recipient_name: '  Aanya Patel ',
				recipient_message: '  Enjoy!  ',
				send_on: '2026-12-30',
			},
			{ timezone_offset: -330 },
		),
		{
			send_to_recipient: '1',
			recipient_email: 'aanya@example.com',
			recipient_name: 'Aanya Patel',
			recipient_message: 'Enjoy!',
			send_on: '2026-12-30',
			timezone_offset: '-330',
		},
	);
});

for (const item of RECIPIENT_CASES.summary_cases) {
	test(`shared recipient summary fixture: ${item.name}`, () => {
		globalThis.commera_storefront_config = {
			localization: { language: { code: 'en', direction: 'ltr' } },
		};
		const summary = commera.gift_cards.format_recipient_summary(
			item.attributes,
		);
		assert.equal(summary, item.expected);
	});
}

test('local_iso_date formats local calendar dates without UTC drift', () => {
	const base = new Date(2026, 5, 15, 23, 30);
	assert.equal(commera.gift_cards.local_iso_date(0, base), '2026-06-15');
	assert.equal(commera.gift_cards.local_iso_date(365, base), '2027-06-15');
});
