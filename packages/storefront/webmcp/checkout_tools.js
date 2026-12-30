import * as cart from '../cart.js';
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
			'Get the checkout and its choices: email, addresses, store pickup, shipping option, applied gift cards, gift card total, remaining amount due, the charge summary with taxes and total, and the shipping options, pickup locations, and payment methods to choose from. The checkout is null until the shopper saves contact and delivery details.',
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
		name: 'apply_gift_card',
		description:
			'Apply a gift card code to the current checkout. Returns the updated checkout with applied_gift_cards, gift_card_total, and remaining amount_due.',
		inputSchema: {
			type: 'object',
			properties: {
				code: {
					type: 'string',
					description: 'The gift card code to apply.',
				},
			},
			required: ['code'],
		},
		annotations: RETURNS_STORE_DATA,
		run: apply_checkout_gift_card,
	},
	{
		name: 'remove_gift_card',
		description:
			'Remove an applied gift card from the current checkout by its gift_card id from applied_gift_cards.',
		inputSchema: {
			type: 'object',
			properties: {
				gift_card_id: {
					type: 'string',
					description: 'The gift_card id from applied_gift_cards.',
				},
			},
			required: ['gift_card_id'],
		},
		annotations: RETURNS_STORE_DATA,
		run: remove_checkout_gift_card,
	},
	{
		name: 'complete_checkout',
		description:
			'Place the order with the current checkout. The buyer first sees the items, delivery, gift cards, payment method, and amount due in a dialog and must confirm. If the checkout changes before payment starts, nothing happens. Cash on delivery or full gift card coverage places the order; other methods open the payment page, where the buyer pays.',
		inputSchema: {
			type: 'object',
			properties: {
				payment_method: {
					type: 'string',
					description:
						'A payment method id from get_checkout. Omit it when the remaining amount_due is zero.',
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

async function get_checkout_view(state, fallback_cart = null) {
	const amount_due = get_amount_due(state, fallback_cart);
	const applied_gift_cards = get_applied_gift_cards(state, fallback_cart);
	const gift_card_total = get_gift_card_total(state, fallback_cart);
	const [shipping, pickup_locations, payment_methods] = await Promise.all([
		state?.is_store_pickup
			? { options: [], reason: 'store_pickup' }
			: state?.digital_only
			  ? { options: [], reason: 'digital_only' }
			  : checkout.list_shipping_options(),
		state?.digital_only ? [] : checkout.list_pickup_locations(),
		amount_due === 0 ? [] : checkout.list_payment_methods(),
	]);
	return {
		checkout: state,
		applied_gift_cards,
		gift_card_total,
		amount_due,
		shipping_options: shipping.options,
		shipping_options_reason: shipping.reason ?? null,
		pickup_locations,
		payment_methods,
	};
}

async function apply_checkout_gift_card({ code }) {
	const updated_cart = await cart.apply_code(code, { kind: 'gift_card' });
	return refresh_checkout_after_gift_card(updated_cart);
}

async function remove_checkout_gift_card({ gift_card_id }) {
	const updated_cart = await cart.remove_gift_card(gift_card_id);
	return refresh_checkout_after_gift_card(updated_cart);
}

async function refresh_checkout_after_gift_card(updated_cart) {
	const state = await checkout.get();
	if (state) {
		show_checkout(state);
	}
	return get_checkout_view(state, updated_cart);
}

function get_applied_gift_cards(state, fallback_cart = null) {
	return (
		state?.applied_gift_cards ??
		state?.summary?.applied_gift_cards ??
		fallback_cart?.applied_gift_cards ??
		[]
	);
}

function get_gift_card_total(state, fallback_cart = null) {
	return (
		state?.gift_card_total ??
		state?.summary?.gift_card_total ??
		fallback_cart?.gift_card_total ??
		0
	);
}

function get_amount_due(state, fallback_cart = null) {
	if (state?.amount_due !== undefined && state?.amount_due !== null) {
		return state.amount_due;
	}
	if (
		state?.summary?.amount_due !== undefined &&
		state?.summary?.amount_due !== null
	) {
		return state.summary.amount_due;
	}
	if (state?.summary?.total !== undefined && state?.summary?.total !== null) {
		return state.summary.total;
	}
	return fallback_cart?.amount_due ?? fallback_cart?.total ?? null;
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
	const gift_card_total = get_gift_card_total(state);
	const free = get_amount_due(state) === 0;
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
	const selected_summary = method?.is_cash_on_delivery
		? state.summary.cash_on_delivery
		: state.summary;
	const total = selected_summary?.amount_due ?? selected_summary?.total ?? 0;
	const approved = await ask_buyer(
		get_order_review(state, method, total, payment_phone, gift_card_total),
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
function get_order_review(
	state,
	method,
	total,
	payment_phone,
	gift_card_total = 0,
) {
	const direction = money_direction(state.currency);
	const amount = money_text(total, state.currency);
	const gift_card_lines =
		gift_card_total > 0
			? [
					t(
						'Gift card: {0}',
						isolate(money_text(gift_card_total, state.currency), direction),
					),
			  ]
			: [];
	const payment_line = method
		? t('Payment: {0}', isolate(method.title))
		: gift_card_total > 0
		  ? t('Paid by gift card.')
		  : t('No payment required.');
	const total_line =
		gift_card_total > 0
			? t('Amount due: {0}', isolate(amount, direction))
			: t('Total: {0}', isolate(amount, direction));
	const action =
		!method || method.is_cash_on_delivery
			? 'place'
			: method.collects_phone
			  ? 'phone_prompt'
			  : 'redirect';
	return {
		action,
		lines: [
			...state.items.map((item) => `${item.qty} × ${isolate(item.title)}`),
			'',
			...get_delivery_lines(state),
			...(state.email ? [t('Email: {0}', isolate(state.email))] : []),
			...gift_card_lines,
			payment_line,
			...(method?.collects_phone
				? [get_charged_phone_line(payment_phone)]
				: []),
		],
		total: total_line,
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
	if (state.digital_only) {
		return [t('Delivery: Digital (by email)')];
	}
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
	].filter(Boolean);
	return lines.length ? [t('Deliver to: {0}', isolate(lines.join(', ')))] : [];
}
