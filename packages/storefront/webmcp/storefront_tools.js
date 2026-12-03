import * as cart from '../cart.js';
import * as collections from '../collections.js';
import { url } from '../localization.js';
import * as products from '../products.js';
import { StorefrontError } from '../request.js';
import * as search from '../search.js';
import {
	NO_INPUT,
	READS_STORE_DATA,
	RETURNS_STORE_DATA,
	navigate,
	read_only_tool,
} from './shared.js';

const HANDLE_INPUT = read_only_tool('get_product').inputSchema;

export const storefront_tools = [
	{
		...read_only_tool('search_catalog'),
		async run({ query, limit }) {
			const results = await search.get_typeahead(query, limit);
			return {
				...results,
				products: results.products.map(add_product_url),
				search_url: url(`/products?${new URLSearchParams({ search: query })}`),
			};
		},
	},
	{
		...read_only_tool('browse_store'),
		async run({ collection, min_price, max_price, page }) {
			if (!collection) {
				const list = await collections.get_list();
				return { collections: list.map(add_collection_url) };
			}
			const result = await products.get_list({
				collection,
				min_price,
				max_price,
				page,
			});
			return { ...result, products: result.products.map(add_product_url) };
		},
	},
	{
		...read_only_tool('get_product'),
		async run({ handle }) {
			return add_product_url(await products.get(handle));
		},
	},
	{
		name: 'show_product',
		description: "Open a product's page in the shopper's tab.",
		inputSchema: HANDLE_INPUT,
		annotations: {},
		async run({ handle }) {
			return navigate(get_product_url(handle));
		},
	},
	{
		name: 'get_cart',
		description:
			"Get the shopper's cart: lines, quantities, discounts and totals. The cart is null when the shopper has no cart yet; a cart can also exist with no lines. Pass its revision to update_cart.",
		inputSchema: NO_INPUT,
		annotations: READS_STORE_DATA,
		async run() {
			return { cart: await cart.get() };
		},
	},
	{
		name: 'update_cart',
		description:
			'Set the cart to exactly these lines. Give a line_id to keep or change an existing line, or an item_code (a variant id) to add a new one. Existing lines left out are removed. If the cart changed since you read it, nothing changes and you get the current cart back.',
		inputSchema: {
			type: 'object',
			properties: {
				revision: {
					type: ['integer', 'null'],
					description:
						'The revision of the cart from get_cart. Send null only when get_cart returned a null cart, not for a cart with no lines.',
				},
				lines: {
					type: 'array',
					items: {
						type: 'object',
						properties: {
							line_id: { type: 'string' },
							item_code: { type: 'string' },
							qty: {
								type: 'integer',
								minimum: 0,
								description:
									'0 removes a kept line; a new line needs 1 or more.',
							},
						},
						required: ['qty'],
					},
				},
			},
			required: ['revision', 'lines'],
		},
		annotations: RETURNS_STORE_DATA,
		run: set_cart_lines,
	},
	{
		name: 'clear_cart',
		description: 'Remove every line from the cart.',
		inputSchema: NO_INPUT,
		annotations: RETURNS_STORE_DATA,
		async run() {
			const current = await cart.get();
			if (!current?.lines.length) {
				return { cart: current };
			}
			return {
				cart: await cart.remove_lines(
					current.lines.map((line) => line.line_id),
				),
			};
		},
	},
	{
		name: 'proceed_to_checkout',
		description: 'Take the shopper to checkout with the current cart.',
		inputSchema: NO_INPUT,
		annotations: {},
		async run() {
			const current = await cart.get();
			if (!current?.lines.length) {
				throw new StorefrontError('The cart is empty.');
			}
			await cart.go_to_checkout();
			return { navigating: true };
		},
	},
];

async function set_cart_lines({ revision, lines }) {
	try {
		return { cart: await cart.set_lines(lines, revision), changed: true };
	} catch (error) {
		if (error.exc_type !== 'CartChangedError') {
			throw error;
		}
		return { cart: await cart.get(), changed: false, message: error.message };
	}
}

function get_product_url(handle) {
	return url(`/products/${encodeURIComponent(handle)}`);
}

function add_product_url(product) {
	return { ...product, url: get_product_url(product.handle) };
}

function add_collection_url(collection) {
	const query = new URLSearchParams({ category: collection.handle });
	return { ...collection, url: url(`/products?${query}`) };
}
