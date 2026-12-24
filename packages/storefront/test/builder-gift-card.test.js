import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import vm from 'node:vm';

const BUILDER_SCRIPT = new URL(
	'../../../commera/public/js/commera-builder.js',
	import.meta.url,
);

function make_element(tag, attrs = {}, extras = {}) {
	const attributes = new Map(Object.entries(attrs));
	const dataset = {};
	for (const [key, val] of Object.entries(attrs)) {
		if (key.startsWith('data-')) {
			const camel = key
				.slice(5)
				.replace(/-([a-z])/g, (_, ch) => ch.toUpperCase());
			dataset[camel] = String(val);
		}
	}
	return {
		tagName: tag.toUpperCase(),
		type: attrs.type || '',
		value: extras.value ?? '',
		checked: Boolean(extras.checked),
		open: Boolean(extras.open),
		disabled: false,
		hidden: Boolean(extras.hidden),
		textContent: extras.textContent ?? '',
		dataset,
		hasAttribute(name) {
			return attributes.has(name);
		},
		getAttribute(name) {
			return attributes.has(name) ? attributes.get(name) : null;
		},
		setAttribute(name, val) {
			attributes.set(name, String(val));
			if (name.startsWith('data-')) {
				const camel = name
					.slice(5)
					.replace(/-([a-z])/g, (_, ch) => ch.toUpperCase());
				dataset[camel] = String(val);
			}
		},
		removeAttribute(name) {
			attributes.delete(name);
			if (name.startsWith('data-')) {
				const camel = name
					.slice(5)
					.replace(/-([a-z])/g, (_, ch) => ch.toUpperCase());
				delete dataset[camel];
			}
		},
		closest(selector) {
			for (const part of selector.split(',').map((s) => s.trim())) {
				const match = part.match(/^\[([^\]]+)\]$/);
				if (match && this.hasAttribute(match[1])) return this;
			}
			return null;
		},
	};
}

function load_builder(elements) {
	const doc_listeners = {};
	const win_listeners = {};
	const dispatched = [];
	const added_calls = [];
	const head_children = [];

	function matches_selector(element, selector) {
		return selector
			.split(',')
			.map((s) => s.trim())
			.some((part) => {
				const attr_match = part.match(/^\[([^\]]+)\]$/);
				return attr_match ? element.hasAttribute(attr_match[1]) : false;
			});
	}

	const document = {
		head: {
			prepend(node) {
				head_children.push(node);
			},
		},
		createElement(tag) {
			return make_element(tag);
		},
		querySelector(selector) {
			return elements.find((el) => matches_selector(el, selector)) ?? null;
		},
		querySelectorAll(selector) {
			return elements.filter((el) => matches_selector(el, selector));
		},
		addEventListener(name, listener) {
			doc_listeners[name] = listener;
		},
	};

	class FakeCustomEvent {
		constructor(type, init = {}) {
			this.type = type;
			this.detail = init.detail;
		}
	}

	const window_obj = {
		commera: {
			cart: {
				async get() {
					return { total_quantity: 0 };
				},
				async add_lines(lines) {
					added_calls.push(structuredClone(lines));
					return { total_quantity: lines.reduce((sum, l) => sum + l.qty, 0) };
				},
				async go_to_checkout() {},
			},
		},
		addEventListener(name, listener) {
			win_listeners[name] = listener;
		},
		dispatchEvent(event) {
			dispatched.push(event);
		},
	};

	const context = {
		document,
		window: window_obj,
		CustomEvent: FakeCustomEvent,
		setTimeout() {},
		clearTimeout() {},
		Date,
	};
	vm.createContext(context);
	vm.runInContext(readFileSync(BUILDER_SCRIPT, 'utf8'), context);
	doc_listeners.DOMContentLoaded?.();

	async function click(element) {
		let prevented = false;
		await doc_listeners.click({
			target: element,
			preventDefault() {
				prevented = true;
			},
		});
		// Allow async add_to_cart microtasks to settle.
		await new Promise((resolve) => setImmediate(resolve));
		return prevented;
	}

	function change(element) {
		doc_listeners.change?.({ target: element });
	}

	return { click, change, added_calls, dispatched };
}

function future_iso_date(days_ahead) {
	const d = new Date();
	d.setDate(d.getDate() + days_ahead);
	const y = d.getFullYear();
	const m = String(d.getMonth() + 1).padStart(2, '0');
	const day = String(d.getDate()).padStart(2, '0');
	return `${y}-${m}-${day}`;
}

test('Builder gift card recipient attributes are collected with timezone_offset on add to cart', async () => {
	const size_btn = make_element('button', {
		'data-commera-size': 'GC-50',
		'data-available': 'True',
	});
	const add_btn = make_element(
		'button',
		{ 'data-commera-add-to-cart': '' },
		{ textContent: 'Add to cart' },
	);
	const msg = make_element('p', { 'data-commera-cart-message': '' });
	const toggle = make_element(
		'input',
		{ type: 'checkbox', 'data-commera-gift-recipient-send-to-recipient': '' },
		{ checked: true },
	);
	const email = make_element(
		'input',
		{ type: 'email', 'data-commera-gift-recipient-recipient-email': '' },
		{ value: 'friend@example.com' },
	);
	const name = make_element(
		'input',
		{ type: 'text', 'data-commera-gift-recipient-recipient-name': '' },
		{ value: 'Asha' },
	);
	const message = make_element(
		'textarea',
		{ 'data-commera-gift-recipient-recipient-message': '' },
		{ value: 'Happy birthday!' },
	);
	const send_on_date = future_iso_date(5);
	const send_on = make_element(
		'input',
		{ type: 'date', 'data-commera-gift-recipient-send-on': '' },
		{ value: send_on_date },
	);

	const { click, added_calls } = load_builder([
		size_btn,
		add_btn,
		msg,
		toggle,
		email,
		name,
		message,
		send_on,
	]);

	await click(size_btn);
	await click(add_btn);

	assert.equal(added_calls.length, 1);
	assert.deepEqual(added_calls[0], [
		{
			item_code: 'GC-50',
			qty: 1,
			attributes: {
				send_to_recipient: true,
				recipient_email: 'friend@example.com',
				recipient_name: 'Asha',
				recipient_message: 'Happy birthday!',
				send_on: send_on_date,
				timezone_offset: new Date().getTimezoneOffset(),
			},
		},
	]);
});

test('Builder gift card recipient form rejects missing or invalid email and past dates without adding to cart', async () => {
	const add_btn = make_element(
		'button',
		{ 'data-commera-add-to-cart': 'GC-100' },
		{ textContent: 'Add' },
	);
	const msg = make_element('p', { 'data-commera-cart-message': '' });
	const toggle = make_element(
		'input',
		{ type: 'checkbox', 'data-commera-gift-recipient-send-to-recipient': '' },
		{ checked: true },
	);
	const email = make_element(
		'input',
		{ type: 'email', 'data-commera-gift-recipient-recipient-email': '' },
		{ value: '' },
	);
	const send_on = make_element(
		'input',
		{ type: 'date', 'data-commera-gift-recipient-send-on': '' },
		{ value: '' },
	);
	const name = make_element(
		'input',
		{ type: 'text', 'data-commera-gift-recipient-recipient-name': '' },
		{ value: '' },
	);
	const message = make_element(
		'textarea',
		{ 'data-commera-gift-recipient-recipient-message': '' },
		{ value: '' },
	);

	const { click, added_calls } = load_builder([
		add_btn,
		msg,
		toggle,
		email,
		name,
		message,
		send_on,
	]);

	await click(add_btn);
	assert.equal(added_calls.length, 0);
	assert.match(msg.textContent, /recipient email/i);

	email.value = 'not-an-email';
	await click(add_btn);
	assert.equal(added_calls.length, 0);
	assert.match(msg.textContent, /valid recipient email/i);

	email.value = 'friend@example.com';
	send_on.value = future_iso_date(-2);
	await click(add_btn);
	assert.equal(added_calls.length, 0);
	assert.match(msg.textContent, /past/i);

	send_on.value = future_iso_date(400);
	await click(add_btn);
	assert.equal(added_calls.length, 0);
	assert.match(msg.textContent, /365 days/i);

	send_on.value = '';
	name.value = 'a'.repeat(141);
	await click(add_btn);
	assert.equal(added_calls.length, 0);
	assert.match(msg.textContent, /140 characters/i);

	name.value = '';
	message.value = 'm'.repeat(251);
	await click(add_btn);
	assert.equal(added_calls.length, 0);
	assert.match(msg.textContent, /250 characters/i);
});

test('Builder gift card omits attributes when send-to-recipient is unchecked and toggles fields wrapper', async () => {
	const add_btn = make_element(
		'button',
		{ 'data-commera-add-to-cart': 'GC-25' },
		{ textContent: 'Add' },
	);
	const msg = make_element('p', { 'data-commera-cart-message': '' });
	const toggle = make_element(
		'input',
		{ type: 'checkbox', 'data-commera-gift-recipient-send-to-recipient': '' },
		{ checked: false },
	);
	const fields = make_element(
		'div',
		{ 'data-commera-gift-recipient-fields': '' },
		{ hidden: false },
	);
	const email = make_element(
		'input',
		{ type: 'email', 'data-commera-gift-recipient-email': '' },
		{ value: 'ignored@example.com' },
	);

	const { click, change, added_calls } = load_builder([
		add_btn,
		msg,
		toggle,
		fields,
		email,
	]);

	assert.equal(fields.hidden, true);
	await click(add_btn);
	assert.equal(added_calls.length, 1);
	assert.deepEqual(added_calls[0], [{ item_code: 'GC-25', qty: 1 }]);

	toggle.checked = true;
	change(toggle);
	assert.equal(fields.hidden, false);
});
