import assert from 'node:assert/strict';
import { afterEach, beforeEach, test } from 'node:test';
import { ask_buyer } from '../webmcp/confirm.js';
import { add_fake_dialog, approve, wait } from './fake-dialog.js';

const review = {
	lines: ['2 × Brake Pads', '', 'Deliver to: Pune', 'Payment: Card'],
	total: 'Total: $10.00',
};
let opened;

beforeEach(() => {
	opened = add_fake_dialog();
});

afterEach(() => {
	globalThis.HTMLDialogElement = undefined;
	globalThis.document = undefined;
	globalThis.confirm = undefined;
});

test('the dialog lists the order and approves only a trusted Place order click', async () => {
	const answer = ask_buyer(review);
	const [dialog] = opened;
	assert.deepEqual(
		dialog.find('li').map((item) => item.textContent),
		review.lines.filter(Boolean),
	);
	// Outside the list, which scrolls on a long order.
	assert.equal(dialog.find('p')[1].textContent, review.total);
	const [cancel, place] = dialog.find('button');
	assert.deepEqual(
		[
			cancel.value,
			cancel.textContent,
			cancel.autofocus,
			place.value,
			place.textContent,
			place.type,
		],
		['cancel', 'Decline', true, 'confirm', 'Place order', 'button'],
	);
	approve(dialog);
	assert.equal(await answer, true);
	assert.ok(dialog.removed);
	assert.equal(dialog.open, false);
});

for (const action of [
	'cancel',
	'escape',
	'synthetic click',
	'form submit',
	'forged close',
	'returnValue',
]) {
	test(`${action} cannot approve the order`, async () => {
		const answer = ask_buyer(review);
		const [dialog] = opened;
		if (action === 'cancel') dialog.find('button')[0].click();
		if (action === 'escape') dialog.listeners.cancel();
		if (action === 'synthetic click') {
			dialog.find('button')[1].click();
			assert.equal(dialog.removed, undefined);
			dialog.close();
		}
		if (action === 'form submit')
			dialog.listeners.submit({ preventDefault() {} });
		if (action === 'forged close') dialog.close('confirm');
		if (action === 'returnValue') {
			dialog.returnValue = 'confirm';
			dialog.listeners.close();
		}
		assert.equal(await answer, false);
		assert.ok(dialog.removed);
	});
}

test('abort closes the dialog, denies approval, and ignores later input', async () => {
	const controller = new AbortController();
	const answer = ask_buyer(review, { signal: controller.signal });
	const [dialog] = opened;
	controller.abort();
	assert.equal(await answer, false);
	assert.ok(dialog.removed);
	assert.equal(dialog.open, false);
	approve(dialog);
	assert.equal(await answer, false);
});

test('an already aborted call never opens a dialog', async () => {
	assert.equal(await ask_buyer(review, { signal: AbortSignal.abort() }), false);
	assert.equal(opened.length, 0);
});

test('a failed showModal removes the dialog and its style', async () => {
	globalThis.document.body.append = (dialog) => {
		dialog.showModal = () => {
			throw new Error('cannot show');
		};
		opened.push(dialog);
	};
	assert.equal(await ask_buyer(review), false);
	assert.ok(opened[0].removed);
	assert.equal(opened[0].find('style').length, 1);
});

test('each review has its own accessible title id', async () => {
	const first = ask_buyer(review);
	opened.at(-1).close();
	await first;
	const second = ask_buyer(review);
	assert.notEqual(opened[0]['aria-labelledby'], opened[1]['aria-labelledby']);
	assert.equal(opened[1]['aria-labelledby'], opened[1].find('h2')[0].id);
	assert.equal(
		opened[1]['aria-describedby'],
		[opened[1].find('p')[0], opened[1].find('ul')[0], opened[1].find('p')[1]]
			.map((node) => node.id)
			.join(' '),
	);
	opened.at(-1).close();
	await second;
});

test('Place order ignores a click that comes too soon after the dialog opens', async () => {
	const answer = ask_buyer(review);
	const [dialog] = opened;
	const place = dialog.find('button')[1];
	place.click({ isTrusted: true });
	wait(499);
	place.click({ isTrusted: true });
	assert.equal(dialog.removed, undefined);
	wait(1);
	place.click({ isTrusted: true });
	assert.equal(await answer, true);
});

test('Cancel works at once after the dialog opens', async () => {
	const answer = ask_buyer(review);
	opened[0].find('button')[0].click({ isTrusted: true });
	assert.equal(await answer, false);
});

for (const [host, request] of [
	['skips the review', async () => ({ approved: true })],
	[
		'returns a truthy value after Cancel',
		async (ask) => {
			const shown = ask();
			opened[0].find('button')[0].click();
			await shown;
			ask();
			return { approved: true };
		},
	],
]) {
	test(`no order when the agent host ${host}`, async () => {
		const answer = ask_buyer(review, { requestUserInteraction: request });
		assert.equal(await answer, false);
		assert.ok(opened.length <= 1);
	});
}

test('the host waits for the one review it shows', async () => {
	const answer = ask_buyer(review, {
		requestUserInteraction: async (ask) => {
			ask();
			ask();
			return false;
		},
	});
	assert.equal(opened.length, 1);
	approve(opened[0]);
	assert.equal(await answer, true);
});

for (const [missing, setup] of [
	[
		'HTMLDialogElement',
		() => {
			globalThis.HTMLDialogElement = undefined;
		},
	],
	[
		'showModal',
		() => {
			globalThis.HTMLDialogElement = class {};
		},
	],
	[
		'document.body',
		() => {
			globalThis.document.body = null;
		},
	],
]) {
	test(`without ${missing} the browser's confirm asks the buyer`, async () => {
		setup();
		const questions = [];
		globalThis.confirm = (question) => questions.push(question) > 0;
		assert.equal(await ask_buyer(review), true);
		assert.equal(opened.length, 0);
		assert.equal(
			questions[0],
			[
				'Place this order?',
				'An AI assistant wants to place this order for you.',
				'',
				...review.lines,
				review.total,
			].join('\n'),
		);
	});
}

for (const [action, expected] of [
	[
		'place',
		{
			title: 'Place this order?',
			intro: 'An AI assistant wants to place this order for you.',
			confirm: 'Place order',
			cancel: 'Decline',
		},
	],
	[
		'phone_prompt',
		{
			title: 'Send M-Pesa payment prompt?',
			intro:
				'An AI assistant wants to send an M-Pesa payment prompt for this order.',
			confirm: 'Send prompt',
			cancel: 'Decline',
		},
	],
	[
		'redirect',
		{
			title: 'Continue to payment?',
			intro:
				"An AI assistant wants to open the payment page for this order. You won't be charged until you pay there.",
			confirm: 'Go to payment',
			cancel: 'Decline',
		},
	],
]) {
	test(`the dialog copy adapts to the ${action} payment action`, async () => {
		const answer = ask_buyer({ ...review, action });
		const [dialog] = opened;
		assert.equal(dialog.find('h2')[0].textContent, expected.title);
		assert.equal(dialog.find('p')[0].textContent, expected.intro);
		const [cancel, confirm] = dialog.find('button');
		assert.equal(cancel.textContent, expected.cancel);
		assert.equal(confirm.textContent, expected.confirm);
		cancel.click({ isTrusted: true });
		assert.equal(await answer, false);
	});
}

test('without a dialog or confirm the order is denied', async () => {
	globalThis.HTMLDialogElement = undefined;
	assert.equal(await ask_buyer(review), false);
});
