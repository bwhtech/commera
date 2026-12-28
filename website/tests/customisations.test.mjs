import assert from 'node:assert/strict';
import test from 'node:test';
import { AUTOMATIONS, CODE_EXAMPLES, MARKDOWN_STORIES, TOUR } from '../src/data/customisations.ts';

test('the Markdown tour covers every step, automation, and plugin example', () => {
	const copy = MARKDOWN_STORIES.map(story => story.copy).join('\n\n');
	for (const step of TOUR) {
		assert.ok(copy.includes(step.copy), step.title);
		if (step.example) assert.ok(copy.includes(step.example), step.title);
	}
	for (const tab of AUTOMATIONS.tabs) assert.ok(copy.includes(tab.caption), tab.label);
	for (const { file, lang, code } of CODE_EXAMPLES) {
		assert.ok(copy.includes(file), file);
		assert.ok(copy.includes(['```' + lang, code, '```'].join('\n')), file);
	}
	assert.doesNotMatch(copy, /undefined|\[object Object\]|\]\(\//);
});
