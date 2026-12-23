import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import vm from 'node:vm';

const root = new URL('../../../commera/', import.meta.url);

test('theme API calls keep the default language and the market for every HTTP method', () => {
	const html = readFileSync(
		new URL('templates/includes/frappe-call-script.html', root),
		'utf8',
	);
	const helper = html
		.slice(
			html.indexOf('function with_page_localization'),
			html.indexOf('async function frappe_call'),
		)
		.replace('{{ call_localization.language.code | tojson }}', '"en"')
		.replace('{{ call_localization.country | tojson }}', '"ae"');
	const context = {
		URL,
		window: { location: { origin: 'https://shop.example' } },
	};
	vm.runInNewContext(helper, context);
	for (const method of ['POST', 'PUT']) {
		const [, body] = context.with_page_localization(
			'/api/address',
			{ address: {} },
			method,
		);
		assert.equal(body._lang, 'en');
		assert.equal(body._country, 'ae');
	}
	for (const method of ['GET', 'DELETE']) {
		const [url] = context.with_page_localization(
			'/api/cart?items=1',
			undefined,
			method,
		);
		const query = new URL(url, 'https://shop.example').searchParams;
		assert.equal(query.get('_country'), 'ae');
		assert.equal(query.get('_lang'), 'en');
		assert.equal(query.get('items'), '1');
	}
	const [, explicit] = context.with_page_localization(
		'/api/address',
		{ _country: 'SA', _lang: 'ar' },
		'POST',
	);
	assert.equal(explicit._country, 'SA');
	assert.equal(explicit._lang, 'ar');
});

test('legacy checkout keeps included tax in the payable total before and after address', () => {
	const html = readFileSync(
		new URL('templates/partials/checkout/body.html', root),
		'utf8',
	);
	const script = html
		.split('<script>')[1]
		.split('</script>')[0]
		.replace(/{{[\s\S]*?}}/g, '0');
	let form;
	vm.runInNewContext(script, {
		document: { addEventListener: (_event, callback) => callback() },
		Alpine: {
			data: (_name, factory) => {
				form = factory();
			},
			$persist: (value) => ({ as: () => value }),
		},
	});
	form.charge_summary = { total: 700, shipping: 0, cod_charge: 0 };
	form.delivery_charge = 0;
	form.calculate_checkout_total();
	assert.equal(form.checkout_total, 700);
	form.billing_address_filled = true;
	form.charge_summary = { total: 710, shipping: 10, cod_charge: 0 };
	form.delivery_charge = 10;
	form.calculate_checkout_total();
	assert.equal(form.checkout_total, 710);
});

test('legacy checkout uses the rounded server COD total', () => {
	const html = readFileSync(
		new URL('templates/partials/checkout/body.html', root),
		'utf8',
	);
	const body = html.match(
		/calculate_checkout_total\(\) \{([\s\S]*?)\n {12}\},/,
	)[1];
	const calculate = new Function('COD_PAYMENT_MODE', body);
	const state = {
		payment_mode: 'COD',
		charge_summary: { total: 710, cash_on_delivery: { total: 715 } },
	};
	calculate.call(state, 'COD');
	assert.equal(state.checkout_total, 715);
	state.payment_mode = 'gateway';
	calculate.call(state, 'COD');
	assert.equal(state.checkout_total, 710);
});

test('legacy checkout submits a zero balance without a gateway or a stored COD fee', async () => {
	const script = readFileSync(
		new URL('templates/partials/checkout/body.html', root),
		'utf8',
	)
		.split('<script>')[1]
		.split('</script>')[0]
		.replace('{{ payment_gateways | tojson }}', '[]')
		.replace(/{{[\s\S]*?}}/g, '0');
	const calls = [];
	let form;
	vm.runInNewContext(script, {
		document: { addEventListener: (_event, callback) => callback() },
		Alpine: {
			data: (_name, factory) => {
				form = factory();
			},
			$persist: () => ({ as: () => 'COD' }),
		},
		window: { location: {} },
		frappe_call: async (_url, body) => {
			calls.push(body);
			return { data: { order_url: '/confirmation' } };
		},
	});
	form.charge_summary = { total: 0, cash_on_delivery: { total: 15 } };
	form.calculate_checkout_total();
	await form.pay();
	assert.equal(calls.length, 1);
	assert.equal(calls[0].expected_total, 0);
	assert.equal(calls[0].payment_mode, '');
});
