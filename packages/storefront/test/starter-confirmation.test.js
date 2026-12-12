import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import vm from 'node:vm';

const STARTER_SCRIPT = new URL(
	'../../../commera/public/themes/commera_standard/scripts/storefront.js',
	import.meta.url,
);

function make_confirmation(search, complete, timers = []) {
	const context = {
		commera: { checkout: { complete }, cart: { get: async () => null } },
		setTimeout: (callback) => timers.push(callback),
		addEventListener() {},
		document: { addEventListener() {} },
		location: { search, origin: 'http://shop.test' },
		URL,
		URLSearchParams,
	};
	vm.createContext(context);
	vm.runInContext(readFileSync(STARTER_SCRIPT, 'utf8'), context);
	return context.order_confirmation();
}

test('a refused cash order shows the reason the server gave', async () => {
	const confirmation = make_confirmation(
		'?reference_id=SAL-QTN-1&payment_mode=COD',
		async () => {
			throw new Error('TEN-OFF has been used up by other orders.');
		},
	);

	await confirmation.init();

	assert.equal(confirmation.status, 'failed');
	assert.equal(confirmation.error, 'TEN-OFF has been used up by other orders.');
	assert.equal(confirmation.is_cash_on_delivery, true);
});

test('an online payment is not called a cash order', () => {
	const confirmation = make_confirmation(
		'?reference_id=PR-1',
		async () => ({}),
	);

	assert.equal(confirmation.is_cash_on_delivery, false);
});

function server_error(status, message) {
	return Object.assign(new Error(message), { status });
}

async function run_timers(timers) {
	while (timers.length) {
		await timers.shift()();
	}
}

test('a server error while confirming keeps asking, then shows the paid order', async () => {
	const timers = [];
	const answers = [
		() => {
			throw server_error(508, 'LOOP DETECTED');
		},
		() => ({ status: 'Paid', order: null }),
	];
	const confirmation = make_confirmation(
		'?session_id=cs_test_1',
		async () => answers.shift()(),
		timers,
	);

	await confirmation.init();

	assert.equal(confirmation.status, 'pending');
	assert.equal(confirmation.error, '');

	await run_timers(timers);

	assert.equal(confirmation.status, 'paid');
	assert.equal(confirmation.error, '');
});

test('a store that never answers ends on taking longer, not on a failed payment', async () => {
	const timers = [];
	const confirmation = make_confirmation(
		'?session_id=cs_test_1',
		async () => {
			throw server_error(0, 'Could not reach the store.');
		},
		timers,
	);

	await confirmation.init();
	await run_timers(timers);

	assert.equal(confirmation.status, 'pending');
	assert.equal(confirmation.polls, confirmation.max_polls);
	assert.equal(confirmation.is_still_polling, false);
	assert.equal(confirmation.error, '');
	assert.equal(confirmation.had_network_error, true);
});

function make_storage() {
	const values = new Map();
	return {
		getItem: (key) => values.get(key) ?? null,
		setItem: (key, value) => values.set(key, String(value)),
		removeItem: (key) => values.delete(key),
	};
}

function make_confirmation_env(search, complete, config, extra = {}) {
	const timers = [];
	const context = {
		commera: {
			checkout: { complete },
			cart: { get: async () => null },
			account: { get_order: async () => null },
		},
		setTimeout: (callback) => timers.push(callback),
		clearTimeout: () => {},
		addEventListener() {},
		document: { addEventListener() {} },
		location: { search, origin: 'http://shop.test' },
		sessionStorage: make_storage(),
		URL,
		URLSearchParams,
		...extra,
	};
	vm.createContext(context);
	vm.runInContext(readFileSync(STARTER_SCRIPT, 'utf8'), context);
	return { confirmation: context.order_confirmation(config), context, timers };
}

test('confirmed order fires Purchase/purchase analytics once per order via sessionStorage', async () => {
	const fbq_calls = [];
	const gtag_calls = [];
	const storage = make_storage();
	const order = {
		name: 'SO-2026-0001',
		link: '/account/orders/detail?order_id=SO-2026-0001',
		grand_total: 250,
		currency: 'SAR',
	};
	const first = make_confirmation_env(
		'?reference_id=REF-1',
		async () => ({ status: 'Paid', order }),
		{},
		{
			sessionStorage: storage,
			fbq: (...args) => fbq_calls.push(args),
			gtag: (...args) => gtag_calls.push(args),
		},
	);
	await first.confirmation.init();

	assert.equal(first.confirmation.status, 'paid');
	assert.deepEqual(structuredClone(fbq_calls), [
		[
			'track',
			'Purchase',
			{ value: 250, currency: 'SAR' },
			{ eventID: 'SO-2026-0001' },
		],
	]);
	assert.deepEqual(structuredClone(gtag_calls), [
		[
			'event',
			'purchase',
			{ transaction_id: 'SO-2026-0001', value: 250, currency: 'SAR' },
		],
	]);
	assert.equal(storage.getItem('fb_purchase_SO-2026-0001'), '1');

	// Reloading the same confirmation page does not fire Purchase a second time.
	const second = make_confirmation_env(
		'?reference_id=REF-1',
		async () => ({ status: 'Paid', order }),
		{},
		{
			sessionStorage: storage,
			fbq: (...args) => fbq_calls.push(args),
			gtag: (...args) => gtag_calls.push(args),
		},
	);
	await second.confirmation.init();
	assert.equal(fbq_calls.length, 1);
	assert.equal(gtag_calls.length, 1);
});

test('direct order_id landing starts paid without polling checkout.complete', async () => {
	let complete_calls = 0;
	const seeded = {
		order: {
			name: 'SO-OWNED-1',
			link: '/account/orders/detail?order_id=SO-OWNED-1',
			grand_total: 100,
			currency: 'INR',
		},
		details: {
			total: 100,
			shipping: 0,
			discounts: [
				{ discount_class: 'Order', code: 'SAVE10', amount: 10 },
				{ discount_class: 'Shipping', code: 'FREESHIP', amount: 15 },
			],
		},
	};
	const { confirmation } = make_confirmation_env(
		'?order_id=SO-OWNED-1',
		async () => {
			complete_calls += 1;
			return { status: 'Paid', order: null };
		},
		seeded,
	);
	await confirmation.init();

	assert.equal(confirmation.status, 'paid');
	assert.equal(complete_calls, 0);
	assert.equal(confirmation.order_discounts.length, 1);
	assert.equal(confirmation.shipping_discounts.length, 1);
	assert.equal(confirmation.shipping_amount, 15);
});

test('missing reference_id and 403/404 refusals show unconfirmed state', async () => {
	const missing = make_confirmation_env('', async () => ({}), {});
	await missing.confirmation.init();
	assert.equal(missing.confirmation.status, 'unconfirmed');

	const forbidden = make_confirmation_env(
		'?reference_id=REF-EXPIRED',
		async () => {
			throw server_error(403, 'Not permitted');
		},
		{},
	);
	await forbidden.confirmation.init();
	assert.equal(forbidden.confirmation.status, 'unconfirmed');
});

test('check_again retries after polling times out and confirms the order', async () => {
	let attempt = 0;
	const { confirmation, timers } = make_confirmation_env(
		'?reference_id=REF-SLOW',
		async () => {
			attempt += 1;
			if (attempt <= 10) return { status: 'Pending', order: null };
			return {
				status: 'Paid',
				order: {
					name: 'SO-SLOW',
					link: '/order',
					grand_total: 50,
					currency: 'INR',
				},
			};
		},
		{},
	);

	await confirmation.init();
	await run_timers(timers);
	assert.equal(confirmation.status, 'pending');
	assert.equal(confirmation.is_still_polling, false);

	await confirmation.check_again();
	assert.equal(confirmation.status, 'paid');
	assert.equal(confirmation.order.name, 'SO-SLOW');
});
