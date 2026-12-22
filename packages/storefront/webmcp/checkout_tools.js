import * as checkout from '../checkout.js';
import { money_direction, money_text } from '../format.js';
import { url } from '../localization.js';
import { StorefrontError } from '../request.js';
import { load_translations, t } from '../translate.js';
import { ask_buyer } from './confirm.js';
import {
	NO_INPUT,
	READS_STORE_DATA,
	RETURNS_STORE_DATA,
	navigate,
} from './shared.js';

const ADDRESS_INPUT = {
	anyOf: [
		{ type: 'string', description: 'The name of a saved address.' },
		{
			type: 'object',
			properties: {
				first_name: { type: 'string' },
				last_name: { type: 'string' },
				address_line1: { type: 'string' },
				address_line2: { type: 'string' },
				city: { type: 'string' },
				state: { type: 'string' },
				pincode: { type: 'string' },
				country: { type: 'string' },
				phone: { type: 'string' },
			},
			required: ['first_name', 'address_line1', 'city', 'pincode', 'country'],
		},
	],
};

export const checkout_tools = [
	{
		name: 'get_checkout',
		description:
			'Get the checkout and its choices: email, addresses, store pickup, shipping option, the charge summary with taxes and total, and the shipping options, pickup locations and payment methods to choose from. The checkout is null until the shopper saves contact and delivery details.',
		inputSchema: NO_INPUT,
		annotations: READS_STORE_DATA,
		async run() {
			return get_checkout_view(await checkout.get());
		},
	},
	{
		name: 'update_checkout',
		description:
			'Set how the order is delivered. Send a shipping_address (and a billing_address if it differs) or a pickup_location id. Then, or later, send a shipping_option id from get_checkout. Guests must send an email with the address or pickup location.',
		inputSchema: {
			type: 'object',
			properties: {
				email: { type: 'string' },
				shipping_address: ADDRESS_INPUT,
				billing_address: ADDRESS_INPUT,
				pickup_location: { type: 'string' },
				shipping_option: { type: 'string' },
			},
		},
		annotations: RETURNS_STORE_DATA,
		run: update_checkout,
	},
	{
		name: 'complete_checkout',
		description:
			'Place the order with the current checkout. The buyer first sees the items, delivery, payment method and total in a dialog and must confirm. If the checkout changes before payment starts, nothing happens. Cash on delivery places the order; other methods open the payment page, where the buyer pays.',
		inputSchema: {
			type: 'object',
			properties: {
				payment_method: {
					type: 'string',
					description:
						'A payment method id from get_checkout. Omit it when the checkout total is zero.',
				},
				payment_phone: {
					type: 'string',
					description:
						'The phone number to charge, for a payment method with collects_phone (M-Pesa). Without it, the billing phone is charged.',
				},
			},
		},
		annotations: { consequentialHint: true },
		run: complete_checkout,
	},
	{
		name: 'navigate_to_storefront',
		description: 'Leave checkout and return to the cart page.',
		inputSchema: NO_INPUT,
		annotations: {},
		async run() {
			return navigate(url('/cart'));
		},
	},
];

async function get_checkout_view(state) {
	const [shipping, pickup_locations, payment_methods] = await Promise.all([
		state?.is_store_pickup
			? { options: [], reason: 'store_pickup' }
			: checkout.list_shipping_options(),
		checkout.list_pickup_locations(),
		state?.summary?.total === 0 ? [] : checkout.list_payment_methods(),
	]);
	return {
		checkout: state,
		shipping_options: shipping.options,
		shipping_options_reason: shipping.reason ?? null,
		pickup_locations,
		payment_methods,
	};
}

async function update_checkout(input) {
	let state = await save_delivery(input);
	if (state) {
		show_checkout(state);
	}
	if (input.shipping_option) {
		state = await save_shipping_option(input.shipping_option, Boolean(state));
	}
	if (!state) {
		throw new StorefrontError(
			'Send a shipping address, a pickup location or a shipping option.',
		);
	}
	return get_checkout_view(state);
}

async function save_shipping_option(option_id, has_saved_delivery) {
	try {
		const state = await checkout.set_shipping_option(option_id);
		show_checkout(state);
		return state;
	} catch (error) {
		if (!(has_saved_delivery && error instanceof StorefrontError)) {
			throw error;
		}
		throw new StorefrontError(
			`Saved the delivery details, but not the shipping option: ${error.message}`,
			{ status: error.status, exc_type: error.exc_type, cause: error },
		);
	}
}

// Each saved step shows on the checkout page at once, even when a later step fails.
function show_checkout(state) {
	globalThis.dispatchEvent(
		new CustomEvent('commera:checkout-updated', { detail: state }),
	);
}

async function save_delivery({
	email,
	shipping_address,
	billing_address,
	pickup_location,
}) {
	if (pickup_location && (shipping_address || billing_address)) {
		throw new StorefrontError(
			'Send an address or a pickup location, not both.',
		);
	}
	if (pickup_location) {
		return checkout.set_store_pickup({ warehouse: pickup_location, email });
	}
	if (shipping_address) {
		return checkout.set_addresses({
			billing_address: billing_address ?? shipping_address,
			shipping_address: billing_address ? shipping_address : undefined,
			email,
		});
	}
	if (billing_address || email) {
		throw new StorefrontError(
			'Send a billing address or email together with a shipping address.',
		);
	}
	return null;
}

let checkout_pending = false;

async function complete_checkout(input, options) {
	if (checkout_pending) {
		throw new StorefrontError(
			'An order is already awaiting confirmation or payment.',
		);
	}
	checkout_pending = true;
	try {
		return await review_and_pay(input, options);
	} finally {
		checkout_pending = false;
	}
}

async function review_and_pay({ payment_method, payment_phone }, options) {
	throw_if_cancelled(options);
	const [state] = await Promise.all([checkout.get(), load_translations()]);
	if (!state) {
		throw new StorefrontError(
			'Save the delivery details with update_checkout first.',
		);
	}
	const free = state.summary?.total === 0;
	const method = free
		? null
		: (await checkout.list_payment_methods()).find(
				(method) => method.id === payment_method,
		  );
	if (!free && !method) {
		throw new StorefrontError(
			`The store has no payment method ${payment_method}.`,
		);
	}
	const { total } = method?.is_cash_on_delivery
		? state.summary.cash_on_delivery
		: state.summary;
	const approved = await ask_buyer(
		get_order_review(state, method, total, payment_phone),
		options,
	);
	throw_if_cancelled(options);
	if (!approved) {
		throw new StorefrontError('The buyer did not confirm the order.');
	}
	const session = await checkout.start_payment({
		payment_method: free ? '' : payment_method,
		expected_total: total,
		expected_version: state.version,
		payment_phone: free ? undefined : payment_phone,
	});
	return navigate(session.redirect_url);
}

function throw_if_cancelled(options) {
	if (options?.signal?.aborted) {
		throw new StorefrontError('The agent cancelled the order.');
	}
}

// Built from the checkout whose version is paid, not from what the agent sent.
function get_order_review(state, method, total, payment_phone) {
	const amount = money_text(total, state.currency);
	return {
		lines: [
			...state.items.map((item) => `${item.qty} × ${isolate(item.title)}`),
			'',
			...get_delivery_lines(state),
			...(state.email ? [t('Email: {0}', isolate(state.email))] : []),
			method
				? t('Payment: {0}', isolate(method.title))
				: t('No payment required.'),
			...(method?.collects_phone
				? [get_charged_phone_line(payment_phone)]
				: []),
		],
		total: t('Total: {0}', isolate(amount, money_direction(state.currency))),
	};
}

// The buyer sees which phone gets the payment prompt before they confirm.
function get_charged_phone_line(payment_phone) {
	return payment_phone
		? t('Phone to charge: {0}', isolate(payment_phone, 'ltr'))
		: t('Phone to charge: the billing phone number');
}

const ISOLATES = { ltr: '\u2066', rtl: '\u2067' };
const BIDI_CONTROLS = /[\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]/g;
// biome-ignore lint/suspicious/noControlCharactersInRegex: it finds control characters to remove.
const CONTROL_CHARACTERS = /[\u0000-\u001f\u007f-\u009f\u2028\u2029]+/g;

// A first-strong isolate keeps a Latin address in order inside an Arabic line. The text loses
// its own bidi controls and line breaks, so it cannot leave the isolate or forge a line.
function isolate(text, direction) {
	const clean = String(text ?? '')
		.replace(BIDI_CONTROLS, '')
		.replace(CONTROL_CHARACTERS, ' ');
	return `${ISOLATES[direction] ?? '\u2068'}${clean}\u2069`;
}

function get_delivery_lines(state) {
	if (state.is_store_pickup) {
		return state.store ? [t('Pick up at: {0}', isolate(state.store))] : [];
	}
	const address = state.shipping_address ?? {};
	const lines = [
		address.address_line1,
		address.address_line2,
		address.city,
		address.state,
		address.pincode,
		address.country,
	];
	return [t('Deliver to: {0}', isolate(lines.filter(Boolean).join(', ')))];
}
