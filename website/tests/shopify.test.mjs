import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { countRows, featureGroups } from '../src/data/comparison.ts';
import { renderComparisonMarkdown } from '../src/lib/markdown/comparison.ts';
import { estimate, example, planScale, suggestServer, usExample } from '../src/data/shopify.ts';

const quote = (changes = {}) => estimate({ ...example, ...changes });

test('the receipts default to Shopify annual billing and separate fees from hosting', () => {
	const { plan, fee, total, hosting, difference, options } = quote();
	assert.deepEqual([plan, fee, total, hosting], ['Advanced', '₹6,000', '₹28,680', '₹5,000']);
	assert.match(difference, /Commera.*₹23,680/);
	assert.match(options, /^Annual/);
	assert.equal(quote({ billing: 'monthly' }).total, '₹36,164');
	assert.equal(quote({ billing: 'monthly' }).options, 'Monthly · Own gateway · Standard');
	assert.equal(quote({ native: true }).fee, fee);
});

test('the owner does not use a staff slot and Plus has a three-year floor', () => {
	for (const [staff, plan] of [[0, 'Basic'], [1, 'Grow'], [5, 'Grow'], [6, 'Advanced'], [15, 'Advanced'], [16, 'Plus']]) {
		assert.equal(quote({ staff, sales: 0 }).plan, plan);
	}
	const plus = quote({ staff: 16, billing: 'annual' });
	assert.equal(plus.total, '₹1,77,000');
	assert.equal(plus.isPlus, true);
	assert.match(plus.selection, /three-year/);
});

test('the cheapest eligible plan can be above the minimum tier', () => {
	assert.equal(quote({ staff: 0, sales: 10000000 }).plan, 'Advanced');
	assert.equal(quote({ staff: 0, sales: 5068947 }).fee, '₹30,413.68');
	assert.equal(quote({ staff: 0, sales: 5068947, billing: 'monthly' }).fee, '₹50,689.47');
	assert.equal(quote().volume, '₹10 lakh');
	assert.equal(quote({ sales: 15000000 }).volume, '₹1.5 crore');
});

test('US processing methods are independent from hosting choice', () => {
	const us = { country: 'US', sales: 50000 };
	assert.equal(quote(us).total, '$599');
	assert.equal(quote({ ...us, billing: 'monthly' }).total, '$699');
	assert.equal(quote({ ...us, native: true }).total, '$299');
	assert.equal(quote({ ...us, native: true, billing: 'monthly' }).total, '$399');
	assert.equal(quote({ ...us, server: 0 }).hosting, '$25');
	assert.equal(quote({ ...us, staff: 20, native: true }).total, '$2,300');
});

test('the US example uses Shopify Payments, so it shows no transaction fee', () => {
	const { plan, fee, total, hosting, volume } = estimate(usExample);
	assert.deepEqual([plan, fee, total, hosting, volume], ['Advanced', '$0', '$299', '$50', '$12,000']);
});

test('Frappe Hosting tier suggestions scale by store volume and team size', () => {
	assert.equal(suggestServer('IN', 500000, 1), 0);
	assert.equal(suggestServer('IN', 2000000, 6), 1);
	assert.equal(suggestServer('IN', 5000000, 10), 2);
	assert.equal(suggestServer('IN', 12000000, 20), 3);
	assert.equal(suggestServer('US', 5000, 0), 0);
	assert.equal(suggestServer('US', 50000, 10), 1);
	assert.equal(suggestServer('US', 100000, 12), 2);
	assert.equal(suggestServer('US', 200000, 20), 3);
});

test('Shopify can cost less and ties do not declare a winner', () => {
	const solo = { country: 'US', staff: 0, server: 1, billing: 'monthly' };
	assert.match(quote({ ...solo, sales: 500 }).difference, /Shopify.*\$1 /);
	assert.match(quote({ ...solo, sales: 550 }).difference, /equal/);
	assert.match(quote({ ...solo, sales: 551 }).difference, /Commera.*\$0.02/);
});

test('plan price scale derives compact floors per market', () => {
	assert.deepEqual(planScale('IN').floors, ['₹1.5k', '₹5.6k', '₹22.7k', '₹1.75L']);
	assert.equal(planScale('IN').plusFloor, '₹1.75L+/mo');
	assert.equal(planScale('IN').basicToAdvanced, '₹1.5k–₹22.7k');
	assert.deepEqual(planScale('US').floors, ['$29', '$79', '$299', '$2.3k']);
	assert.equal(planScale('US').plusFloor, '$2.3k+/mo');
	assert.equal(planScale('US').basicToAdvanced, '$29–$299');
});

test('the table opens with ownership and highlights what the merchant keeps', () => {
	assert.deepEqual(featureGroups.map((group) => group.short + group.rest), [
		'Ownership and control', 'Payments and fees', 'Storefront and checkout',
		'Staff and fulfilment', 'Accounting and support', 'Markets and tools',
	]);
	assert.deepEqual([countRows('IN'), countRows('US')], [30, 28]);
	const wins = featureGroups[0].rows.filter(([, ours]) => ours.tone === 'win').map(([name]) => name);
	assert.deepEqual(wins, ['Platform source', 'Data access', 'Leaving']);
	const allWins = featureGroups.flatMap((group) => group.rows).filter(([, ours]) => ours.tone === 'win').map(([name]) => name);
	for (const name of ['Cash on delivery', 'Separate page per colour', 'Reviews and wishlist', 'Gift cards', 'Live carrier rates']) {
		assert.ok(allWins.includes(name), name);
	}
});

test('the calculator talks about the merchant\'s own gateway, not one provider', () => {
	assert.match(quote().options, /Own gateway/);
	assert.match(quote({ country: 'US', native: false }).options, /Own gateway/);
	assert.match(quote({ country: 'US', native: true }).options, /Shopify Payments/);
});

test('the Markdown twin keeps every feature, both bills, and valid tables', () => {
	const markdown = renderComparisonMarkdown(new URL('https://commera.app'));
	for (const { rows } of featureGroups) for (const [name] of rows) assert.ok(markdown.includes(`| ${name} | `), name);
	for (const text of ['₹28,680', '₹5,000', '$299', '$50', 'Basic: 2%; Grow: 1%; Advanced: 0.6%; Plus: 0.2%']) assert.ok(markdown.includes(text), text);
	assert.doesNotMatch(markdown, /undefined|\[object|NaN|\]\(\//);
	for (const block of markdown.split('\n\n').filter((part) => part.startsWith('|'))) {
		assert.equal(new Set(block.split('\n').map((row) => row.split('|').length)).size, 1);
	}
});

test('every page in llms.txt answers requests for Markdown', () => {
	const read = (path) => readFileSync(new URL(`../${path}`, import.meta.url), 'utf8');
	const [config, edge] = [read('netlify.toml'), read('netlify/edge-functions/markdown-negotiation.ts')];
	const pages = [...read('src/pages/llms.txt.ts').matchAll(/page\('(\/.+?)\.md'\)/g)].map(([, path]) => path);
	assert.ok(pages.includes('/features/accounting'));
	for (const page of pages) {
		for (const url of page === '/index' ? ['/'] : [page, `${page}/`]) {
			assert.ok(config.includes(`path = "${url}"`) && config.includes(`for = "${url}"`), `netlify.toml: ${url}`);
			assert.ok(edge.includes(`'${url}': {`) && edge.includes(`mdPath: '${page}.md'`), `edge function: ${url}`);
		}
	}
});
