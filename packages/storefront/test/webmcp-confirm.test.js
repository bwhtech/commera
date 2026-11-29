import assert from 'node:assert/strict';
import { afterEach, beforeEach, test } from 'node:test';
import { ask_buyer } from '../webmcp/confirm.js';

const review = {
	lines: ['2 × Brake Pads', '', 'Deliver to: Pune', 'Payment: Card'],
	total: 'Total: $10.00',
};
let opened;

class FakeNode {
	constructor(tag) {
		Object.assign(this, { tag, children: [], listeners: {}, textContent: '' });
	}
	append(...nodes) {
		this.children.push(...nodes);
	}
	setAttribute(name, value) {
		this[name] = value;
	}
	addEventListener(type, listener) {
		this.listeners[type] = listener;
	}
	remove() {
		this.removed = true;
	}
	showModal() {
		opened.push(this);
	}
	find(tag) {
		return [
			this,
			...this.children.flatMap((child) => child.find?.(tag) ?? []),
		].filter((node) => node.tag === tag);
	}
}

beforeEach(() => {
	opened = [];
	globalThis.HTMLDialogElement = class {};
	globalThis.document = {
		body: new FakeNode('body'),
		createElement: (tag) => new FakeNode(tag),
	};
});

afterEach(() => {
	globalThis.HTMLDialogElement = undefined;
	globalThis.document = undefined;
});

function close(dialog, return_value) {
	dialog.returnValue = return_value;
	dialog.listeners.close();
}

test('the dialog lists the order and places it only on "Place order"', async () => {
	const answer = ask_buyer(review);
	const [dialog] = opened;
	const items = dialog.find('li').map((item) => item.textContent);
	assert.deepEqual(items, [...review.lines.filter(Boolean), review.total]);
	const [cancel, place] = dialog.find('button');
	assert.deepEqual(
		[cancel.value, cancel.autofocus, place.value],
		['cancel', true, 'confirm'],
	);
	close(dialog, 'confirm');
	assert.equal(await answer, true);
	assert.ok(dialog.removed);
});

test('Cancel or Escape does not place the order', async () => {
	for (const return_value of ['cancel', '']) {
		const answer = ask_buyer(review);
		close(opened.at(-1), return_value);
		assert.equal(await answer, false);
	}
});
