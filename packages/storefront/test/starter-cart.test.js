import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import vm from 'node:vm';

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
