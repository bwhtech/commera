import assert from 'node:assert/strict';
import { test } from 'node:test';
import { notify_when_in_stock, select_variant } from '../product.js';
import { add_fake_fetch } from './fake-fetch.js';

const small = { id: 'RUNNER-BLUE-S', title: 'S', size: 'S', available: true };
const medium = { id: 'RUNNER-BLUE-M', title: 'M', size: 'M', available: false };
const product = {
	options: [
		{
			name: 'Colour',
			values: [
				{ name: 'Blue', handle: 'runner-blue', selected: true },
				{ name: 'Red', handle: 'runner-red', selected: false },
			],
		},
		{
			name: 'Größe',
			values: [
				{ name: 'S', value: 'S' },
				{ name: 'M', value: 'M' },
			],
		},
	],
	variants: [small, medium],
};

test('select_variant matches the size option, whatever its translated name', () => {
	assert.equal(select_variant(product, { Colour: 'Blue', Größe: 'M' }), medium);
});

test('select_variant returns null until a size is chosen', () => {
	assert.equal(select_variant(product, { Colour: 'Blue' }), null);
	assert.equal(select_variant(product, { Größe: 'XL' }), null);
});

test('select_variant returns the only variant of a one-size product', () => {
	assert.equal(select_variant({ options: [], variants: [small] }), small);
});

test('select_variant tells apart sizes whose translated labels match', () => {
	const m = { id: 'RUNNER-BLUE-M', title: 'وسط', size: 'M', available: true };
	const medium = {
		id: 'RUNNER-BLUE-MEDIUM',
		title: 'وسط',
		size: 'Medium',
		available: true,
	};
	const arabic = {
		options: [
			{
				name: 'المقاس',
				values: [
					{ name: 'وسط', value: 'M' },
					{ name: 'وسط', value: 'Medium' },
				],
			},
		],
		variants: [m, medium],
	};
	assert.equal(select_variant(arabic, { المقاس: 'Medium' }), medium);
	assert.equal(select_variant(arabic, { المقاس: 'وسط' }), null);
});

test('notify_when_in_stock posts the variant id', async () => {
	const calls = add_fake_fetch();

	await notify_when_in_stock(medium.id);

	assert.equal(
		calls[0].url,
		'/api/v2/method/commera.api.storefront.products.notify_when_in_stock',
	);
	assert.equal(calls[0].options.method, 'POST');
	assert.deepEqual(calls[0].body, { item_code: 'RUNNER-BLUE-M' });
});
