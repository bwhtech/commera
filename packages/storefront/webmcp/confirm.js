import { t } from '../translate.js';

const DIALOG_STYLE = `
.commera-agent-review { margin: auto; max-width: min(28rem, calc(100vw - 2rem)); padding: 1.5rem; border: 0;
	border-radius: 0.75rem; font: inherit;
	color: var(--ink-gray-9, var(--bs-body-color, #111827));
	background: var(--surface-elevation-1, var(--surface-base, var(--bs-body-bg, #fff)));
	box-shadow: 0 20px 50px rgb(0 0 0 / 0.25); }
.commera-agent-review::backdrop { background: rgb(0 0 0 / 0.4); }
.commera-agent-review h2 { margin: 0 0 0.25rem; color: inherit; font-size: 1.125rem; font-weight: 600; }
.commera-agent-review p { margin: 0 0 1rem; font-size: 0.875rem; }
.commera-agent-review ul { margin: 0 0 1rem; padding: 0; list-style: none; font-size: 0.875rem; }
.commera-agent-review li { padding-block: 0.25rem; overflow-wrap: anywhere; }
.commera-agent-review .commera-agent-total { font-weight: 600; }
.commera-agent-review .commera-agent-actions { display: flex; justify-content: flex-end; gap: 0.5rem; margin: 0; padding: 0; }
.commera-agent-review button { padding: 0.5rem 1rem; border-radius: 0.5rem; font: inherit; cursor: pointer;
	border: 1px solid var(--outline-gray-3, currentColor); background: transparent; color: inherit; }
.commera-agent-review button[value="confirm"] { border-color: transparent;
	color: var(--theme-brand-text-color, var(--ink-base, #fff));
	background: var(--theme-brand-color, var(--surface-gray-10, var(--primary, var(--ls-button-bg, #111827)))); }
`;

let next_dialog_id = 0;

// requestUserInteraction is supported only by older WebMCP drafts.
export async function ask_buyer(review, options = {}) {
	const signal = options?.signal;
	if (signal?.aborted) {
		return false;
	}
	const ask = () => show_review(review, signal);
	const approved =
		typeof options?.requestUserInteraction === 'function'
			? await options.requestUserInteraction(ask)
			: await ask();
	return Boolean(approved) && !signal?.aborted;
}

function show_review(review, signal) {
	if (signal?.aborted) {
		return Promise.resolve(false);
	}
	const document = globalThis.document;
	if (!document?.createElement || !globalThis.HTMLDialogElement) {
		return Promise.resolve(
			Boolean(globalThis.confirm(get_review_text(review))) && !signal?.aborted,
		);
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
		// Approval lives in this closure; returnValue and submit events cannot grant it.
		dialog
			.querySelector('button[value="confirm"]')
			.addEventListener('click', (event) => {
				if (event.isTrusted) finish(true);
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
		} catch {
			finish(false);
		}
	});
}

function build_dialog(document, review) {
	const dialog = document.createElement('dialog');
	dialog.className = 'commera-agent-review';
	const id = `commera-agent-review-${++next_dialog_id}`;
	dialog.setAttribute('aria-labelledby', `${id}-title`);
	dialog.setAttribute('aria-describedby', `${id}-intro ${id}-order`);
	const style = document.createElement('style');
	style.textContent = DIALOG_STYLE;
	const title = element(document, 'h2', t('Place this order?'));
	title.id = `${id}-title`;
	const intro = element(
		document,
		'p',
		t('An AI assistant wants to place this order for you.'),
	);
	intro.id = `${id}-intro`;
	const order = review_list(document, review);
	order.id = `${id}-order`;
	const form = document.createElement('form');
	form.method = 'dialog';
	form.append(title, intro, order, buttons(document));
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
	const actions = document.createElement('div');
	actions.className = 'commera-agent-actions';
	const cancel = element(document, 'button', t('Cancel'));
	cancel.value = 'cancel';
	cancel.type = 'button';
	const confirm = element(document, 'button', t('Place order'));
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
	return [t('Place this order?'), '', ...review.lines, review.total].join('\n');
}
