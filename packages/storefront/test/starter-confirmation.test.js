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
});
