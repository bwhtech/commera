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
	click() {
		this.listeners.click?.({ isTrusted: false });
	}
}

export function add_fake_dialog() {
	const opened = [];
	globalThis.HTMLDialogElement = class {};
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
	dialog
		.querySelector('button[value="confirm"]')
		.listeners.click({ isTrusted: true });
}
