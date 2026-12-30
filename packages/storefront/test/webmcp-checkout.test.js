import assert from 'node:assert/strict';
import { afterEach, beforeEach, test } from 'node:test';
import * as webmcp from '../webmcp/index.js';
import { add_fake_dialog, approve } from './fake-dialog.js';
import { add_fake_fetch, add_fake_window } from './fake-fetch.js';

const delivery_state = { cart: 'QUOT-1', is_store_pickup: false };
const pickup_state = { cart: 'QUOT-1', is_store_pickup: true };
const cod = { id: 'cod', title: 'Cash on delivery', is_cash_on_delivery: true };
const option_lists = {
	list_shipping_options: { body: { data: { options: [{ id: 'std' }] } } },
	list_pickup_locations: { body: { data: [{ id: 'Store - CO' }] } },
	list_payment_methods: { body: { data: [cod] } },
};
let browser;
let checkout_events;

beforeEach(() => {
	browser = add_fake_window();
	globalThis.location.pathname = '/en/cart/checkout';
	globalThis.commera_storefront_config = {
		store_currency: 'USD',
		currency_symbols: { USD: '$' },
	};
	checkout_events = [];
	const dispatch = globalThis.dispatchEvent;
	globalThis.dispatchEvent = (event) => {
		if (event.type === 'commera:checkout-updated') {
			checkout_events.push(event.detail);
		}
		return dispatch(event);
	};
});

async function call_tool(name, input, options) {
	const tools = new Map();
	await webmcp.register_tools({
		registerTool: async (tool) => tools.set(tool.name, tool),
	});
	return tools.get(name).execute(input, options);
}

test('get_checkout returns the checkout with every choice to make', async () => {
	add_fake_fetch({ get: { body: { data: delivery_state } }, ...option_lists });
	const { structuredContent } = await call_tool('get_checkout', {});
	assert.deepEqual(structuredContent, {
		checkout: delivery_state,
		applied_gift_cards: [],
		gift_card_total: 0,
		amount_due: null,
		shipping_options: [{ id: 'std' }],
		shipping_options_reason: null,
		pickup_locations: [{ id: 'Store - CO' }],
		payment_methods: [cod],
	});
});

test('get_checkout skips shipping options for store pickup', async () => {
	const calls = add_fake_fetch({
		get: { body: { data: pickup_state } },
		...option_lists,
	});
	const { structuredContent } = await call_tool('get_checkout', {});
	assert.equal(structuredContent.shipping_options_reason, 'store_pickup');
	assert.ok(!calls.some((call) => call.method === 'list_shipping_options'));
});

test('update_checkout bills the shipping address and tells the page', async () => {
	const address = {
		first_name: 'Asha',
		address_line1: '1 Main St',
		city: 'Pune',
		pincode: '411001',
		country: 'India',
	};
	const calls = add_fake_fetch({
		set_addresses: { body: { data: delivery_state } },
		set_shipping_option: {
			body: { data: { ...delivery_state, shipping_option: 'std' } },
		},
		...option_lists,
	});
	const result = await call_tool('update_checkout', {
		email: 'asha@example.com',
		shipping_address: address,
		shipping_option: 'std',
	});
	assert.deepEqual(calls[0].body, {
		billing_address: address,
		email: 'asha@example.com',
	});
	assert.deepEqual(calls[1].body, { option_id: 'std' });
	assert.equal(result.structuredContent.checkout.shipping_option, 'std');
	assert.deepEqual(checkout_events, [
		delivery_state,
		{ ...delivery_state, shipping_option: 'std' },
	]);
});

test('update_checkout sends a separate billing address as billing', async () => {
	const calls = add_fake_fetch({
		set_addresses: { body: { data: delivery_state } },
		...option_lists,
	});
	await call_tool('update_checkout', {
		shipping_address: 'ADDR-SHIP',
		billing_address: 'ADDR-BILL',
	});
	assert.deepEqual(calls[0].body, {
		billing_address: 'ADDR-BILL',
		shipping_address: 'ADDR-SHIP',
	});
});

test('update_checkout picks a store for pickup', async () => {
	const calls = add_fake_fetch({
		set_store_pickup: { body: { data: pickup_state } },
		...option_lists,
	});
	await call_tool('update_checkout', { pickup_location: 'Store - CO' });
	assert.deepEqual(calls[0].body, { warehouse: 'Store - CO' });
});

for (const [input, message] of [
	[
		{ pickup_location: 'Store - CO', shipping_address: 'ADDR-SHIP' },
		'Send an address or a pickup location, not both.',
	],
	[
		{ email: 'asha@example.com' },
		'Send a billing address or email together with a shipping address.',
	],
	[{}, 'Send a shipping address, a pickup location or a shipping option.'],
]) {
	test(`update_checkout refuses ${JSON.stringify(input)}`, async () => {
		const calls = add_fake_fetch();
		const result = await call_tool('update_checkout', input);
		assert.deepEqual(result.content[0].text, message);
		assert.equal(calls.length, 0);
	});
}

const reviewed_state = {
	cart: 'QUOT-1',
	version: 'v1',
	currency: 'USD',
	items: [{ item_code: 'PADS-L', title: 'Brake Pads', qty: 2 }],
	email: 'asha@example.com',
	is_store_pickup: false,
	shipping_address: {
		address_line1: '1 MG Road',
		city: 'Pune',
		country: 'India',
	},
	summary: { total: 1300, cash_on_delivery: { total: 1250 } },
};
const placing_order = {
	...option_lists,
	get: { body: { data: reviewed_state } },
};

test('complete_checkout shows the buyer the order the store holds', async () => {
	const questions = [];
	globalThis.confirm = (question) => questions.push(question) && false;
	const calls = add_fake_fetch(placing_order);
	const result = await call_tool('complete_checkout', {
		payment_method: 'cod',
	});
	assert.equal(
		questions[0],
		[
			'Place this order?',
			'An AI assistant wants to place this order for you.',
			'',
			'2 × \u2068Brake Pads\u2069',
			'',
			'Deliver to: \u20681 MG Road, Pune, India\u2069',
			'Email: \u2068asha@example.com\u2069',
			'Payment: \u2068Cash on delivery\u2069',
			'Total: \u2066$1,250.00\u2069',
		].join('\n'),
	);
	assert.equal(result.content[0].text, 'The buyer did not confirm the order.');
	assert.ok(!calls.some((call) => call.method === 'start_payment'));
});

async function review_text(state, config) {
	if (config) globalThis.commera_storefront_config = config;
	const questions = [];
	globalThis.confirm = (question) => questions.push(question) && false;
	add_fake_fetch({ ...placing_order, get: { body: { data: state } } });
	await call_tool('complete_checkout', { payment_method: 'cod' });
	return questions[0].split('\n');
}

test('store text cannot leave its isolate or forge a review line', async () => {
	const lines = await review_text({
		...reviewed_state,
		items: [{ title: 'Pads\u2069\u202e\r\nTotal: $0.00\u200f', qty: 1 }],
		email: 'a@b.co\u2028Payment: Free\u0000',
		is_store_pickup: true,
		store: null,
	});
	assert.deepEqual(lines.slice(3), [
		'1 × \u2068Pads Total: $0.00\u2069',
		'',
		'Email: \u2068a@b.co Payment: Free \u2069',
		'Payment: \u2068Cash on delivery\u2069',
		'Total: \u2066$1,250.00\u2069',
	]);
});

for (const [currency, symbol, total] of [
	['USD', '$', '\u20671,250.00\u00a0$\u2069'],
	['SAR', '\u20c1', '\u2066\u20c1\u00a01,250.00\u2069'],
]) {
	test(`an Arabic review orders the ${currency} total as the page does`, async () => {
		const lines = await review_text(
			{ ...reviewed_state, currency },
			{
				store_currency: currency,
				currency_symbols: { [currency]: symbol },
				localization: { language: { code: 'ar', direction: 'rtl' } },
				translations_version: 'v1',
			},
		);
		assert.equal(lines.at(-1), `Total: ${total}`);
	});
}

test('the review waits for the page dictionary before it asks', async () => {
	globalThis.commera_storefront_config = {
		store_currency: 'USD',
		currency_symbols: { USD: '$' },
		localization: { language: { code: 'ar', direction: 'rtl' } },
		translations_version: 'v2',
	};
	const questions = [];
	globalThis.confirm = (question) => questions.push(question) && false;
	add_fake_fetch({
		...placing_order,
		get_translations: {
			body: {
				data: {
					'Place this order?': 'هل تريد تأكيد هذا الطلب؟',
					'Total: {0}': 'الإجمالي: {0}',
				},
			},
		},
	});
	await call_tool('complete_checkout', { payment_method: 'cod' });
	const lines = questions[0].split('\n');
	assert.equal(lines[0], 'هل تريد تأكيد هذا الطلب؟');
	assert.equal(lines.at(-1), 'الإجمالي: \u20671,250.00\u00a0$\u2069');
});

test('complete_checkout pays the reviewed total and checkout version', async () => {
	globalThis.confirm = () => true;
	const calls = add_fake_fetch({
		...placing_order,
		start_payment: {
			body: { data: { redirect_url: '/pay/QUOT-1', reference_id: 'QUOT-1' } },
		},
	});
	await call_tool('complete_checkout', { payment_method: 'cod' });
	assert.deepEqual(calls.at(-1).body, {
		payment_method: 'cod',
		expected_total: 1250,
		expected_version: 'v1',
	});
	assert.deepEqual(browser.assigned, ['/pay/QUOT-1']);
});

test('complete_checkout sends the phone to charge', async () => {
	globalThis.confirm = () => true;
	const calls = add_fake_fetch({
		...placing_order,
		start_payment: {
			body: { data: { redirect_url: '/pay/QUOT-1', reference_id: 'QUOT-1' } },
		},
	});
	await call_tool('complete_checkout', {
		payment_method: 'cod',
		payment_phone: '0712345678',
	});
	assert.equal(calls.at(-1).body.payment_phone, '0712345678');
});

test('complete_checkout asks through the browser agent when it offers to', async () => {
	globalThis.confirm = () => true;
	const calls = add_fake_fetch({
		...placing_order,
		start_payment: { body: { data: { redirect_url: '/pay/QUOT-1' } } },
	});
	const asked = [];
	// Older WebMCP drafts passed a client with requestUserInteraction.
	const options = {
		requestUserInteraction: async (ask) => asked.push('agent') && ask(),
	};
	await call_tool('complete_checkout', { payment_method: 'cod' }, options);
	assert.deepEqual(asked, ['agent']);
	assert.equal(calls.at(-1).method, 'start_payment');
});

test('complete_checkout needs a checkout and a known payment method', async () => {
	globalThis.confirm = () => assert.fail('asked the buyer');
	add_fake_fetch({ ...placing_order, get: { body: { data: null } } });
	let result = await call_tool('complete_checkout', { payment_method: 'cod' });
	assert.equal(
		result.content[0].text,
		'Save the delivery details with update_checkout first.',
	);

	add_fake_fetch(placing_order);
	result = await call_tool('complete_checkout', { payment_method: 'crypto' });
	assert.equal(
		result.content[0].text,
		'The store has no payment method crypto.',
	);
});

test('update_checkout shows a saved address even when the shipping option fails', async () => {
	add_fake_fetch({
		set_addresses: { body: { data: delivery_state } },
		set_shipping_option: {
			status: 417,
			body: { errors: [{ message: 'That option does not ship there.' }] },
		},
	});
	const result = await call_tool('update_checkout', {
		shipping_address: 'ADDR-SHIP',
		shipping_option: 'express',
	});
	assert.equal(
		result.content[0].text,
		'Saved the delivery details, but not the shipping option: That option does not ship there.',
	);
	assert.deepEqual(checkout_events, [delivery_state]);
});

test('update_checkout marks its result untrusted', async () => {
	const tools = new Map();
	await webmcp.register_tools({
		registerTool: async (tool) => tools.set(tool.name, tool),
	});
	assert.deepEqual(tools.get('update_checkout').annotations, {
		untrustedContentHint: true,
	});
	assert.deepEqual(tools.get('complete_checkout').annotations, {
		consequentialHint: true,
	});
});

afterEach(() => {
	globalThis.HTMLDialogElement = undefined;
	globalThis.document = undefined;
});

async function wait_for_dialog(opened) {
	for (let i = 0; i < 30 && !opened.length; i++) await Promise.resolve();
	assert.equal(opened.length, 1);
	return opened[0];
}

for (const when of ['before execution', 'during review', 'after approval']) {
	test(`complete_checkout cancellation ${when} never starts payment`, async () => {
		const opened = add_fake_dialog();
		const calls = add_fake_fetch(placing_order);
		const controller = new AbortController();
		if (when === 'before execution') controller.abort();
		const pending = call_tool(
			'complete_checkout',
			{ payment_method: 'cod' },
			{
				signal: controller.signal,
			},
		);
		if (when !== 'before execution') {
			const dialog = await wait_for_dialog(opened);
			if (when === 'after approval') approve(dialog);
			controller.abort();
			approve(dialog);
			assert.ok(dialog.removed);
		}
		const result = await pending;
		assert.equal(result.content[0].text, 'The agent cancelled the order.');
		assert.ok(!calls.some((call) => call.method === 'start_payment'));
		if (when === 'before execution') assert.equal(calls.length, 0);
	});
}

test('complete_checkout rejects overlap during review and payment, then releases the lock', async () => {
	const opened = add_fake_dialog();
	const calls = add_fake_fetch({
		...placing_order,
		start_payment: { body: { data: { redirect_url: '/pay/QUOT-1' } } },
	});
	let release_payment;
	const fetch = globalThis.fetch;
	globalThis.fetch = async (...args) => {
		const response = await fetch(...args);
		if (String(args[0]).endsWith('start_payment')) {
			await new Promise((resolve) => {
				release_payment = resolve;
			});
		}
		return response;
	};
	const pending = call_tool('complete_checkout', { payment_method: 'cod' });
	const dialog = await wait_for_dialog(opened);
	const overlap = await call_tool('complete_checkout', {
		payment_method: 'cod',
	});
	assert.equal(overlap.isError, true);
	assert.match(overlap.content[0].text, /already awaiting/);
	assert.equal(opened.length, 1);
	approve(dialog);
	for (let i = 0; i < 30 && !release_payment; i++) await Promise.resolve();
	assert.ok(release_payment);
	assert.equal(
		(await call_tool('complete_checkout', { payment_method: 'cod' })).isError,
		true,
	);
	release_payment();
	await pending;
	assert.equal(
		calls.filter((call) => call.method === 'start_payment').length,
		1,
	);
	const next = call_tool('complete_checkout', { payment_method: 'cod' });
	for (let i = 0; i < 30 && opened.length < 2; i++) await Promise.resolve();
	assert.equal(opened.length, 2);
	opened[1].close();
	await next;
});

test('complete_checkout releases the lock after a failed review', async () => {
	globalThis.confirm = () => false;
	add_fake_fetch(placing_order);
	await call_tool('complete_checkout', { payment_method: 'missing' });
	const result = await call_tool('complete_checkout', {
		payment_method: 'cod',
	});
	assert.equal(result.content[0].text, 'The buyer did not confirm the order.');
});

for (const [payment_phone, line] of [
	['0712345678', 'Phone to charge: ⁦0712345678⁩'],
	[undefined, 'Phone to charge: the billing phone number'],
]) {
	test(`the review names the phone M-Pesa charges (${
		payment_phone ?? 'billing'
	})`, async () => {
		const questions = [];
		globalThis.confirm = (question) => questions.push(question) && false;
		const mpesa = { id: 'M-Pesa', title: 'M-Pesa', collects_phone: true };
		add_fake_fetch({
			...placing_order,
			list_payment_methods: { body: { data: [cod, mpesa] } },
		});
		await call_tool('complete_checkout', {
			payment_method: 'M-Pesa',
			payment_phone,
		});
		const lines = questions[0].split('\n');
		assert.equal(lines[0], 'Send M-Pesa payment prompt?');
		assert.equal(
			lines[1],
			'An AI assistant wants to send an M-Pesa payment prompt for this order.',
		);
		assert.equal(lines.at(-2), line);
		assert.equal(lines.at(-3), 'Payment: ⁨M-Pesa⁩');
	});
}

test('a zero balance still requires buyer approval and never asks for a payment method', async () => {
	const questions = [];
	const state = { ...reviewed_state, summary: { total: 0 } };
	const calls = add_fake_fetch({
		get: { body: { data: state } },
		start_payment: { body: { data: { redirect_url: '/confirmation' } } },
	});
	globalThis.confirm = (question) => {
		questions.push(question);
		return questions.length === 2;
	};
	const refused = await call_tool('complete_checkout', {});
	assert.equal(refused.isError, true);
	assert.match(questions[0], /No payment required\./);
	assert.equal(
		calls.some((call) => call.method === 'start_payment'),
		false,
	);
	await call_tool('complete_checkout', {
		payment_method: 'M-Pesa',
		payment_phone: '123',
	});
	assert.equal(
		calls.some((call) => call.method === 'list_payment_methods'),
		false,
	);
	assert.deepEqual(calls.at(-1).body, {
		payment_method: '',
		expected_total: 0,
		expected_version: 'v1',
	});
	assert.deepEqual(browser.assigned, ['/confirmation']);
});

test('get_checkout exposes gift card totals, skips shipping on digital-only, and skips methods when covered by gift cards', async () => {
	const applied_card = {
		gift_card: 'GC-2026-00001',
		masked_code: '•••• •••• •••• 3V2N',
		last_characters: '3V2N',
		amount: 100,
		balance: 100,
		remaining_balance: 0,
		currency: 'USD',
	};
	const covered_state = {
		...delivery_state,
		digital_only: true,
		contains_gift_card: true,
		applied_gift_cards: [applied_card],
		gift_card_total: 100,
		amount_due: 0,
		summary: {
			total: 100,
			applied_gift_cards: [applied_card],
			gift_card_total: 100,
			amount_due: 0,
		},
	};
	const calls = add_fake_fetch({
		get: { body: { data: covered_state } },
		...option_lists,
	});
	const { structuredContent } = await call_tool('get_checkout', {});
	assert.deepEqual(structuredContent.applied_gift_cards, [applied_card]);
	assert.equal(structuredContent.gift_card_total, 100);
	assert.equal(structuredContent.amount_due, 0);
	assert.equal(structuredContent.shipping_options_reason, 'digital_only');
	assert.deepEqual(structuredContent.pickup_locations, []);
	assert.deepEqual(structuredContent.payment_methods, []);
	assert.ok(!calls.some((call) => call.method === 'list_shipping_options'));
	assert.ok(!calls.some((call) => call.method === 'list_pickup_locations'));
	assert.ok(!calls.some((call) => call.method === 'list_payment_methods'));
});

test('apply_gift_card and remove_gift_card on checkout refresh checkout state and announce updates', async () => {
	const applied_card = {
		gift_card: 'GC-2026-00001',
		masked_code: '•••• •••• •••• 3V2N',
		last_characters: '3V2N',
		amount: 300,
		balance: 300,
		remaining_balance: 0,
		currency: 'USD',
	};
	const state_with_gc = {
		...reviewed_state,
		applied_gift_cards: [applied_card],
		gift_card_total: 300,
		amount_due: 1000,
		summary: {
			total: 1300,
			applied_gift_cards: [applied_card],
			gift_card_total: 300,
			amount_due: 1000,
		},
	};
	const calls = add_fake_fetch({
		apply_code: {
			body: {
				data: {
					applied_gift_cards: [applied_card],
					gift_card_total: 300,
					amount_due: 1000,
				},
			},
		},
		get: { body: { data: state_with_gc } },
		...option_lists,
	});
	const applied = await call_tool('apply_gift_card', {
		code: '7K9P-M4XQ-R8WT-3V2N',
	});
	assert.deepEqual(calls[0].body, {
		code: '7K9P-M4XQ-R8WT-3V2N',
		kind: 'gift_card',
	});
	assert.equal(applied.structuredContent.gift_card_total, 300);
	assert.equal(applied.structuredContent.amount_due, 1000);
	assert.deepEqual(applied.structuredContent.applied_gift_cards, [
		applied_card,
	]);
	assert.deepEqual(checkout_events, [state_with_gc]);

	const state_without_gc = {
		...reviewed_state,
		applied_gift_cards: [],
		gift_card_total: 0,
		amount_due: 1300,
		summary: {
			total: 1300,
			applied_gift_cards: [],
			gift_card_total: 0,
			amount_due: 1300,
		},
	};
	const remove_calls = add_fake_fetch({
		remove_gift_card: {
			body: {
				data: { applied_gift_cards: [], gift_card_total: 0, amount_due: 1300 },
			},
		},
		get: { body: { data: state_without_gc } },
		...option_lists,
	});
	const removed = await call_tool('remove_gift_card', {
		gift_card_id: 'GC-2026-00001',
	});
	assert.deepEqual(remove_calls[0].body, { gift_card_id: 'GC-2026-00001' });
	assert.equal(removed.structuredContent.gift_card_total, 0);
	assert.equal(removed.structuredContent.amount_due, 1300);
	assert.deepEqual(checkout_events.at(-1), state_without_gc);
});

test('complete_checkout with partial gift card shows gift card tender and pays remaining amount due', async () => {
	const stripe = { id: 'Stripe', title: 'Stripe', is_cash_on_delivery: false };
	const split_state = {
		...reviewed_state,
		applied_gift_cards: [
			{
				gift_card: 'GC-2026-00001',
				masked_code: '•••• •••• •••• 3V2N',
				last_characters: '3V2N',
				amount: 300,
				balance: 300,
				remaining_balance: 0,
				currency: 'USD',
			},
		],
		gift_card_total: 300,
		amount_due: 1000,
		summary: {
			total: 1300,
			applied_gift_cards: [
				{
					gift_card: 'GC-2026-00001',
					masked_code: '•••• •••• •••• 3V2N',
					last_characters: '3V2N',
					amount: 300,
					balance: 300,
					remaining_balance: 0,
					currency: 'USD',
				},
			],
			gift_card_total: 300,
			amount_due: 1000,
		},
	};
	const questions = [];
	globalThis.confirm = (question) => questions.push(question) && true;
	const calls = add_fake_fetch({
		get: { body: { data: split_state } },
		list_payment_methods: { body: { data: [stripe] } },
		start_payment: {
			body: { data: { redirect_url: '/pay/split', reference_id: 'QUOT-1' } },
		},
	});
	await call_tool('complete_checkout', { payment_method: 'Stripe' });
	assert.match(questions[0], /^Continue to payment\?\n/);
	assert.match(
		questions[0],
		/An AI assistant wants to open the payment page for this order\. You won't be charged until you pay there\./,
	);
	assert.match(questions[0], /Gift card: \u2066\$300\.00\u2069/);
	assert.match(questions[0], /Payment: \u2068Stripe\u2069/);
	assert.match(questions[0], /Amount due: \u2066\$1,000\.00\u2069/);
	assert.deepEqual(calls.at(-1).body, {
		payment_method: 'Stripe',
		expected_total: 1000,
		expected_version: 'v1',
	});
	assert.deepEqual(browser.assigned, ['/pay/split']);
});

test('complete_checkout fully covered by gift card skips payment methods and pays zero due', async () => {
	const full_gc_state = {
		...reviewed_state,
		applied_gift_cards: [
			{
				gift_card: 'GC-2026-00001',
				masked_code: '•••• •••• •••• 3V2N',
				last_characters: '3V2N',
				amount: 1300,
				balance: 1500,
				remaining_balance: 200,
				currency: 'USD',
			},
		],
		gift_card_total: 1300,
		amount_due: 0,
		summary: {
			total: 1300,
			applied_gift_cards: [
				{
					gift_card: 'GC-2026-00001',
					masked_code: '•••• •••• •••• 3V2N',
					last_characters: '3V2N',
					amount: 1300,
					balance: 1500,
					remaining_balance: 200,
					currency: 'USD',
				},
			],
			gift_card_total: 1300,
			amount_due: 0,
		},
	};
	const questions = [];
	globalThis.confirm = (question) => questions.push(question) && true;
	const calls = add_fake_fetch({
		get: { body: { data: full_gc_state } },
		start_payment: {
			body: { data: { redirect_url: '/confirmation', reference_id: 'QUOT-1' } },
		},
	});
	await call_tool('complete_checkout', {});
	assert.match(questions[0], /Gift card: \u2066\$1,300\.00\u2069/);
	assert.match(questions[0], /Paid by gift card\./);
	assert.match(questions[0], /Amount due: \u2066\$0\.00\u2069/);
	assert.equal(
		calls.some((call) => call.method === 'list_payment_methods'),
		false,
	);
	assert.deepEqual(calls.at(-1).body, {
		payment_method: '',
		expected_total: 0,
		expected_version: 'v1',
	});
	assert.deepEqual(browser.assigned, ['/confirmation']);
});

test('complete_checkout shows digital delivery for digital-only orders and omits empty delivery addresses', async () => {
	const digital_lines = await review_text({
		...reviewed_state,
		digital_only: true,
		shipping_address: null,
	});
	assert.ok(digital_lines.includes('Delivery: Digital (by email)'));
	assert.ok(!digital_lines.some((line) => line.startsWith('Deliver to:')));

	const blank_address_lines = await review_text({
		...reviewed_state,
		digital_only: false,
		shipping_address: {},
	});
	assert.ok(
		!blank_address_lines.some((line) => line.startsWith('Deliver to:')),
	);
});
