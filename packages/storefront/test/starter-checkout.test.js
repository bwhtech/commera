import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import vm from 'node:vm';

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

function make_page(storage = make_storage(), commera = {}) {
	// The script resets its busy state on a back/forward restore, so the page needs `pageshow` too.
	const context = {
		commera,
		addEventListener(name, callback) {
			context.events[name] = callback;
		},
		events: {},
		document: { addEventListener() {} },
		sessionStorage: storage,
		location: {
			assign(url) {
				context.opened = url;
			},
		},
	};
	vm.createContext(context);
	vm.runInContext(readFileSync(STARTER_SCRIPT, 'utf8'), context);
	return context;
}

const market_switches = {
	countries: { 'United Arab Emirates': 'gulf' },
	markets: {
		gulf: {
			url: '/en-ae/cart/checkout',
			prompt: '{0} is in the Gulf market. Switch to shop in AED?',
		},
	},
};

const phone_countries = [
	{ name: 'India', title: 'India', code: 'in', isd: '+91' },
	{ name: 'United Kingdom', title: 'United Kingdom', code: 'gb', isd: '+44' },
	{ name: 'United States', title: 'United States', code: 'us', isd: '+1' },
];

function make_checkout_form(page = make_page()) {
	return page.checkout({
		saved_addresses: ['ADDR-GULF'],
		saved_countries: { 'ADDR-GULF': 'United Arab Emirates' },
		country: 'India',
		is_guest: false,
		pickup_titles: {},
		market_switches,
		phone_countries,
		default_address_format: {
			states: [],
			state_label: 'State',
			postcode_label: 'Postcode',
		},
	});
}

function pick_country(form, kind, country) {
	form.forms[kind].country = country;
	form.choose_country(kind, {
		target: { value: country, selectedOptions: [{ text: country }] },
	});
}

const address = {
	name: 'ADDR-1',
	address_line1: '1 MG Road',
	city: 'Pune',
	country: 'India',
};

test('the Starter checkout follows a change between pickup and delivery', () => {
	const form = make_checkout_form();

	form.state = { is_store_pickup: true, store: 'Store - CO' };
	form.restore_state();
	assert.equal(form.delivery_method, 'pickup');
	assert.equal(form.pickup_location, 'Store - CO');

	form.state = {
		is_store_pickup: false,
		shipping_address: address,
		billing_address: address,
	};
	form.restore_state();
	assert.equal(form.delivery_method, 'ship');
	assert.equal(form.forms.shipping.address_line1, '1 MG Road');
	assert.equal(form.editing_address, false);
});

test('the Starter checkout shows its skeleton only while a cart with lines loads', () => {
	const form = make_checkout_form();
	const cart = { status: 'loading', count: 0 };
	form.$store = { cart };
	assert.equal(form.is_loading, true);

	Object.assign(cart, { status: 'ready', count: 2 });
	assert.equal(form.is_loading, true);

	form.ready = true;
	assert.equal(form.is_loading, false);

	form.ready = false;
	cart.count = 0;
	assert.equal(form.is_loading, false, 'an empty cart shows its empty state');

	Object.assign(cart, { status: 'failed', count: 2 });
	assert.equal(form.is_loading, false, 'a failed cart shows its retry state');

	cart.status = 'loading';
	form.sign_in_required = true;
	assert.equal(
		form.is_loading,
		false,
		'a guest without access is asked to sign in',
	);
});

test('the Starter checkout offers a switch for a country of another market', () => {
	const form = make_checkout_form();
	form.choices.shipping = 'new';

	pick_country(form, 'shipping', 'India');
	assert.equal(
		form.market_offer,
		null,
		'a country of the market is just picked',
	);

	pick_country(form, 'shipping', 'United Arab Emirates');
	assert.equal(
		form.market_offer.prompt,
		'United Arab Emirates is in the Gulf market. Switch to shop in AED?',
	);

	form.decline_market();
	assert.equal(form.market_offer, null);
	assert.equal(
		form.forms.shipping.country,
		'India',
		'not now puts the country back',
	);
});

test('the Starter checkout offers a switch for a saved address in another market', async () => {
	const form = make_checkout_form();
	assert.equal(form.choices.shipping, 'ADDR-GULF');

	await form.save_address();

	assert.match(form.market_offer.prompt, /Switch to shop in AED/);
	assert.equal(form.busy, false, 'nothing is saved before the shopper answers');
});

test('a market switch opens the new market and keeps the address', () => {
	const page = make_page();
	const form = make_checkout_form(page);
	form.choices.shipping = 'new';
	form.forms.shipping.address_line1 = '1 Marina Walk';
	pick_country(form, 'shipping', 'United Arab Emirates');

	form.accept_market_switch();
	assert.equal(page.opened, '/en-ae/cart/checkout');

	page.location.pathname = page.opened;
	const next = make_checkout_form(page);
	next.state = {
		is_store_pickup: false,
		shipping_address: address,
		billing_address: address,
	};
	next.restore_state();
	next.restore_market_draft();
	assert.equal(next.editing_address, true);
	assert.equal(next.choices.shipping, 'new');
	assert.equal(next.forms.shipping.address_line1, '1 Marina Walk');
	assert.equal(next.forms.shipping.country, 'United Arab Emirates');

	const later = make_checkout_form(page);
	later.restore_market_draft();
	assert.equal(
		later.forms.shipping.address_line1,
		'',
		'the draft is used once',
	);
});

test('an allowed country clears a stale market offer', () => {
	const form = make_checkout_form();
	pick_country(form, 'shipping', 'United Arab Emirates');
	pick_country(form, 'shipping', 'India');
	assert.equal(form.market_offer, null);
});

test('declining a saved address switches to a new allowed address', async () => {
	const form = make_checkout_form();
	await form.save_address();
	form.decline_market();
	assert.equal(form.choices.shipping, 'new');
	assert.equal(form.forms.shipping.country, 'India');
	assert.equal(form.offer_address_market(), false);
});

for (const reason of ['destination', 'scope', 'expired', 'auth']) {
	test(`a market draft is discarded after ${reason} changes`, () => {
		const page = make_page();
		const form = make_checkout_form(page);
		pick_country(form, 'shipping', 'United Arab Emirates');
		form.accept_market_switch();
		page.location.pathname = page.opened;
		if (reason === 'destination') page.location.pathname = '/elsewhere';
		if (reason === 'auth') page.events['commera:auth-changed']();
		if (reason === 'expired') {
			const saved = JSON.parse(
				page.sessionStorage.getItem('commera:market-switch-draft'),
			);
			saved.expires = 0;
			page.sessionStorage.setItem(
				'commera:market-switch-draft',
				JSON.stringify(saved),
			);
		}
		const next = make_checkout_form(page);
		if (reason === 'scope')
			next.switches = { ...market_switches, draft_scope: 'other' };
		next.restore_market_draft();
		assert.equal(next.forms.shipping.country, 'India');
	});
}

test('changing a saved address clears the old offer', () => {
	const form = make_checkout_form();
	assert.equal(form.offer_address_market(), true);
	form.choices.shipping = 'new';
	assert.equal(form.offer_address_market(), false);
	assert.equal(form.market_offer, null);
});

for (const field of ['billing_same', 'delivery_method']) {
	test(`changing ${field} clears an inactive billing market offer`, async () => {
		const page = make_page();
		page.commera = { checkout: { get: async () => null } };
		const form = make_checkout_form(page);
		const watchers = {};
		form.$watch = (name, callback) => {
			watchers[name] = callback;
		};
		form.$store = { cart: { status: 'loading' } };
		await form.init();
		form.choices.shipping = 'new';
		form.choices.billing = 'new';
		form.billing_same = false;
		pick_country(form, 'billing', 'United Arab Emirates');
		assert.ok(form.market_offer);

		form[field] = field === 'billing_same' ? true : 'pickup';
		watchers[field]();
		assert.equal(form.market_offer, null);
		form.accept_market_switch();
		assert.equal(page.opened, undefined);
		assert.equal(form.busy, false);
	});

	test(`acceptance rechecks ${field} before switching markets`, () => {
		const page = make_page();
		const form = make_checkout_form(page);
		form.choices.shipping = 'new';
		form.choices.billing = 'new';
		form.billing_same = false;
		pick_country(form, 'billing', 'United Arab Emirates');
		form[field] = field === 'billing_same' ? true : 'pickup';

		form.accept_market_switch();
		assert.equal(form.market_offer, null);
		assert.equal(page.opened, undefined);
		assert.equal(form.busy, false);
	});
}

test('Starter refreshes methods and clears a stale selection after saving an address', async () => {
	const form = make_checkout_form(
		make_page(undefined, {
			checkout: {
				set_addresses: async () => ({ currency: 'AED' }),
				list_shipping_options: async () => ({
					options: [],
					reason: 'standard',
				}),
				list_payment_methods: async () => [
					{ id: 'Market gateway', title: 'Market gateway' },
					{ id: 'Other gateway', title: 'Other gateway' },
				],
			},
		}),
	);
	// A new address in the cart's market, so no market switch is offered.
	form.choices.shipping = 'new';
	form.forms.shipping.country = 'India';
	form.payment_methods = [{ id: 'Store gateway' }];
	form.payment_method = 'Store gateway';
	await form.save_address();
	assert.equal(form.error, '');
	assert.equal(form.editing_address, false);
	assert.equal(form.state.currency, 'AED');
	assert.equal(form.payment_methods[0].id, 'Market gateway');
	assert.equal(form.payment_method, '');
});

test('the delivery recap translates the country without changing the stored value', () => {
	const form = make_checkout_form();
	form.config.country_titles = { India: 'الهند' };
	form.state = { shipping_address: { city: 'Kochi', country: 'India' } };
	assert.equal(form.address_recap, 'Kochi, الهند');
	assert.equal(form.state.shipping_address.country, 'India');
	form.state.shipping_address.country = 'Unknown country';
	assert.equal(form.address_recap, 'Kochi, Unknown country');
});

test('Starter uses the rounded server COD total', () => {
	const form = make_checkout_form();
	form.state = {
		summary: { total: 710, cash_on_delivery: { total: 715, cod_charge: 5.25 } },
	};
	form.payment_methods = [{ id: 'cod', is_cash_on_delivery: true }];
	form.payment_method = 'cod';
	form.$store = { cart: { cart: { total: 700 } } };
	assert.equal(form.total, 715);
});

test('the GST total counts before an address and gives way to the saved tax after', () => {
	const form = make_checkout_form();
	const estimated_tax = { label: 'GST', total: 180 };
	form.$store = { cart: { cart: { total: 1000, estimated_tax } } };
	assert.equal(form.estimated_tax, estimated_tax);
	assert.equal(form.total, 1180);

	const added = { label: 'GST', total: 180, lines: [] };
	form.state = {
		shipping_address: address,
		summary: { total: 1180, tax_summary: { added } },
	};
	form.editing_address = false;
	assert.equal(form.estimated_tax, null);
	assert.equal(form.total, 1180);

	form.state = { is_store_pickup: true, summary: { total: 1000 } };
	assert.equal(form.estimated_tax, null);
});

test('a new country clears the state and moves the dial code until one is picked', async () => {
	const form = make_checkout_form();
	Object.assign(form, { $nextTick: async () => {}, $refs: {} });
	form.forms.shipping.state = 'Karnataka';

	pick_country(form, 'shipping', 'United States');

	assert.equal(form.forms.shipping.state, '');
	assert.equal(form.phone_isd('shipping'), '+1');
	await form.pick_phone_country('shipping', phone_countries[1]);
	pick_country(form, 'shipping', 'India');
	assert.equal(form.phone_isd('shipping'), '+44');
});

test('a typed phone is sent as the dial code and its digits', () => {
	const form = make_checkout_form();
	form.choices.shipping = 'new';
	form.forms.shipping.phone = '098765-43210';

	assert.equal(form.address_input('shipping').phone, '+91 9876543210');
	form.forms.shipping.phone = '+44 7400 123456';
	assert.equal(form.address_input('shipping').phone, '+44 7400 123456');
});

test('a saved phone is split back into its dial code and number', () => {
	const form = make_checkout_form();

	form.restore_address('shipping', { ...address, phone: '+44 7400123456' });

	assert.equal(form.phone_isd('shipping'), '+44');
	assert.equal(form.forms.shipping.phone, '7400123456');
	assert.equal(form.phones.shipping.picked, true);
});

test('URL prefill fills empty guest email and shipping fields without clobbering saved state', async () => {
	const format_calls = [];
	const page = make_page(undefined, {
		checkout: { get: async () => null },
		shop: {
			get_address_format: async (country) => {
				format_calls.push(country);
				return { states: [], state_label: 'State', postcode_label: 'ZIP' };
			},
		},
	});
	const prefill = {
		email: 'shopper@example.com',
		first_name: 'Amina',
		last_name: 'Noor',
		address_line1: '10 Corniche Rd',
		address_line2: 'Apt 4',
		city: 'New York',
		state: 'NY',
		pincode: '10001',
		country: 'United States',
	};
	const guest_form = page.checkout({
		saved_addresses: [],
		saved_countries: {},
		country: 'India',
		is_guest: true,
		pickup_titles: {},
		market_switches,
		phone_countries,
		prefill,
		default_address_format: {
			states: [],
			state_label: 'State',
			postcode_label: 'Postcode',
		},
	});
	guest_form.$watch = () => {};
	guest_form.$store = { cart: { status: 'loading' } };
	await guest_form.init();

	assert.equal(guest_form.email, 'shopper@example.com');
	assert.equal(guest_form.forms.shipping.first_name, 'Amina');
	assert.equal(guest_form.forms.shipping.address_line1, '10 Corniche Rd');
	assert.equal(guest_form.forms.shipping.address_line2, 'Apt 4');
	assert.equal(guest_form.forms.shipping.pincode, '10001');
	assert.equal(guest_form.forms.shipping.country, 'United States');
	assert.equal(guest_form.phone_isd('shipping'), '+1');
	assert.ok(format_calls.includes('United States'));

	// Signed-in shopper with a saved address keeps their saved address choice.
	const saved_form = page.checkout({
		saved_addresses: ['ADDR-1'],
		saved_countries: { 'ADDR-1': 'India' },
		country: 'India',
		is_guest: false,
		email: 'signedin@example.com',
		pickup_titles: {},
		market_switches,
		phone_countries,
		prefill,
		default_address_format: {
			states: [],
			state_label: 'State',
			postcode_label: 'Postcode',
		},
	});
	saved_form.$watch = () => {};
	saved_form.$store = { cart: { status: 'loading' } };
	await saved_form.init();
	assert.equal(saved_form.choices.shipping, 'ADDR-1');
	assert.equal(saved_form.forms.shipping.address_line1, '');
	assert.equal(saved_form.email, 'signedin@example.com');
});

test('URL prefill does not clobber a market-switch draft', async () => {
	const page = make_page();
	page.commera = {
		checkout: { get: async () => null },
		shop: {
			get_address_format: async () => ({
				states: [],
				state_label: 'State',
				postcode_label: 'Postcode',
			}),
		},
	};
	const first = make_checkout_form(page);
	first.choices.shipping = 'new';
	first.forms.shipping.address_line1 = '1 Marina Walk';
	pick_country(first, 'shipping', 'United Arab Emirates');
	first.accept_market_switch();

	page.location.pathname = page.opened;
	const next = page.checkout({
		saved_addresses: [],
		saved_countries: {},
		country: 'India',
		is_guest: true,
		pickup_titles: {},
		market_switches,
		phone_countries,
		prefill: { address_line1: 'Should Not Overwrite', city: 'Other' },
		default_address_format: {
			states: [],
			state_label: 'State',
			postcode_label: 'Postcode',
		},
	});
	next.$watch = () => {};
	next.$store = { cart: { status: 'loading' } };
	await next.init();

	assert.equal(next.forms.shipping.address_line1, '1 Marina Walk');
	assert.equal(next.forms.shipping.city, '');
});

test('M-Pesa asks for the phone to charge, starting from the billing phone', async () => {
	const started = [];
	const page = make_page(undefined, {
		checkout: {
			start_payment: async (args) => {
				started.push(args);
				return {
					redirect_url: '/en/account/orders/confirmation?reference_id=PR-1',
				};
			},
		},
	});
	const form = make_checkout_form(page);
	form.state = {
		billing_address: { phone: '+254 708374149' },
		version: 'reviewed-address',
		summary: { total: 901 },
	};
	form.payment_methods = [
		{ id: 'Stripe', collects_phone: false },
		{ id: 'M-Pesa', collects_phone: true },
	];
	form.payment_method = 'Stripe';
	form.prefill_payment_phone();
	assert.equal(form.collects_phone, false);
	assert.equal(form.payment_phone, '');

	form.payment_method = 'M-Pesa';
	form.prefill_payment_phone();
	assert.equal(form.collects_phone, true);
	assert.equal(form.payment_phone, '0708374149');

	form.payment_phone = '  ';
	assert.equal(form.is_payment_phone_missing, true);
	form.payment_phone = '0712 345 678 ';
	assert.equal(form.is_payment_phone_missing, false);

	await form.pay();
	assert.equal(started[0].expected_version, 'reviewed-address');
	assert.equal(started[0].payment_method, 'M-Pesa');
	assert.equal(started[0].payment_phone, '0712 345 678');
	assert.equal(
		page.opened,
		'/en/account/orders/confirmation?reference_id=PR-1',
	);
});

test('a typed M-Pesa number is kept and a card payment sends no phone', async () => {
	const started = [];
	const form = make_checkout_form(
		make_page(undefined, {
			checkout: {
				start_payment: async (args) => {
					started.push(args);
					return { redirect_url: '/pay' };
				},
			},
		}),
	);
	form.state = {
		billing_address: { phone: '+254 708374149' },
		summary: { total: 50 },
	};
	form.payment_methods = [
		{ id: 'Stripe', collects_phone: false },
		{ id: 'M-Pesa', collects_phone: true },
	];
	form.payment_method = 'M-Pesa';
	form.payment_phone = '0799 000 111';
	form.prefill_payment_phone();
	assert.equal(form.payment_phone, '0799 000 111');

	form.payment_method = 'Stripe';
	assert.equal(form.is_payment_phone_missing, false);
	await form.pay();
	assert.equal(started[0].payment_phone, undefined);
});

function make_options_form({ options, methods, set_shipping_option }) {
	const chosen = [];
	const form = make_checkout_form(
		make_page(undefined, {
			checkout: {
				list_shipping_options: async () => ({ options, reason: null }),
				list_payment_methods: async () => methods,
				set_shipping_option:
					set_shipping_option ??
					(async (id) => {
						chosen.push(id);
						return { shipping_option: id };
					}),
			},
		}),
	);
	form.state = {};
	return { form, chosen };
}

test('the only delivery option and the only payment method are chosen for the shopper', async () => {
	const { form, chosen } = make_options_form({
		options: [{ id: 'Standard' }],
		methods: [{ id: 'Stripe' }],
	});
	await form.load_options();
	assert.deepEqual(chosen, ['Standard']);
	assert.equal(form.needs_shipping_option, false);
	assert.equal(form.payment_method, 'Stripe');

	await form.load_options();
	assert.deepEqual(chosen, ['Standard']);
});

test('with two choices the shopper picks', async () => {
	const { form, chosen } = make_options_form({
		options: [{ id: 'Standard' }, { id: 'Express' }],
		methods: [{ id: 'Stripe' }, { id: 'COD' }],
	});
	await form.load_options();
	assert.deepEqual(chosen, []);
	assert.equal(form.needs_shipping_option, true);
	assert.equal(form.payment_method, '');
});

test('a refused only delivery option stays unchosen without failing the address step', async () => {
	const { form } = make_options_form({
		options: [{ id: 'Standard' }],
		methods: [{ id: 'Stripe' }],
		set_shipping_option: async () => {
			throw new Error('Standard needs a phone number on the shipping address.');
		},
	});
	await form.load_options();
	assert.equal(form.needs_shipping_option, true);
});

test('the only pickup store is chosen, and two are not', () => {
	const page = make_page();
	const pickup = (pickup_titles) =>
		page.checkout({ saved_addresses: [], phone_countries, pickup_titles })
			.pickup_location;
	assert.equal(pickup({ 'Main - C': 'Main store' }), 'Main - C');
	assert.equal(pickup({ A: 'A', B: 'B' }), '');
});

test('zero due skips gateway discovery, drops a stale phone method and submits once', async () => {
	const started = [];
	const page = make_page(undefined, {
		checkout: {
			list_shipping_options: async () => ({ options: [] }),
			list_payment_methods: async () => assert.fail('payment lookup'),
			start_payment: async (args) => {
				started.push(args);
				return {
					redirect_url: '/account/orders/confirmation?reference_id=FREE',
				};
			},
		},
	});
	const form = make_checkout_form(page);
	form.editing_address = false;
	form.state = {
		billing_address: {},
		version: 'reviewed',
		summary: { total: 0 },
	};
	form.payment_methods = [{ id: 'M-Pesa', collects_phone: true }];
	form.payment_method = 'M-Pesa';
	form.payment_phone = '0712345678';
	assert.equal(form.collects_phone, false);
	await form.load_options();
	assert.equal(form.payment_method, '');
	assert.equal(form.needs_payment_method, false);
	assert.equal(form.is_payment_phone_missing, false);
	await Promise.all([form.pay(), form.pay()]);
	assert.equal(started.length, 1);
	assert.equal(started[0].payment_method, '');
	assert.equal(started[0].payment_phone, undefined);
	assert.equal(started[0].expected_total, 0);
	assert.equal(started[0].expected_version, 'reviewed');
	assert.equal(page.opened, '/account/orders/confirmation?reference_id=FREE');
});

test('the chosen delivery price decides whether payment is needed', async () => {
	const { form } = make_options_form({
		options: [{ id: 'pickup' }, { id: 'express' }],
		methods: [{ id: 'M-Pesa', collects_phone: true }],
		set_shipping_option: async (id) => ({
			shipping_option: id,
			summary: { total: id === 'express' ? 45 : 0 },
		}),
	});
	assert.equal(form.no_payment_due, false);
	form.state = { summary: { total: 0 } };
	await form.load_options();
	assert.equal(form.needs_shipping_option, true);
	await form.pay();
	assert.equal(form.busy, false);
	await form.choose_shipping_option('express');
	assert.equal(form.no_payment_due, false);
	assert.equal(form.payment_method, 'M-Pesa');
	assert.equal(form.is_payment_phone_missing, true);
	await form.choose_shipping_option('pickup');
	assert.equal(form.no_payment_due, true);
	assert.equal(form.payment_method, '');
	assert.equal(form.is_payment_phone_missing, false);
});

test('a stale cash selection cannot add a fee to a fully discounted cart', async () => {
	const form = make_checkout_form();
	form.state = {
		billing_address: {},
		summary: { total: 0, cash_on_delivery: { total: 15 } },
	};
	form.payment_methods = [{ id: 'COD', is_cash_on_delivery: true }];
	form.payment_method = 'COD';
	assert.equal(form.is_cash_on_delivery, false);
	assert.equal(form.total, 0);
	form.shipping_reason = 'unavailable';
	await form.pay();
	assert.equal(form.busy, false);
});

test('a free wholesale quote still needs its required PO and submits without payment', async () => {
	const started = [];
	let quote_form;
	const page = {
		commera: {
			t: (message) => message,
			wholesale: {
				start_quote_payment: async (args) => {
					started.push(args);
					return { order_url: '/confirmation' };
				},
			},
		},
		window: { location: {} },
		addEventListener() {},
		document: {
			addEventListener(name, callback) {
				if (name === 'alpine:init') callback();
			},
		},
		Alpine: {
			store() {},
			data(name, factory) {
				if (name === 'quote_review_pay') quote_form = factory;
			},
		},
	};
	vm.runInNewContext(readFileSync(STARTER_SCRIPT, 'utf8'), page);
	const form = quote_form({
		quote_name: 'QUOTE',
		grand_total: 0,
		no_payment_due: true,
		require_po: true,
		payment_methods: [],
	});
	form.$nextTick = () => {};
	await form.pay();
	assert.equal(form.field_error, 'po');
	assert.equal(started.length, 0);
	form.po_no = 'PO123';
	await form.pay();
	assert.equal(started.length, 1);
	assert.equal(started[0].payment_mode, '');
	assert.equal(started[0].expected_total, 0);
	assert.equal(page.window.location.href, '/confirmation');
});

const started_cart = {
	currency: 'INR',
	total: 250,
	lines: [
		{ item_code: 'SKU-1', qty: 2, rate: 100, selected: true, available: true },
		{ item_code: 'SKU-2', qty: 1, rate: 50, selected: true, available: true },
		{ item_code: 'SKU-3', qty: 1, rate: 70, selected: false, available: true },
		{ item_code: 'SKU-4', qty: 1, rate: 0, selected: true, available: false },
	],
};

async function start_checkout({
	page = make_page(),
	cart = { cart: started_cart, status: 'ready' },
	refresh = async () => null,
} = {}) {
	const calls = { fbq: [], gtag: [], capture: [] };
	page.fbq = (...args) => calls.fbq.push(args);
	page.gtag = (...args) => calls.gtag.push(args);
	page.lsAnalytics = { track: (...args) => calls.capture.push(args) };
	page.commera = {
		checkout: {
			refresh,
			list_shipping_options: async () => ({ options: [], reason: null }),
			list_payment_methods: async () => [],
		},
		shop: { get_address_format: async () => ({ states: [] }) },
	};
	const form = make_checkout_form(page);
	form.config.is_guest = true;
	const watchers = {};
	form.$watch = (name, callback) => {
		watchers[name] = callback;
	};
	form.$store = { cart };
	await form.init();
	return { form, watchers, calls };
}

test('opening the Starter checkout reports its start with the classic fields', async () => {
	const { calls } = await start_checkout();

	assert.deepEqual(structuredClone(calls), {
		fbq: [
			[
				'track',
				'InitiateCheckout',
				{
					content_ids: ['SKU-1', 'SKU-2'],
					content_type: 'product',
					num_items: 2,
					value: 250,
					currency: 'INR',
				},
			],
		],
		gtag: [
			[
				'event',
				'begin_checkout',
				{
					currency: 'INR',
					value: 250,
					items: [{ item_id: 'SKU-1' }, { item_id: 'SKU-2' }],
				},
			],
		],
		capture: [
			[
				'begin_checkout',
				{
					value: 250,
					currency: 'INR',
					qty: 2,
					items: [
						{ item_code: 'SKU-1', qty: 2, price: 100 },
						{ item_code: 'SKU-2', qty: 1, price: 50 },
					],
				},
			],
		],
	});
});

test('a checkout start waits for the cart and counts once per visit', async () => {
	const cart = { cart: null, status: 'loading' };
	const page = make_page();
	const { form, watchers, calls } = await start_checkout({
		page,
		cart,
		refresh: async () => ({
			currency: 'INR',
			summary: { total: 300 },
			billing_address: address,
			shipping_address: address,
		}),
	});
	assert.equal(calls.capture.length, 0);

	Object.assign(cart, { cart: started_cart, status: 'ready' });
	watchers['$store.cart.status']();
	assert.equal(calls.capture.length, 1);
	assert.equal(calls.capture[0][1].value, 300, 'the charged total is sent');

	watchers['$store.cart.status']();
	await form.refresh();
	await form.show_state(form.state);
	assert.equal(calls.capture.length, 1);
	assert.equal(calls.gtag.length, 1);
	assert.equal(calls.fbq.length, 1);

	form.choices.shipping = 'new';
	pick_country(form, 'shipping', 'United Arab Emirates');
	form.accept_market_switch();
	page.location.pathname = page.opened;
	const switched = await start_checkout({ page });
	assert.equal(switched.calls.capture.length, 0, 'a market switch is no visit');
});

test('an empty cart or a refused guest starts no checkout', async () => {
	const empty = await start_checkout({ cart: { cart: null, status: 'ready' } });
	assert.equal(empty.calls.capture.length, 0);

	const refused = await start_checkout({
		refresh: async () => {
			throw Object.assign(new Error('Sign in'), { status: 403 });
		},
	});
	assert.equal(refused.calls.capture.length, 0);
});

test('a store with tracking off can still open the Starter checkout', async () => {
	const form = make_checkout_form(
		make_page(undefined, { checkout: { refresh: async () => null } }),
	);
	form.$watch = () => {};
	form.$store = { cart: { cart: started_cart, status: 'ready' } };
	await form.init();
	assert.equal(form.ready, true);
});
