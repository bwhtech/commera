import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import vm from 'node:vm';

const STARTER_SCRIPT = new URL(
	'../../../commera/public/themes/commera_standard/scripts/storefront.js',
	import.meta.url,
);

function make_confirmation(search, complete, timers = [], checkout = {}) {
	const context = {
		commera: {
			checkout: { complete, ...checkout },
			cart: { get: async () => null },
			url: (path) => `/en${path}`,
		},
		setTimeout: (callback) => timers.push(callback),
		addEventListener() {},
		document: { addEventListener() {} },
		location: {
			search,
			origin: 'http://shop.test',
			assign(url) {
				context.opened = url;
			},
		},
		URL,
		URLSearchParams,
	};
	vm.createContext(context);
	vm.runInContext(readFileSync(STARTER_SCRIPT, 'utf8'), context);
	const confirmation = context.order_confirmation();
	Object.defineProperty(confirmation, 'opened', { get: () => context.opened });
	return confirmation;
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

const CONFIRMATION_TEMPLATE = new URL(
	'../../../commera/themes/commera_standard/pages/account/orders/confirmation.html',
	import.meta.url,
);

function mpesa_payment(fields = {}) {
	return {
		collects_phone: true,
		phone: '0708 374 149',
		amount: 901,
		currency: 'KES',
		reason_code: null,
		message: null,
		detail: null,
		receipt: null,
		receipt_label: null,
		...fields,
	};
}

test('an M-Pesa payment in progress names the phone and the amount', async () => {
	const timers = [];
	const confirmation = make_confirmation(
		'?reference_id=PR-1',
		async () => ({
			status: 'Pending',
			gateway: 'M-Pesa',
			payment: mpesa_payment(),
		}),
		timers,
	);

	await confirmation.init();

	assert.equal(confirmation.status, 'pending');
	assert.equal(confirmation.collects_phone, true);
	assert.equal(confirmation.payment.phone, '0708 374 149');
	assert.equal(confirmation.currency, 'KES');
	const template = readFileSync(CONFIRMATION_TEMPLATE, 'utf8');
	assert.match(template, /Check your phone/);
	assert.match(
		template,
		/<bdi dir="ltr" class="tabular[^"]*" x-text="payment.phone">/,
	);
	assert.match(template, /x-html="money\(payment.amount\)"/);
	assert.match(
		template,
		/Wrong number\? Wait for this prompt to end, then change the number./,
	);
});

const FAILURES = [
	[
		'Expired',
		'phone_unreachable',
		'The prompt did not reach 0708 374 149.',
		'No money was taken. Your cart is still saved.',
	],
	[
		'Cancelled',
		'cancelled_by_user',
		'You cancelled the M-Pesa prompt.',
		'No money was taken. Your cart is still saved.',
	],
	[
		'Expired',
		'expired',
		'The prompt on 0708 374 149 expired before you entered your PIN.',
		'No money was taken. Your cart is still saved.',
	],
	[
		'Not Paid',
		'wrong_pin',
		'The M-Pesa PIN was not correct.',
		'No money was taken. Your cart is still saved.',
	],
	[
		'Not Paid',
		'insufficient_funds',
		'Your M-Pesa balance is too low to pay KSh 901.',
		'No money was taken. Your cart is still saved.',
	],
	[
		'Not Paid',
		'subscriber_busy',
		'Another M-Pesa payment is open on 0708 374 149.',
		'No money was taken. Your cart is still saved.',
	],
	[
		'Not Paid',
		'duplicate_request',
		'You sent a prompt for this amount less than 2 minutes ago.',
		'No money was taken. Your cart is still saved.',
	],
	[
		'Expired',
		'prompt_not_sent',
		'M-Pesa could not send the prompt.',
		'No money was taken. Your cart is still saved.',
	],
	[
		'Not Paid',
		'account_locked',
		'Your M-Pesa account is locked.',
		'No money was taken. Your cart is still saved.',
	],
	[
		'Not Paid',
		'daily_limit_exceeded',
		'M-Pesa cannot take a payment of KSh 901 from this account.',
		'No money was taken. Your cart is still saved.',
	],
	[
		'Not Paid',
		'merchant_setup',
		'M-Pesa is not available for this store right now.',
		'Your cart is still saved.',
	],
	[
		'Not Paid',
		'declined',
		'M-Pesa did not complete the payment.',
		'Your cart is still saved.',
	],
];

for (const [status, reason_code, message, detail] of FAILURES) {
	test(`a failed M-Pesa payment shows the server copy: ${reason_code}`, async () => {
		const confirmation = make_confirmation('?reference_id=PR-1', async () => ({
			status,
			gateway: 'M-Pesa',
			order: null,
			payment: mpesa_payment({ reason_code, message, detail }),
		}));

		await confirmation.init();

		assert.equal(confirmation.status, 'failed');
		assert.equal(confirmation.collects_phone, true);
		assert.equal(confirmation.payment.message, message);
		assert.equal(confirmation.payment.detail, detail);
		assert.equal(confirmation.error, '');
	});
}

function failed_mpesa(start_payment) {
	return make_confirmation(
		'?reference_id=PR-1',
		async () => ({
			status: 'Expired',
			gateway: 'M-Pesa',
			payment: mpesa_payment({ reason_code: 'expired', message: 'Expired.' }),
		}),
		[],
		{ start_payment },
	);
}

test('Send new prompt charges the same number for the same amount', async () => {
	const started = [];
	const confirmation = failed_mpesa(async (args) => {
		started.push(args);
		return {
			redirect_url: '/en/account/orders/confirmation?reference_id=PR-2',
		};
	});
	await confirmation.init();

	await confirmation.send_new_prompt();

	assert.equal(started.length, 1);
	assert.equal(started[0].payment_method, 'M-Pesa');
	assert.equal(started[0].payment_phone, '0708 374 149');
	assert.equal(started[0].expected_total, 901);
	assert.equal(
		confirmation.opened,
		'/en/account/orders/confirmation?reference_id=PR-2',
	);
	assert.equal(confirmation.resend.busy, 'same_number');
});

test('Change number sends the prompt to the new number', async () => {
	const started = [];
	const confirmation = failed_mpesa(async (args) => {
		started.push(args);
		return { redirect_url: '/next' };
	});
	await confirmation.init();

	confirmation.change_number();
	assert.equal(confirmation.new_phone, '0708 374 149');
	confirmation.new_phone = ' 0712 345 678 ';
	await confirmation.send_new_prompt(confirmation.new_phone);

	assert.equal(started[0].payment_phone, '0712 345 678');
	assert.equal(confirmation.resend.busy, 'new_number');
});

for (const [exc_type, message] of [
	[
		'MpesaPromptLimitError',
		'You can send a new prompt to 0708 374 149 in 4 minutes.',
	],
	[
		'ValidationError',
		'We sent an M-Pesa prompt to 0708 374 149. Wait for it to end, then try again.',
	],
]) {
	test(`a refused new prompt shows the reason in place: ${exc_type}`, async () => {
		const confirmation = failed_mpesa(async () => {
			throw Object.assign(new Error(message), { exc_type, status: 417 });
		});
		await confirmation.init();

		await confirmation.send_new_prompt();

		assert.equal(confirmation.resend.error, message);
		assert.equal(confirmation.resend.busy, false);
		assert.equal(confirmation.opened, undefined);
		assert.equal(confirmation.status, 'failed');
	});
}

test('a changed price sends the shopper back to the checkout', async () => {
	const confirmation = failed_mpesa(async () => {
		throw Object.assign(new Error('Your order total has changed.'), {
			exc_type: 'CheckoutPriceChangedError',
		});
	});
	await confirmation.init();

	await confirmation.send_new_prompt();

	assert.equal(confirmation.opened, '/en/cart/checkout');
	assert.equal(confirmation.resend.error, '');
});

test('a paid M-Pesa payment shows its receipt', async () => {
	const confirmation = make_confirmation('?reference_id=PR-1', async () => ({
		status: 'Paid',
		gateway: 'M-Pesa',
		order: null,
		payment: mpesa_payment({
			receipt: 'LGR7OWQX0R',
			receipt_label: 'M-Pesa receipt',
		}),
	}));

	await confirmation.init();

	assert.equal(confirmation.status, 'paid');
	assert.equal(confirmation.payment.receipt, 'LGR7OWQX0R');
	assert.equal(confirmation.payment.receipt_label, 'M-Pesa receipt');
});
