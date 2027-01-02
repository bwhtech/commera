import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';

const MARKUP = `<img src=x onerror="alert('1')">`;
const ESCAPED = '&lt;img src=x onerror=&quot;alert(&#39;1&#39;)&quot;&gt;';

const escape_html = (text) =>
	String(text ?? '')
		.replaceAll('&', '&amp;')
		.replaceAll('<', '&lt;')
		.replaceAll('>', '&gt;')
		.replaceAll('"', '&quot;')
		.replaceAll("'", '&#39;');

function make_desk() {
	const desk = { handlers: {}, opened: [], dialogs: [], listview_settings: {} };
	desk.frappe = {
		ui: {
			form: {
				on: (doctype, events) =>
					Object.assign(desk.handlers, { [doctype]: events }),
			},
			Dialog: class {
				constructor(options) {
					desk.dialogs.push(options);
				}
				show() {}
			},
		},
		utils: { escape_html },
		throw: (message) => {
			throw new Error(message);
		},
		listview_settings: desk.listview_settings,
	};
	return desk;
}

function run_script(path, desk, expose = '') {
	const source = readFileSync(
		new URL(`../../../commera/${path}`, import.meta.url),
		'utf8',
	);
	const window = {
		location: { origin: 'https://store.example' },
		open: (...args) => desk.opened.push(args),
	};
	const __ = (text, values = []) =>
		text.replace(/\{(\d)\}/g, (_match, index) => values[index]);
	return new Function('frappe', 'window', '__', `${source}\n${expose}`)(
		desk.frappe,
		window,
		__,
	);
}

test('a size chart preview shows each cell as text', () => {
	const desk = make_desk();
	run_script('commera/doctype/size_chart/size_chart.js', desk);
	let html = '';
	const $wrapper = {
		html(value) {
			html = value;
		},
		empty() {},
	};
	const rows = [
		['Size', MARKUP],
		[MARKUP, 0, null],
	];

	desk.handlers['Size Chart'].refresh({
		doc: { size_chart_json: JSON.stringify(rows) },
		fields_dict: { chart_preview: { $wrapper } },
	});

	assert.ok(!html.includes('<img'));
	assert.ok(html.includes(`<th scope="col">${ESCAPED}</th>`));
	assert.ok(html.includes(`<td>${ESCAPED}</td><td>0</td><td></td>`));
});

test('a shipment opens only links that are web addresses', () => {
	const open_from = (url) => {
		const desk = make_desk();
		run_script('public/js/extends/shipment.js', desk);
		const buttons = {};
		desk.handlers.Shipment.refresh({
			doc: {
				custom_shipping_provider: 'Carrier',
				awb_number: 'AWB-1',
				custom_label_url: url,
				custom_manifest_url: url,
			},
			add_custom_button: (label, action) =>
				Object.assign(buttons, { [label]: action }),
		});
		for (const label of ['Print Label', 'Print Manifest']) {
			try {
				buttons[label]();
			} catch (error) {
				desk.opened.push(error.message);
			}
		}
		return desk.opened;
	};

	for (const [url, opened] of [
		['https://carrier.example/1', 'https://carrier.example/1'],
		['/private/files/1.pdf', 'https://store.example/private/files/1.pdf'],
	]) {
		const call = [opened, '_blank', 'noopener,noreferrer'];
		assert.deepEqual(open_from(url), [call, call]);
	}
	for (const url of ['javascript:alert(1)', 'data:text/html,x', 'https://']) {
		const message = 'This link from the carrier is not a web address.';
		assert.deepEqual(open_from(url), [message, message]);
	}
});

test('the bulk price dialog shows variant and price list names as text', () => {
	const source_path = 'public/js/extends/ecommerce_tab.js';
	const desk = make_desk();
	const wrapper = {
		html() {},
		off: () => wrapper,
		on(event, _selector, handler) {
			if (event === 'click.sfux') desk.click = handler;
			return wrapper;
		},
	};
	run_script(source_path, desk);
	const frm = {
		doc: {},
		is_new: () => true,
		get_field: () => ({ $wrapper: wrapper }),
		storefront_variants: [{ name: 'RED', display_name: MARKUP, sizes: [] }],
		storefront_price_lists: {
			default_price_list: MARKUP,
			sale_price_list: MARKUP,
		},
	};
	desk.handlers.Item.refresh(frm);
	globalThis.$ = () => ({
		attr: (name) => (name === 'data-sf-action' ? 'bulk-set-prices' : null),
	});
	try {
		desk.click({ preventDefault() {}, stopPropagation() {} });
	} finally {
		Reflect.deleteProperty(globalThis, '$');
	}

	const fields = Object.fromEntries(
		desk.dialogs[0].fields.map((field) => [field.fieldname, field]),
	);
	assert.deepEqual(fields.selected_variants.get_data(), [
		{ value: 'RED', description: ESCAPED },
	]);
	assert.equal(fields.default_rate.label, ESCAPED);
	assert.equal(fields.sale_rate.label, ESCAPED);
});

test('the carrier import dialog shows account and service names as text', () => {
	const get_dialog_fields = run_script(
		'shipping/doctype/shipping_service/shipping_service_list.js',
		make_desk(),
		'return get_dialog_fields;',
	);
	const services = [{ service_name: MARKUP, service_code: 'express' }];
	const [, section, choices] = get_dialog_fields([
		{ description: MARKUP, services },
	]);

	assert.equal(section.label, ESCAPED);
	assert.deepEqual(choices.options, [{ label: ESCAPED, value: 'express' }]);
});
