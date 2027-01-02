import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import vm from 'node:vm';
import * as product_sdk from '../product.js';

const STARTER_SCRIPT = new URL(
	'../../../commera/public/themes/commera_standard/scripts/storefront.js',
	import.meta.url,
);

// Runs the Starter script and its alpine:init, and returns what it registers.
function load_starter() {
	const stores = {};
	const components = {};
	const listeners = {};
	const context = {
		addEventListener() {},
		document: {
			addEventListener(name, listener) {
				listeners[name] = listener;
			},
		},
		Alpine: {
			store(name, store) {
				stores[name] = store;
			},
			data(name, component) {
				components[name] = component;
			},
		},
	};
	vm.createContext(context);
	vm.runInContext(readFileSync(STARTER_SCRIPT, 'utf8'), context);
	listeners['alpine:init']();
	return { context, cart: stores.cart, components };
}

test('a wholesale quote without addresses saves a destination before payment', async () => {
	const { components, context } = load_starter();
	const payments = [];
	context.window = { location: {} };
	context.commera = {
		account: {
			save_address: async (address) => ({ ...address, name: 'Dock' }),
		},
		wholesale: {
			start_quote_payment: async (data) => {
				payments.push(data);
				return { order_url: '/confirm' };
			},
		},
	};
	const form = components.quote_review_pay({
		quote_name: 'Q-1',
		needs_address: true,
		addresses: [],
		default_country: 'Egypt',
		payment_methods: [{ id: 'COD', is_cod: true }],
		summary: { cash_on_delivery: { total: 115 } },
		po_no: 'PO-17',
	});
	form.$nextTick = () => {};
	assert.equal(form.address_pending, true);
	await form.pay();
	assert.equal(payments.length, 0);
	Object.assign(form.form, { city: 'Cairo', address_line1: '1 Market St' });
	await form.save_address();
	assert.equal(form.address_pending, false);
	assert.equal(form.addresses[0].label, '1 Market St, Cairo, Egypt');
	assert.equal(payments.length, 0);
	await form.pay();
	assert.equal(payments.length, 1);
	assert.equal(payments[0].billing_address, 'Dock');
	assert.equal(payments[0].shipping_address, 'Dock');
	assert.equal(payments[0].expected_total, 115);
	assert.equal(payments[0].po_no, 'PO-17');
	assert.equal(context.window.location.href, '/confirm');
});

test('a failed address save keeps the quote and lets the buyer retry or cancel', async () => {
	const { components, context } = load_starter();
	context.commera = {
		account: {
			save_address: async () => {
				throw new Error('Try again');
			},
		},
	};
	const form = components.quote_review_pay({
		needs_address: true,
		addresses: [{ name: 'Office', label: 'London' }],
	});
	form.$nextTick = () => {};
	form.add_address();
	form.form.city = 'York';
	await form.save_address();
	assert.equal(form.error, 'Try again');
	assert.equal(form.form.city, 'York');
	assert.equal(form.address_pending, true);
	form.close_address();
	assert.equal(form.selected_address, 'Office');
	assert.equal(form.address_pending, false);
	assert.equal(form.error, '');
});

test('a new address in a secondary market starts in its country', () => {
	const { components } = load_starter();
	const book = components.address_book([], null, 'United Arab Emirates');
	book.edit();
	assert.equal(book.form.country, 'United Arab Emirates');
	book.edit({ name: 'ADDR-1', country: 'India' });
	assert.equal(book.form.country, 'India');
	assert.equal(components.address_book([], null, null).default_country, '');
});

test('a cart with a line the market does not price is flagged', () => {
	const { cart } = load_starter();
	cart.cart = { lines: [{ available: true }, { available: true }] };
	assert.equal(cart.has_unavailable, false);
	cart.cart = { lines: [{ available: true }, { available: false }] };
	assert.equal(cart.has_unavailable, true);
	cart.cart = null;
	assert.equal(cart.has_unavailable, false);
});

test('a line is over stock once the whole cart asks for more than is left', () => {
	const { cart } = load_starter();
	const line = (values) => ({ item_code: 'SKU-1', available: true, ...values });
	const is_over_stock = (...lines) => {
		cart.cart = { lines };
		return lines.map((entry) => cart.is_over_stock(entry));
	};
	const cases = [
		[{ qty: 5, quantity_available: 5 }, false],
		[{ qty: 5, quantity_available: 1 }, true],
		[{ qty: 1, quantity_available: 0 }, true],
		[{ qty: 1, quantity_available: -2 }, true],
		[{ qty: 3, quantity_available: 2.5 }, true],
		[{ qty: 5, quantity_available: null }, false],
		[{ qty: 5, quantity_available: 0, available: false }, false],
	];
	for (const [values, expected] of cases) {
		assert.deepEqual(
			is_over_stock(line(values)),
			[expected],
			JSON.stringify(values),
		);
	}
	assert.deepEqual(
		is_over_stock(
			line({ qty: 2, quantity_available: 3 }),
			line({ qty: 2, quantity_available: 3 }),
			line({ item_code: 'SKU-2', qty: 2, quantity_available: 3 }),
		),
		[true, true, false],
	);
});

test('a code a market switch removed is a notice, not a chip', () => {
	const { context } = load_starter();
	const summary = context.order_summary();
	const codes = [
		{ code: 'GULF10', applied: true, removed: false },
		{ code: 'INDIA20', applied: false, removed: true, reason: 'Not here.' },
	];
	summary.$store = { cart: { cart: { discount_codes: codes } } };
	assert.deepEqual(
		summary.discount_codes.map((code) => code.code),
		['GULF10'],
	);
	assert.deepEqual(
		summary.removed_codes.map((code) => code.code),
		['INDIA20'],
	);
});

test('inclusive summary keeps the line price before and after the address step', () => {
	const { context } = load_starter();
	const component = context.order_summary();
	component.$store = {
		cart: {
			cart: {
				total: 700,
				items_total: 699.95,
				discounts: [],
				taxes: [
					{ description: 'VAT 15% (included)', amount: 91.3, included: true },
				],
			},
		},
	};
	assert.equal(component.subtotal, 699.95);
	assert.equal(component.cart_taxes[0].included, true);
	component.summary = { items_total: 699.95, total: 700 };
	assert.equal(component.subtotal, 699.95);
	assert.equal(component.cart_taxes.length, 0);
});

test('a cart link discount code is applied once and leaves the address bar', async () => {
	const { context } = load_starter();
	const applied = [];
	context.URL = URL;
	context.commera = {
		cart: { apply_discount: async (code) => applied.push(code) },
	};
	context.location = {
		href: 'https://shop.test/cart/checkout?discount=SUMMER10&utm_source=ig',
	};
	context.history = {
		state: { step: 1 },
		replaceState(state, title, url) {
			context.location.href = String(url);
		},
	};

	await context.order_summary().init();
	await context.order_summary().init();

	assert.deepEqual(applied, ['SUMMER10']);
	assert.equal(
		context.location.href,
		'https://shop.test/cart/checkout?utm_source=ig',
	);
});

test('adding to cart fires fbq, gtag, and lsAnalytics events', async () => {
	const { context, components } = load_starter();
	const calls = { fbq: [], gtag: [], ls: [], events: [] };
	context.fbq = (...args) => calls.fbq.push(args);
	context.gtag = (...args) => calls.gtag.push(args);
	context.lsAnalytics = { track: (...args) => calls.ls.push(args) };
	context.setTimeout = () => {};
	context.CustomEvent = class {
		constructor(name, init) {
			this.name = name;
			this.detail = init?.detail;
		}
	};
	context.dispatchEvent = (event) => calls.events.push(event);
	context.commera = {
		product: { select_variant: (p) => p.variants[0] },
		cart: { add_lines: async () => ({}) },
	};
	context.Alpine.store = () => ({ quantity_of: () => 0 });

	const form = components.product_form({
		id: 'PROD-1',
		currency: 'SAR',
		price: 120,
		options: [],
		variants: [
			{ id: 'SKU-1', price: 120, available: true, quantity_available: 5 },
		],
		variant_id: 'SKU-1',
		in_wishlist: false,
		is_guest: true,
	});
	form.qty = 2;

	await form.add_to_cart();

	assert.deepEqual(structuredClone(calls.fbq), [
		[
			'track',
			'AddToCart',
			{
				content_ids: ['SKU-1'],
				content_type: 'product',
				value: 240,
				currency: 'SAR',
			},
		],
	]);
	assert.deepEqual(structuredClone(calls.gtag), [
		[
			'event',
			'add_to_cart',
			{
				currency: 'SAR',
				value: 240,
				items: [{ item_id: 'SKU-1', price: 120, quantity: 2 }],
			},
		],
	]);
	assert.deepEqual(structuredClone(calls.ls), [
		[
			'add_to_cart',
			{ item_code: 'SKU-1', qty: 2, value: 240, currency: 'SAR' },
		],
	]);
});

test('requesting a return includes per-item comments trimmed', async () => {
	const { context, components } = load_starter();
	const submitted = [];
	context.commera = {
		orders: {
			request_return: async (name, items) => {
				submitted.push({ name, items });
				return { pending_items: ['SKU-1'], returned_items: [] };
			},
		},
	};
	const detail = components.order_detail({
		name: 'SO-001',
		currency: 'INR',
		returnable_items: [{ item_code: 'SKU-1', max_qty: 2, rate: 500 }],
	});
	detail.$nextTick = (fn) => fn();
	detail.init();
	detail.selected = ['SKU-1'];
	detail.reasons['SKU-1'] = 'Too small';
	detail.comments['SKU-1'] = '  Sleeves were tight  ';

	await detail.request_return();

	assert.deepEqual(structuredClone(submitted), [
		{
			name: 'SO-001',
			items: [
				{
					item_code: 'SKU-1',
					qty: 2,
					reason: 'Too small',
					comment: 'Sleeves were tight',
				},
			],
		},
	]);
	assert.equal(detail.just_submitted_return, true);
});

test('order_detail tracks unit counts, inline error fallbacks, escape guards, and package returnability', async () => {
	const { context, components } = load_starter();
	context.commera = {
		orders: {
			request_return: async () => {
				throw new Error('');
			},
		},
	};
	const detail = components.order_detail({
		name: 'SO-002',
		currency: 'INR',
		returnable_items: [
			{ item_code: 'SKU-1', max_qty: 2, rate: 500, refund_per_unit: 450 },
			{ item_code: 'SKU-2', max_qty: 1, rate: 300, refund_per_unit: 300 },
		],
		labels: {
			one_unit: '1 unit',
			many_units: '{0} units',
			return_error_fallback: 'Try again later.',
		},
	});
	detail.$nextTick = (fn) => fn();
	detail.$refs = {};
	detail.init();
	detail.show_return = true;
	detail.selected = ['SKU-1'];

	assert.equal(detail.selected_unit_count, 2);
	assert.equal(detail.selected_count_label, '2 units');
	assert.equal(detail.item_refund_amount(detail.returnable_items[0]), 900);
	assert.equal(detail.is_package_fully_returnable(['SKU-1', 'SKU-2']), true);
	assert.equal(detail.is_package_fully_returnable(['SKU-1', 'SKU-3']), false);

	detail.handle_escape({ target: { tagName: 'INPUT', type: 'text' } });
	assert.equal(detail.show_return, true);
	detail.handle_escape({ target: { tagName: 'SELECT' } });
	assert.equal(detail.show_return, true);
	detail.handle_escape({ target: { tagName: 'INPUT', type: 'checkbox' } });
	assert.equal(detail.show_return, false);

	detail.show_return = true;
	await detail.request_return();
	assert.equal(detail.return_error, 'Try again later.');
	assert.equal(detail.error, '');
	assert.equal(detail.busy, false);
});

test('the option picker falls through to an available variant and names it in the URL', () => {
	const { context, components } = load_starter();
	context.URL = URL;
	context.location = {
		href: 'https://shop.test/en/products/shirt-blue?size=S',
	};
	context.history = {
		state: null,
		replaceState(_state, _title, url) {
			context.location.href = String(url);
		},
	};
	context.commera = { product: product_sdk };
	const make_variant = (size, material, available) => ({
		id: `SHIRT-${size}-${material}`,
		options: [
			{ name: 'Size', value: size },
			{ name: 'Material', value: material },
		],
		available,
	});
	const form = components.product_form({
		options: [
			{ name: 'Colour', values: [{ name: 'Blue', handle: 'shirt-blue' }] },
			{
				name: 'Size',
				values: [
					{ name: 'S', value: 'S' },
					{ name: 'M', value: 'M' },
				],
			},
			{
				name: 'Material',
				values: [
					{ name: 'Cotton', value: 'Cotton' },
					{ name: 'Linen', value: 'Linen' },
				],
			},
		],
		variants: [
			make_variant('S', 'Cotton', true),
			make_variant('S', 'Linen', false),
			make_variant('M', 'Linen', true),
		],
		variant_id: 'SHIRT-S-Cotton',
	});

	assert.equal(form.variant.id, 'SHIRT-S-Cotton');
	assert.equal(form.get_selected_name(1), 'Cotton');
	assert.equal(form.is_available(1, 1), false);
	assert.equal(form.is_available(0, 1), true);

	form.select_option(0, 1);

	assert.equal(form.variant.id, 'SHIRT-M-Linen');
	assert.ok(form.is_selected(1, 1));
	assert.equal(
		context.location.href,
		'https://shop.test/en/products/shirt-blue?variant=SHIRT-M-Linen',
	);
});

test('a search result reads "From" only when its price varies', () => {
	const { components, context } = load_starter();
	context.commera = { format: { money: (amount) => `$&${amount}` } };
	const { money } = components.typeahead();
	assert.equal(money({ price: 5, price_varies: true }, 'From {0}'), 'From $&5');
	assert.equal(money({ price: 5, price_varies: false }, 'From {0}'), '$&5');
	assert.equal(money({ price: 5, price_varies: true }), '$&5');
	assert.equal(money({ price: null, price_varies: false }, 'From {0}'), '');
});
