import { t } from '../translate.js';

const DIALOG_STYLE = `
.commera-agent-review { margin: auto; max-width: min(28rem, calc(100vw - 2rem));
	max-height: calc(100vh - 2rem); max-height: calc(100dvh - 2rem); padding: 0; overflow: hidden; border: 0;
	border-radius: 0.75rem; font: inherit;
	--commera-agent-ink: var(--ink-gray-9, var(--bs-body-color, #111827)); color: var(--commera-agent-ink);
	background: var(--surface-elevation-1, var(--surface-base, var(--bs-body-bg, #fff)));
	box-shadow: 0 20px 50px rgb(0 0 0 / 0.25); }
.commera-agent-review[open] { display: flex; flex-direction: column; }
.commera-agent-review::backdrop { background: rgb(0 0 0 / 0.4); }
.commera-agent-review form { display: flex; flex-direction: column; min-height: 0; padding: 1.5rem; }
.commera-agent-review form > * { flex-shrink: 0; }
.commera-agent-review h2 { margin: 0 0 0.25rem; color: inherit; font-size: 1.125rem; font-weight: 600; }
.commera-agent-review p { margin: 0 0 1rem; font-size: 0.875rem; overflow-wrap: anywhere; }
.commera-agent-review form > ul { flex-shrink: 1; min-height: 0; overflow-y: auto; margin: 0 0 0.5rem; padding: 0;
	list-style: none; font-size: 0.875rem; }
.commera-agent-review li { padding-block: 0.25rem; overflow-wrap: anywhere; }
.commera-agent-review .commera-agent-total { font-weight: 600; }
.commera-agent-review .commera-agent-actions { display: flex; justify-content: flex-end; gap: 0.5rem; margin: 0; padding: 0; }
.commera-agent-review button { padding: 0.5rem 1rem; border-radius: 0.5rem; font: inherit; cursor: pointer;
	border: 1px solid var(--outline-gray-3, currentColor); background: transparent; color: inherit; }
.commera-agent-review button[value="confirm"] { border-color: transparent;
	color: var(--theme-brand-text-color, var(--ink-base, #fff));
	background: var(--theme-brand-color, var(--surface-gray-10, var(--primary, var(--ls-button-bg, #111827)))); }
.commera-agent-review button:focus-visible { outline: 2px solid var(--commera-agent-ink); outline-offset: 2px; }
`;
// A click already in flight when the dialog opens must not place the order.
const CONFIRM_DELAY_MS = 500;

let next_dialog_id = 0;

// requestUserInteraction is supported only by older WebMCP drafts.
export async function ask_buyer(review, options = {}) {
	const signal = options?.signal;
	if (signal?.aborted) {
		return false;
	}
	// The host's return value cannot approve: only the buyer's answer to one review can.
	let answer;
	const ask = () => {
		answer ??= show_review(review, signal);
		return answer;
	};
	if (typeof options?.requestUserInteraction === 'function') {
		await options.requestUserInteraction(ask);
	} else {
		await ask();
	}
	return (await answer) === true && !signal?.aborted;
}

function show_review(review, signal) {
	if (signal?.aborted) {
		return Promise.resolve(false);
	}
	const document = globalThis.document;
	if (!can_show_dialog(document)) {
		const confirm = globalThis.confirm;
		const approved =
			typeof confirm === 'function' && confirm(get_review_text(review));
		return Promise.resolve(Boolean(approved) && !signal?.aborted);
	}
	const dialog = build_dialog(document, review);
	return new Promise((resolve) => {
		let settled = false;
		const finish = (approved) => {
			if (settled) return;
			settled = true;
			signal?.removeEventListener('abort', abort);
			if (dialog.open) dialog.close();
			dialog.remove();
			resolve(approved && !signal?.aborted);
		};
		const abort = () => finish(false);
		let opened_at = Infinity;
		// Approval lives in this closure; returnValue and submit events cannot grant it.
		dialog
			.querySelector('button[value="confirm"]')
			.addEventListener('click', (event) => {
				const waited = globalThis.performance.now() - opened_at;
				if (event.isTrusted && waited >= CONFIRM_DELAY_MS) finish(true);
			});
		dialog
			.querySelector('button[value="cancel"]')
			.addEventListener('click', abort);
		dialog.addEventListener('close', abort);
		dialog.addEventListener('cancel', abort);
		dialog.addEventListener('submit', (event) => {
			event.preventDefault();
			finish(false);
		});
		signal?.addEventListener('abort', abort, { once: true });
		try {
			if (signal?.aborted) return abort();
			document.body.append(dialog);
			dialog.showModal();
			opened_at = globalThis.performance.now();
		} catch {
			finish(false);
		}
	});
}

function can_show_dialog(document) {
	return (
		typeof document?.createElement === 'function' &&
		Boolean(document.body) &&
		typeof globalThis.HTMLDialogElement?.prototype?.showModal === 'function'
	);
}

function get_copy(action) {
	if (action === 'phone_prompt') {
		return {
			title: t('Send M-Pesa payment prompt?'),
			intro: t(
				'An AI assistant wants to send an M-Pesa payment prompt for this order.',
			),
			confirm: t('Send prompt'),
			cancel: t('Decline'),
		};
	}
	if (action === 'redirect') {
		return {
			title: t('Continue to payment?'),
			intro: t(
				"An AI assistant wants to open the payment page for this order. You won't be charged until you pay there.",
			),
			confirm: t('Go to payment'),
			cancel: t('Decline'),
		};
	}
	return {
		title: t('Place this order?'),
		intro: t('An AI assistant wants to place this order for you.'),
		confirm: t('Place order'),
		cancel: t('Decline'),
	};
}

function build_dialog(document, review) {
	const copy = get_copy(review.action);
	const dialog = document.createElement('dialog');
	dialog.className = 'commera-agent-review';
	const id = `commera-agent-review-${++next_dialog_id}`;
	dialog.setAttribute('aria-labelledby', `${id}-title`);
	dialog.setAttribute(
		'aria-describedby',
		`${id}-intro ${id}-order ${id}-total`,
	);
	const style = document.createElement('style');
	style.textContent = DIALOG_STYLE;
	const title = element(document, 'h2', copy.title);
	title.id = `${id}-title`;
	const intro = element(document, 'p', copy.intro);
	intro.id = `${id}-intro`;
	const order = review_list(document, review);
	order.id = `${id}-order`;
	// Outside the list, which scrolls on a long order: the total stays in view.
	const total = element(document, 'p', review.total);
	total.id = `${id}-total`;
	total.className = 'commera-agent-total';
	const form = document.createElement('form');
	form.method = 'dialog';
	form.append(title, intro, order, total, buttons(document, copy));
	dialog.append(style, form);
	return dialog;
}

function review_list(document, review) {
	const list = document.createElement('ul');
	for (const line of review.lines.filter(Boolean)) {
		list.append(element(document, 'li', line));
	}
	return list;
}

function buttons(document, copy) {
	const actions = document.createElement('div');
	actions.className = 'commera-agent-actions';
	const cancel = element(document, 'button', copy.cancel);
	cancel.value = 'cancel';
	cancel.type = 'button';
	const confirm = element(document, 'button', copy.confirm);
	confirm.value = 'confirm';
	confirm.type = 'button';
	actions.append(cancel, confirm);
	// Cancel takes focus: Enter on an open dialog must not place the order.
	cancel.autofocus = true;
	return actions;
}

function element(document, tag, text) {
	const node = document.createElement(tag);
	node.textContent = text;
	return node;
}

export function get_review_text(review) {
	const copy = get_copy(review.action);
	return [copy.title, copy.intro, '', ...review.lines, review.total].join('\n');
}
