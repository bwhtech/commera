import { t } from '../translate.js';

const DIALOG_STYLE = `
.commera-agent-review { margin: auto; max-width: min(28rem, calc(100vw - 2rem)); padding: 1.5rem; border: 0;
	border-radius: 0.75rem; font: inherit; color: inherit; background: var(--theme-background-color, #fff);
	box-shadow: 0 20px 50px rgb(0 0 0 / 0.25); }
.commera-agent-review::backdrop { background: rgb(0 0 0 / 0.4); }
.commera-agent-review h2 { margin: 0 0 0.25rem; font-size: 1.125rem; font-weight: 600; }
.commera-agent-review p { margin: 0 0 1rem; opacity: 0.75; font-size: 0.875rem; }
.commera-agent-review ul { margin: 0 0 1rem; padding: 0; list-style: none; font-size: 0.875rem; }
.commera-agent-review li { padding-block: 0.25rem; }
.commera-agent-review .commera-agent-total { font-weight: 600; }
.commera-agent-review menu { display: flex; justify-content: flex-end; gap: 0.5rem; margin: 0; padding: 0; }
.commera-agent-review button { padding: 0.5rem 1rem; border-radius: 0.5rem; font: inherit; cursor: pointer;
	border: 1px solid rgb(0 0 0 / 0.15); background: transparent; color: inherit; }
.commera-agent-review button[value="confirm"] { border-color: transparent; color: #fff;
	background: var(--theme-primary-color, var(--color-primary, #111827)); }
`;

// The buyer reviews the order before an agent places it. Resolves true only on an explicit "Place order".
export function ask_buyer(review, client) {
	const ask = () => show_review(review);
	return client?.requestUserInteraction
		? client.requestUserInteraction(ask)
		: ask();
}

function show_review(review) {
	const document = globalThis.document;
	if (!document?.createElement || !globalThis.HTMLDialogElement) {
		return Promise.resolve(
			Boolean(globalThis.confirm(get_review_text(review))),
		);
	}
	const dialog = build_dialog(document, review);
	document.body.append(dialog);
	return new Promise((resolve) => {
		dialog.addEventListener('close', () => {
			resolve(dialog.returnValue === 'confirm');
			dialog.remove();
		});
		dialog.showModal();
	});
}

function build_dialog(document, review) {
	const dialog = document.createElement('dialog');
	dialog.className = 'commera-agent-review';
	dialog.setAttribute('aria-labelledby', 'commera-agent-review-title');
	const style = document.createElement('style');
	style.textContent = DIALOG_STYLE;
	const title = element(document, 'h2', t('Place this order?'));
	title.id = 'commera-agent-review-title';
	const form = document.createElement('form');
	form.method = 'dialog';
	form.append(
		title,
		element(
			document,
			'p',
			t('An AI assistant wants to place this order for you.'),
		),
		review_list(document, review),
		buttons(document),
	);
	dialog.append(style, form);
	return dialog;
}

function review_list(document, review) {
	const list = document.createElement('ul');
	for (const line of review.lines.filter(Boolean)) {
		list.append(element(document, 'li', line));
	}
	const total = element(document, 'li', review.total);
	total.className = 'commera-agent-total';
	list.append(total);
	return list;
}

function buttons(document) {
	const menu = document.createElement('menu');
	const cancel = element(document, 'button', t('Cancel'));
	cancel.value = 'cancel';
	const confirm = element(document, 'button', t('Place order'));
	confirm.value = 'confirm';
	menu.append(cancel, confirm);
	// Cancel takes focus: Enter on an open dialog must not place the order.
	cancel.autofocus = true;
	return menu;
}

function element(document, tag, text) {
	const node = document.createElement(tag);
	node.textContent = text;
	return node;
}

export function get_review_text(review) {
	return [t('Place this order?'), '', ...review.lines, review.total].join('\n');
}
