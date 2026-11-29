import assert from 'node:assert/strict';
import { afterEach, beforeEach, test } from 'node:test';
import { ask_buyer } from '../webmcp/confirm.js';
import { add_fake_dialog, approve } from './fake-dialog.js';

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
});

test('the dialog lists the order and approves only a trusted Place order click', async () => {
	const answer = ask_buyer(review);
	const [dialog] = opened;
	assert.deepEqual(
		dialog.find('li').map((item) => item.textContent),
		[...review.lines.filter(Boolean), review.total],
	);
	const [cancel, place] = dialog.find('button');
	assert.deepEqual(
		[cancel.value, cancel.autofocus, place.value, place.type],
		['cancel', true, 'confirm', 'button'],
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
		`${opened[1].find('p')[0].id} ${opened[1].find('ul')[0].id}`,
	);
	opened.at(-1).close();
	await second;
});
