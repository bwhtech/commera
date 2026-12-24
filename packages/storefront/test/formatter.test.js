import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { Formatter } from '../formatter.js';

// commera/localization/test_formatter.py reads the same cases, so both formatters give one answer.
const cases = JSON.parse(
	readFileSync(new URL('./formatter-cases.json', import.meta.url)),
);

function formatter_for(language, options = {}) {
	return new Formatter({
		language,
		...cases.languages[language],
		currency_symbols: cases.currency_symbols,
		money_formats: cases.money_formats.currency_format_on,
		date_formats: cases.date_formats[language],
		...options,
	});
}

// `rules` names the money formats the server resolves under one set of System Settings.
test('money matches the Python formatter for each language and currency', () => {
	for (const {
		language,
		rules,
		currency,
		amount,
		precision,
		expected,
	} of cases.money) {
		const money_formats = cases.money_formats[rules];
		assert.equal(
			formatter_for(language, { money_formats }).money(
				amount,
				currency,
				precision ?? undefined,
			),
			expected,
			`${language} ${rules} ${currency} ${amount}`,
		);
	}
});

test('number matches the Python formatter for each language', () => {
	for (const {
		language,
		number_format,
		value,
		precision,
		expected,
	} of cases.number) {
		const options = number_format ? { number_format } : {};
		assert.equal(
			formatter_for(language, options).number(value, precision),
			expected,
			`${language} ${number_format} ${value} ${precision}`,
		);
	}
});

test("date renders Babel's pattern for each Frappe language and style", () => {
	for (const { language, value, style, expected } of cases.date) {
		assert.equal(
			formatter_for(language).date(value, style),
			expected,
			`${language} ${value} ${style}`,
		);
	}
});

test('a right-to-left language puts the symbol after the amount', () => {
	const arabic = formatter_for('ar');
	assert.equal(arabic.money(1234.5, 'USD'), '1,234.50\u00a0$');
	assert.equal(formatter_for('en').money(1234.5, 'USD'), '$1,234.50');
	assert.equal(arabic.money(10, 'XTS'), '10.00\u00a0XTS');
});

test('money_text puts the Unicode sign left in both directions', () => {
	assert.equal(
		formatter_for('en').money_text(1250, 'SAR'),
		'\u20c1\u00a01,250.00',
	);
	assert.equal(
		formatter_for('ar').money_text(1250, 'SAR'),
		'\u20c1\u00a01,250.00',
	);
});

test('compact_money follows the number format and the direction', () => {
	const indian = formatter_for('en', { number_format: '#,##,###.##' });
	assert.equal(indian.compact_money(482300, 'INR'), '₹4.8L');
	assert.equal(formatter_for('en').compact_money(482300, 'INR'), '₹482.3K');
	assert.equal(formatter_for('en').compact_money(482300, 'USD'), '$482.3K');
	assert.equal(
		formatter_for('de').compact_money(1500000, 'EUR'),
		'€1,5\u00a0Mio.',
	);
	assert.equal(
		formatter_for('ar').compact_money(-1500, 'USD'),
		'-1.5\u00a0ألف\u00a0$',
	);
});

test('a Date keeps its local calendar day', () => {
	assert.equal(
		formatter_for('en').date(new Date(2026, 2, 5, 23, 30)),
		'Mar 5, 2026',
	);
	assert.equal(formatter_for('en').date(null), '');
});

test('without the server patterns a date falls back to Intl, Gregorian and Latin digits', () => {
	const persian = new Formatter({ language: 'fa' });
	assert.equal(persian.date('2026-03-05', 'short'), '2026/3/5');
	assert.throws(() => persian.date('2026-03-05', 'tiny'), RangeError);
});

test('a currency the server did not resolve takes the language format', () => {
	const german = formatter_for('de', { money_formats: {} });
	assert.equal(german.money(1234.5, 'JPY'), '¥1.234,50');
	assert.equal(german.money(1.2, 'KWD', 3), 'د.ك1,20');
});

test('an unknown number format falls back to the default', () => {
	assert.equal(
		new Formatter({ number_format: '#~###' }).number(1234567),
		'1,234,567',
	);
});

test('decimal.js avoids syntax the ES2015 dashboard build cannot keep for BigInt', () => {
	// esbuild turns ** into Math.pow, which throws on a BigInt, and cannot lower 52n at all.
	const code = readFileSync(new URL('../decimal.js', import.meta.url), 'utf8')
		.split('\n')
		.filter((line) => !line.trim().startsWith('//'))
		.join('\n');
	assert.doesNotMatch(code, /\*\*/);
	assert.doesNotMatch(code, /\b\d+n\b/);
});

test('signed money keeps the old minus for other currencies and signs first for SAR/AED', () => {
	for (const language of ['en', 'ar']) {
		const formatter = formatter_for(language);
		for (const currency of ['SAR', 'AED']) {
			for (const amount of [-10, -0.25]) {
				assert.equal(
					formatter.signed_money(amount, currency),
					formatter.money(amount, currency),
				);
				assert.equal(
					formatter.money_text(amount, currency),
					`${cases.currency_symbols[currency]}\u00a0−${formatter.digits(
						Math.abs(amount),
						currency,
					)}`,
				);
			}
		}
		assert.equal(
			formatter.signed_money(-10, 'INR'),
			`−${formatter.money(10, 'INR')}`,
		);
		assert.equal(
			formatter.signed_money(-0.25, 'INR'),
			`−${formatter.money(0.25, 'INR')}`,
		);
	}
});

test('Starter discount and rounding bindings render signed amounts', () => {
	const templates = [
		'components/order_summary.html',
		'pages/cart/checkout.html',
		'pages/account/orders/confirmation.html',
	];
	for (const template of templates) {
		const source = readFileSync(
			new URL(
				`../../../commera/themes/commera_standard/${template}`,
				import.meta.url,
			),
			'utf8',
		);
		const bindings = [
			...source.matchAll(/x-html="([^"]*signed_money[^\"]*)"/g),
		];
		assert.ok(bindings.length);
		for (const currency of ['SAR', 'AED', 'INR']) {
			const formatter = formatter_for('ar');
			for (const [, expression] of bindings) {
				const render = new Function(
					'signed_money',
					'discount',
					'card',
					'gift_card_total',
					'summary',
					'details',
					`return (${expression});`,
				);
				const summary = { rounding_adjustment: -0.25 };
				const html = render(
					(amount) => formatter.signed_money(amount, currency),
					{ amount: 10 },
					{ amount: 10 },
					10,
					summary,
					summary,
				);
				const amount =
					expression.includes('discount') ||
					expression.includes('card') ||
					expression.includes('gift_card_total')
						? 10
						: 0.25;
				const expected =
					currency === 'INR'
						? `−${formatter.money(amount, currency)}`
						: formatter.money(-amount, currency);
				assert.equal(html, expected, `${template}: ${currency}`);
			}
		}
	}
});

// Global Defaults' "Hide Currency Symbol": the server sends each currency an empty symbol.
test('money prints no symbol, not even a sign, when the symbols are hidden', () => {
	const currency_symbols = { USD: '', SAR: '' };
	for (const language of ['en', 'ar']) {
		const formatter = formatter_for(language, { currency_symbols });
		assert.equal(formatter.money(1234.5, 'USD'), '1,234.50');
		assert.equal(formatter.money(-1234.5, 'SAR'), '-1,234.50');
		assert.equal(formatter.money_text(1234.5, 'SAR'), '1,234.50');
	}
});
