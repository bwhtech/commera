import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import vm from 'node:vm';

import * as sdk from '../index.js';

const STARTER_SCRIPT = new URL(
	'../../../commera/public/themes/commera_standard/scripts/storefront.js',
	import.meta.url,
);

function make_storage() {
	const values = new Map();
	return {
		getItem: (key) => values.get(key) ?? null,
		setItem: (key, value) => values.set(key, String(value)),
		removeItem: (key) => values.delete(key),
	};
}

function make_page(commera = {}) {
	const dispatched = [];
	const merged_commera = {
		t: (text, ...args) =>
			String(text).replace(/\{(\d+)\}/g, (match, idx) =>
				args[idx] === undefined ? match : String(args[idx]),
			),
		format: {
			date: (value, style = 'medium') => sdk.format.date(value, style),
			...(commera.format ?? {}),
		},
		gift_cards: {
			...sdk.gift_cards,
			...(commera.gift_cards ?? {}),
		},
		...commera,
	};
	// Keep nested SDK helpers when the caller overrides only one method (e.g. check_balance).
	if (commera.gift_cards) {
		merged_commera.gift_cards = { ...sdk.gift_cards, ...commera.gift_cards };
	}
	if (commera.format) {
		merged_commera.format = {
			date: (value, style = 'medium') => sdk.format.date(value, style),
			...commera.format,
		};
	}
	const context = {
		commera: merged_commera,
		events: {},
		dispatched,
		addEventListener(name, callback) {
			context.events[name] = callback;
		},
		dispatchEvent(event) {
			dispatched.push(event);
		},
		CustomEvent: class CustomEvent {
			constructor(type, init = {}) {
				this.type = type;
				this.detail = init.detail;
			}
		},
		document: { addEventListener() {}, documentElement: { lang: 'en' } },
		sessionStorage: make_storage(),
		history: { replaceState() {} },
		location: {
			href: 'https://shop.example.com/cart',
			pathname: '/cart',
			search: '',
			assign(url) {
				context.opened = url;
			},
		},
		Alpine: {
			store() {
				return { quantity_of: () => 0 };
			},
		},
		setTimeout,
		clearTimeout,
	};
	vm.createContext(context);
	vm.runInContext(readFileSync(STARTER_SCRIPT, 'utf8'), context);
	return context;
}

test('gift_card_recipient_form delegates validation and attribute building to commera.gift_cards', () => {
	const page = make_page();
	const form = page.gift_card_recipient_form();

	assert.equal(form.max_message_length, 250);
	assert.equal(form.remaining_chars, 250);
	assert.equal(form.validate(), true);
	assert.equal(form.build_attributes(), undefined);

	form.send_to_recipient = true;
	assert.equal(form.validate(), false);
	assert.equal(form.error_field, 'recipient_email');

	form.recipient_email = 'maya@example.com';
	form.recipient_name = '  Maya Ali  ';
	form.recipient_message = 'Happy Birthday!';
	form.send_on = form.min_date;
	assert.equal(form.remaining_chars, 250 - 'Happy Birthday!'.length);
	assert.equal(form.validate(), true);
	assert.equal(form.error, '');
	const attrs = form.build_attributes();
	assert.equal(attrs.send_to_recipient, '1');
	assert.equal(attrs.recipient_email, 'maya@example.com');
	assert.equal(attrs.recipient_name, 'Maya Ali');
	assert.equal(attrs.recipient_message, 'Happy Birthday!');
	assert.equal(attrs.send_on, form.min_date);
	assert.equal(attrs.timezone_offset, String(new Date().getTimezoneOffset()));
});

test('product_form passes recipient attributes to cart.add_lines and blocks invalid recipient form', async () => {
	const added_payloads = [];
	const page = make_page({
		product: {
			get_variant_options: () => [],
			select_variant: (product) => product.variants[0],
		},
		cart: {
			add_lines: async (lines) => {
				added_payloads.push(lines);
				return { lines: [] };
			},
		},
	});
	const product = page.product_form({
		id: 'GC-PROD',
		currency: 'INR',
		price: 500,
		is_gift_card: true,
		options: [],
		variants: [
			{
				id: 'GC-500',
				title: '500',
				price: 500,
				available: true,
				quantity_available: null,
			},
		],
		variant_id: 'GC-500',
		in_wishlist: false,
		is_guest: true,
	});
	const recipient = page.gift_card_recipient_form();
	product.register_recipient_form(recipient);

	// Invalid recipient form blocks add_to_cart.
	recipient.send_to_recipient = true;
	recipient.recipient_email = '';
	await product.add_to_cart();
	assert.equal(added_payloads.length, 0);
	assert.ok(recipient.error);

	// Valid recipient form sends attributes on cart.add_lines.
	recipient.recipient_email = 'friend@example.com';
	recipient.recipient_name = 'Omar';
	recipient.recipient_message = 'Enjoy your gift!';
	await product.add_to_cart();
	assert.equal(added_payloads.length, 1);
	assert.equal(added_payloads[0][0].item_code, 'GC-500');
	assert.equal(added_payloads[0][0].qty, 1);
	assert.equal(added_payloads[0][0].attributes.send_to_recipient, '1');
	assert.equal(
		added_payloads[0][0].attributes.recipient_email,
		'friend@example.com',
	);
	assert.equal(added_payloads[0][0].attributes.recipient_name, 'Omar');
	assert.equal(
		added_payloads[0][0].attributes.recipient_message,
		'Enjoy your gift!',
	);
	assert.equal(
		added_payloads[0][0].attributes.timezone_offset,
		String(new Date().getTimezoneOffset()),
	);
});

test('format_recipient_summary delegates to commera.gift_cards with localized medium dates', () => {
	globalThis.commera_storefront_config = {
		localization: { language: { code: 'en', direction: 'ltr' } },
	};
	const page = make_page();
	assert.equal(page.format_recipient_summary(null), '');
	assert.equal(
		page.format_recipient_summary({
			send_to_recipient: '1',
			recipient_name: 'Maya Ali',
			recipient_email: 'maya@example.com',
			send_on: '2026-12-30',
		}),
		'For Maya Ali (maya@example.com)\nSends on Dec 30, 2026',
	);
});

test('order_summary applies unified codes and removes applied gift cards cleanly', async () => {
	const applied = [];
	const removed = [];
	const page = make_page({
		cart: {
			apply_code: async (code) => {
				applied.push(code);
				return { applied_kind: 'gift_card' };
			},
			remove_gift_card: async (gift_card_id) => {
				removed.push(gift_card_id);
				return {};
			},
		},
	});
	const summary = page.order_summary();
	summary.$store = {
		cart: {
			cart: {
				total: 1000,
				gift_card_total: 400,
				amount_due: 600,
				applied_gift_cards: [
					{
						gift_card: 'GC-2026-00001',
						masked_code: '•••• •••• •••• 7K9P',
						last_characters: '7K9P',
						amount: 400,
						balance: 500,
						remaining_balance: 100,
						currency: 'INR',
					},
				],
				dropped_gift_cards: [
					{
						gift_card: 'GC-2026-00002',
						masked_code: '•••• •••• •••• 9999',
						reason: 'Gift card is no longer available.',
					},
				],
			},
			money: (value) => `₹${value}`,
			signed_money: (value) =>
				value < 0 ? `-₹${Math.abs(value)}` : `₹${value}`,
		},
	};

	summary.code = '  7K9P-M4XQ-R8WT-3V2N  ';
	await summary.apply_code();
	assert.deepEqual(applied, ['7K9P-M4XQ-R8WT-3V2N']);
	assert.equal(summary.code, '');
	assert.equal(summary.applied_gift_cards.length, 1);
	assert.equal(summary.dropped_gift_cards.length, 1);
	assert.equal(summary.gift_card_total, 400);
	assert.equal(summary.summary_amount_due, 600);

	await summary.remove_gift_card('GC-2026-00001');
	assert.deepEqual(removed, ['GC-2026-00001']);
});

function make_checkout_instance(page, overrides = {}) {
	return page.checkout({
		saved_addresses: [],
		saved_countries: {},
		country: 'India',
		is_guest: true,
		pickup_titles: {},
		market_switches: { countries: {}, markets: {} },
		phone_countries: [
			{ name: 'India', title: 'India', code: 'in', isd: '+91' },
		],
		default_address_format: {
			states: [],
			state_label: 'State',
			postcode_label: 'Postcode',
		},
		...overrides,
	});
}

test('gift cards cover the estimated tax before an address and give way to the saved amounts after', () => {
	const page = make_page();
	const form = make_checkout_instance(page);
	// Alpine reads the nested summary first and the checkout form after it, with one shared `this`.
	const summary = Object.create(
		form,
		Object.getOwnPropertyDescriptors(page.order_summary()),
	);
	const card = (gift_card, amount, balance) => ({
		gift_card,
		amount,
		balance,
		remaining_balance: balance - amount,
	});
	const cart = {
		total: 200,
		estimated_tax: { label: 'GST', total: 10 },
		applied_gift_cards: [card('GC-1', 200, 1660)],
		gift_card_total: 200,
	};
	form.$store = { cart: { cart } };

	assert.equal(form.total, 210);
	assert.equal(form.applied_gift_cards[0].amount, 210);
	assert.equal(form.applied_gift_cards[0].remaining_balance, 1450);
	assert.equal(form.gift_card_total, 210);
	assert.equal(form.amount_due, 0);
	assert.equal(summary.applied_gift_cards[0].amount, 210);
	assert.equal(summary.gift_card_total, 210);
	assert.equal(summary.amount_due, 0);

	cart.applied_gift_cards = [card('GC-1', 150, 150), card('GC-2', 50, 55)];
	assert.deepEqual(
		form.applied_gift_cards.map((row) => row.amount),
		[150, 55],
	);
	assert.equal(form.amount_due, 5);

	form.state = {
		shipping_address: { name: 'ADDR-1' },
		summary: {
			total: 260,
			shipping: 50,
			amount_due: 0,
			applied_gift_cards: [card('GC-1', 260, 1660)],
			gift_card_total: 260,
		},
	};
	form.editing_address = true;
	assert.equal(form.total, 210);
	assert.equal(summary.gift_card_total, 210);
	assert.equal(form.gift_card_total, 210);
	form.editing_address = false;
	assert.equal(form.gift_card_total, 260);
	assert.equal(summary.gift_card_total, 260);
	assert.equal(form.applied_gift_cards[0].remaining_balance, 1400);
	assert.equal(form.amount_due, 0);
});

test('digital-only checkout skips shipping options, submits billing address only, and proceeds to payment', async () => {
	const saved_addresses_payloads = [];
	const page = make_page({
		checkout: {
			set_addresses: async (args) => {
				saved_addresses_payloads.push(args);
				return {
					digital_only: true,
					billing_address: {
						name: 'ADDR-BILL-1',
						address_line1: '10 Palm Street',
						city: 'Mumbai',
						country: 'India',
					},
					version: 'v-digital',
					summary: { total: 500, gift_card_total: 0, amount_due: 500 },
				};
			},
			list_shipping_options: async () =>
				assert.fail('must skip shipping lookup for digital-only cart'),
			list_payment_methods: async () => [{ id: 'Stripe', title: 'Stripe' }],
		},
	});
	const form = make_checkout_instance(page);
	form.$store = { cart: { cart: { total: 500, digital_only: true } } };
	assert.equal(form.is_digital_only, true);

	form.email = 'buyer@example.com';
	form.forms.billing.address_line1 = '10 Palm Street';
	form.forms.billing.city = 'Mumbai';
	form.forms.billing.country = 'India';
	form.forms.billing.phone = '9876543210';

	await form.save_address();
	assert.equal(form.error, '');
	assert.equal(form.editing_address, false);
	assert.equal(saved_addresses_payloads.length, 1);
	assert.equal(saved_addresses_payloads[0].shipping_address, undefined);
	assert.equal(
		saved_addresses_payloads[0].billing_address.address_line1,
		'10 Palm Street',
	);
	assert.equal(form.shipping_reason, 'digital_only');
	assert.equal(form.needs_shipping_option, false);
	assert.equal(form.delivery_unavailable, false);
	assert.equal(form.payment_method, 'Stripe');
	assert.match(form.address_recap, /10 Palm Street/);
});

test('split-tender and zero-due gift card checkouts send amount_due and hide gateways at zero due', async () => {
	const started = [];
	let method_lookups = 0;
	const page = make_page({
		checkout: {
			list_shipping_options: async () => ({ options: [], reason: 'standard' }),
			list_payment_methods: async () => {
				method_lookups += 1;
				return [{ id: 'Stripe', title: 'Stripe' }];
			},
			start_payment: async (args) => {
				started.push(args);
				return {
					redirect_url: '/account/orders/confirmation?reference_id=GC-ORDER',
				};
			},
		},
	});
	const form = make_checkout_instance(page, { is_guest: false });
	form.$store = {
		cart: { cart: { total: 1000, gift_card_total: 400, amount_due: 600 } },
	};
	form.editing_address = false;

	// Split tender: 1000 total, 400 gift card, 600 amount_due.
	form.state = {
		version: 'v-split',
		billing_address: { name: 'ADDR-1' },
		shipping_address: { name: 'ADDR-1' },
		summary: { total: 1000, gift_card_total: 400, amount_due: 600 },
	};
	await form.load_options();
	assert.equal(method_lookups, 1);
	assert.equal(form.no_payment_due, false);
	assert.equal(form.covered_by_gift_card, false);
	assert.equal(form.amount_due, 600);
	assert.equal(form.payment_method, 'Stripe');
	await form.pay();
	assert.equal(started[0].payment_method, 'Stripe');
	assert.equal(started[0].expected_total, 600);
	assert.equal(started[0].expected_version, 'v-split');

	// Full gift card coverage: 1000 total, 1000 gift card, 0 amount_due.
	form.busy = false;
	form.state = {
		version: 'v-zero-gc',
		billing_address: { name: 'ADDR-1' },
		shipping_address: { name: 'ADDR-1' },
		summary: { total: 1000, gift_card_total: 1000, amount_due: 0 },
	};
	await form.load_options();
	assert.equal(method_lookups, 1, 'zero-due gift card skips gateway lookup');
	assert.equal(form.no_payment_due, true);
	assert.equal(form.covered_by_gift_card, true);
	assert.equal(form.payment_method, '');
	assert.equal(form.needs_payment_method, false);
	assert.equal(form.amount_due, 0);
	await form.pay();
	assert.equal(started[1].payment_method, '');
	assert.equal(started[1].expected_total, 0);
	assert.equal(started[1].expected_version, 'v-zero-gc');
});

test('gift_card_balance_checker keeps previous result dimmed during lookup, tracks checked_code staleness, formats expiry, and aligns Disabled tone', async () => {
	let resolve_second;
	let calls = 0;
	const refusal =
		"We couldn't find an active gift card with that code. Check the code and try again.";
	const page = make_page({
		gift_cards: {
			check_balance: (code) => {
				calls += 1;
				if (code === 'BAD-CODE') {
					return Promise.reject(new Error(refusal));
				}
				if (code === 'PENDING-CODE') {
					return new Promise((resolve) => {
						resolve_second = resolve;
					});
				}
				return Promise.resolve({
					masked_code: '•••• •••• •••• 7K9P',
					last_characters: '7K9P',
					balance: 50,
					initial_value: 200,
					formatted_balance: '₹50.00',
					formatted_initial_value: '₹200.00',
					status: 'Active',
					expires_on: '2027-12-24',
					formatted_expires_on: 'December 24, 2027',
				});
			},
		},
	});
	const checker = page.gift_card_balance_checker();
	checker.code = ' 7K9P-M4XQ-R8WT-3V2N ';
	await checker.lookup();
	assert.equal(calls, 1);
	assert.equal(checker.error, '');
	assert.equal(checker.checked_code, '7K9PM4XQR8WT3V2N');
	assert.equal(checker.is_stale_result, false);
	assert.equal(checker.result.masked_code, '•••• •••• •••• 7K9P');
	assert.equal(checker.compact_code, '•••• 7K9P');
	assert.equal(checker.is_partially_spent, true);
	assert.equal(checker.balance_percent, 25);
	assert.equal(
		checker.format_expiry('Expires {0}'),
		'Expires December 24, 2027',
	);
	assert.equal(
		checker.status_label({ status: 'Exhausted', status_label: 'Used' }),
		'Used',
	);
	assert.equal(
		checker.status_badge_class({ status_tone: 'success' }),
		'bg-surface-green-2 text-ink-green-8',
	);
	assert.equal(
		checker.status_badge_class({ status_tone: 'neutral' }),
		'bg-surface-gray-2 text-ink-gray-7',
	);

	// Same normalized code is not stale; editing to a different code marks previous result stale.
	checker.code = '7k9pm4xqr8wt3v2n';
	assert.equal(checker.is_stale_result, false);
	checker.code = '7K9P-M4XQ-R8WT-3V2';
	checker.on_code_input();
	assert.equal(checker.is_stale_result, true);
	assert.equal(checker.result.last_characters, '7K9P');

	// Subsequent lookup keeps previous result visible (dimmed via busy) until it resolves.
	checker.code = 'PENDING-CODE';
	const pending = checker.lookup();
	assert.equal(checker.busy, true);
	assert.equal(checker.result.last_characters, '7K9P');
	resolve_second({
		masked_code: '•••• •••• •••• 2W6M',
		last_characters: '2W6M',
		balance: 200,
		initial_value: 200,
		formatted_balance: '₹200.00',
		formatted_initial_value: '₹200.00',
		status: 'Active',
		expires_on: null,
		formatted_expires_on: null,
	});
	await pending;
	assert.equal(checker.busy, false);
	assert.equal(checker.checked_code, 'PENDINGCODE');
	assert.equal(checker.is_stale_result, false);
	assert.equal(checker.compact_code, '•••• 2W6M');
	assert.equal(checker.is_partially_spent, false);
	assert.equal(checker.format_expiry('Expires {0}'), '');

	// Clearing the input clears the displayed result and checked_code.
	checker.code = '   ';
	checker.on_code_input();
	assert.equal(checker.result, null);
	assert.equal(checker.checked_code, '');
	assert.equal(checker.is_stale_result, false);

	checker.code = 'BAD-CODE';
	await checker.lookup();
	assert.equal(checker.result, null);
	assert.equal(checker.checked_code, '');
	assert.equal(checker.error, refusal);

	// Typing after an error clears the error immediately.
	checker.code = 'BAD-COD';
	checker.on_code_input();
	assert.equal(checker.error, '');
});

test('gift_card_view confirms copy only on clipboard success and falls back to selection + error on failure', async () => {
	const selected_nodes = [];
	const range = {
		selectNodeContents(node) {
			selected_nodes.push(node);
		},
	};
	const selection = {
		removed: false,
		added: null,
		removeAllRanges() {
			this.removed = true;
		},
		addRange(r) {
			this.added = r;
		},
	};

	// Failure path: clipboard rejects and execCommand returns false.
	const fail_page = make_page();
	fail_page.navigator = {
		clipboard: {
			writeText: () => Promise.reject(new Error('denied')),
		},
	};
	fail_page.document = {
		addEventListener() {},
		execCommand: () => false,
		createElement: () => ({
			style: {},
			setAttribute() {},
			select() {},
			remove() {},
		}),
		body: { appendChild() {} },
		createRange: () => range,
	};
	fail_page.getSelection = () => selection;

	const fail_view = fail_page.gift_card_view({
		code: 'ABCD-1234-EFGH-5678',
		copied_label: 'Gift card code copied',
		copy_error_label: "Couldn't copy. Select the code to copy it manually.",
	});
	const fake_code_el = { id: 'code' };
	fail_view.$refs = { code_el: fake_code_el };

	await fail_view.copy_code();
	assert.equal(fail_view.copied, false);
	assert.equal(
		fail_view.copy_error,
		"Couldn't copy. Select the code to copy it manually.",
	);
	assert.equal(
		fail_view.announcement,
		"Couldn't copy. Select the code to copy it manually.",
	);
	assert.deepEqual(selected_nodes, [fake_code_el]);
	assert.equal(selection.removed, true);
	assert.equal(selection.added, range);

	// Success path: clipboard resolves cleanly.
	const copied_values = [];
	const ok_page = make_page();
	ok_page.navigator = {
		clipboard: {
			writeText: async (text) => {
				copied_values.push(text);
			},
		},
	};
	const ok_view = ok_page.gift_card_view({
		code: 'ABCD-1234-EFGH-5678',
		copied_label: 'Gift card code copied',
	});
	await ok_view.copy_code();
	assert.deepEqual(copied_values, ['ABCD-1234-EFGH-5678']);
	assert.equal(ok_view.copied, true);
	assert.equal(ok_view.copy_error, '');
	assert.equal(ok_view.announcement, 'Gift card code copied');
	clearTimeout(ok_view._copy_timer);
});

test('gift_card_recipient_form sets error_field, focuses offending field, and feeds product_form live preview', () => {
	const focused = [];
	const page = make_page({
		product: {
			get_variant_options: () => [],
			select_variant: (product) => product.variants[0],
		},
		format: {
			money: (amount, currency, precision = 2) =>
				`₹${Number(amount).toFixed(precision)}`,
		},
	});
	const product = page.product_form({
		id: 'GC-PROD',
		currency: 'INR',
		price: 500,
		is_gift_card: true,
		options: [],
		variants: [{ id: 'GC-500', title: '500', price: 500, available: true }],
		variant_id: 'GC-500',
		in_wishlist: false,
		is_guest: true,
	});
	const form = page.gift_card_recipient_form();
	form.$refs = {
		recipient_email: { focus: () => focused.push('recipient_email') },
		send_on: { focus: () => focused.push('send_on') },
	};
	product.register_recipient_form(form);

	assert.equal(product.is_gifting, false);
	assert.equal(product.gift_note.name, '');
	assert.equal(product.format_denomination(product.variants[0]), '₹500');

	form.send_to_recipient = true;
	form.recipient_name = 'Aanya Patel';
	assert.equal(product.is_gifting, true);
	assert.equal(product.gift_note.name, 'Aanya Patel');

	assert.equal(form.validate(), false);
	assert.equal(form.error_field, 'recipient_email');
	assert.deepEqual(focused, ['recipient_email']);

	form.clear_error('send_on');
	assert.equal(form.error_field, 'recipient_email');
	form.clear_error('recipient_email');
	assert.equal(form.error_field, '');
	assert.equal(form.error, '');

	form.recipient_email = 'aanya@example.com';
	form.schedule(true);
	assert.equal(form.send_on, sdk.gift_cards.local_iso_date(1));
	form.send_on = '';
	assert.equal(form.validate(), false);
	assert.equal(form.error_field, 'send_on');
	form.schedule(false);
	assert.equal(form.send_on, '');
	assert.equal(form.validate(), true);
	focused.length = 1;

	form.recipient_email = 'aanya@example.com';
	form.send_on = '2000-01-01';
	assert.equal(form.validate(), false);
	assert.equal(form.error_field, 'send_on');
	assert.deepEqual(focused, ['recipient_email', 'send_on']);
});

test('a gift card amount in a number format without decimals keeps its thousands', () => {
	const page = make_page({ format: { money: () => '¥10,000' } });
	const variant = { id: 'GC', title: '10000', price: 10000, available: true };
	const product = page.product_form({
		is_gift_card: true,
		currency: 'JPY',
		options: [],
		variants: [variant],
		variant_id: 'GC',
	});
	assert.equal(product.format_denomination(variant), '¥10,000');
});

test('checkout.open_code_input expands mobile summary and focuses #discount-code', () => {
	let focused = false;
	const page = make_page();
	page.document = {
		addEventListener() {},
		getElementById(id) {
			if (id === 'discount-code') {
				return {
					focus() {
						focused = true;
					},
				};
			}
			return null;
		},
	};
	const form = make_checkout_instance(page);
	form.$store = {
		cart: {
			cart: {
				applied_gift_cards: [
					{
						gift_card: 'GC-1',
						last_characters: 'NZUU',
						masked_code: '•••• •••• •••• NZUU',
						amount: 250,
					},
				],
			},
		},
	};
	assert.equal(form.applied_gift_cards.length, 1);
	assert.equal(form.applied_gift_card_last4, 'NZUU');
	assert.equal(form.summary_open, false);

	// Expanding summary directly (checkout Change button) never focuses #discount-code.
	form.summary_open = true;
	assert.equal(form.summary_open, true);
	assert.equal(focused, false);

	// open_code_input (Add discount or gift card button) expands summary and focuses #discount-code.
	form.summary_open = false;
	form.open_code_input();
	assert.equal(form.summary_open, true);
	assert.equal(focused, true);
});

test('gift_card_view skips copy when code is omitted for non-redeemable cards', async () => {
	let copied = false;
	const page = make_page();
	page.navigator = {
		clipboard: {
			writeText: async () => {
				copied = true;
			},
		},
	};
	const view = page.gift_card_view({ code: '' });
	await view.copy_code();
	assert.equal(copied, false);
	assert.equal(view.copied, false);
	assert.equal(view.copy_error, '');
});

test('the send date calendar stays inside the allowed dates and closes on a pick', () => {
	const page = make_page();
	const form = page.gift_card_recipient_form();
	form.$nextTick = () => {};
	form.$refs = { send_on: { focus() {} } };
	form.min_date = '2026-12-29';
	form.max_date = '2027-02-10';
	form.schedule(true);
	assert.equal(form.calendar_open, true);

	form.focus_date = '2026-12-31';
	assert.equal(form.has_previous_month, false);
	assert.equal(form.days.length, 31);
	assert.equal(form.days[0].column, 3);
	assert.deepEqual(
		Array.from(
			form.days.filter((day) => !day.disabled),
			(day) => day.number,
		),
		[29, 30, 31],
	);

	const press = (key) => form.move_day({ key, preventDefault() {} });
	press('ArrowRight');
	assert.equal(form.focus_date, '2027-01-01');
	press('PageUp');
	assert.equal(form.focus_date, '2026-12-29');
	form.focus_date = '2027-01-31';
	press('PageDown');
	assert.equal(form.focus_date, '2027-02-10');
	assert.equal(form.has_next_month, false);

	form.pick_day('2027-02-03');
	assert.equal(form.send_on, '2027-02-03');
	assert.equal(form.calendar_open, false);
});
