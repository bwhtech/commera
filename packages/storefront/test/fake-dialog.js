import { mock } from 'node:test';

// The dialog reads performance.now() to ignore a click that came too soon after it opened.
let clock = 0;
mock.method(globalThis.performance, 'now', () => clock);

export function wait(ms) {
	clock += ms;
}

export class FakeNode {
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
	close(value = '') {
		this.returnValue = value;
		this.open = false;
		this.listeners.close?.();
	}
	find(tag) {
		return [this, ...this.children.flatMap((child) => child.find(tag))].filter(
			(node) => node.tag === tag,
		);
	}
	querySelector(selector) {
		return this.find('button').find((node) => selector.includes(node.value));
	}
	click(event = { isTrusted: false }) {
		this.listeners.click?.(event);
	}
}

export function add_fake_dialog() {
	const opened = [];
	globalThis.HTMLDialogElement = class {
		showModal() {}
	};
	globalThis.document = {
		body: new FakeNode('body'),
		createElement: (tag) => {
			const node = new FakeNode(tag);
			node.showModal = () => {
				node.open = true;
				opened.push(node);
			};
			return node;
		},
	};
	return opened;
}

// Unit tests stand in for browser input. Scripted clicks remain untrusted.
export function approve(dialog) {
	wait(1000);
	dialog.querySelector('button[value="confirm"]').click({ isTrusted: true });
}
