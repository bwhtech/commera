import { readFileSync } from 'node:fs';
import path from 'node:path';
import type { Browser, Locator, Page } from '@playwright/test';
import { Api } from '../lib/api';
import { login, newContext, recordVideo } from '../lib/auth';
import { PREFIX, e2eName, useCleanup } from '../lib/data';
import { ADMIN, FRESH_BASE } from '../lib/env';
import {
	blockTelemetry,
	expect,
	realProblems,
	test,
	watchPage,
} from '../lib/fixtures';

const SETTINGS = 'Commera Settings';
const STEP_KEY = 'commera:onboarding-step';
const SETUP_TIMEOUT = 180_000;
const PRODUCT_PHOTO =
	'/assets/commera/images/demo/fashion/shop/product/clothes/1.png';
const CSV_FIXTURE = path.join(
	import.meta.dirname,
	'..',
	'fixtures',
	'import-two-rows.csv',
);
const LOGO_PNG = Buffer.from(
	'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==',
	'base64',
);

type Settings = Record<string, string | number | null>;
type Onboarding = {
	brand_logo: string;
	existing_store: { price_lists: { name: string; currency: string }[] } | null;
};
type Product = {
	title: string;
	category: string;
	options: { attribute: string; values: string[] }[];
	variants: {
		option: string;
		sizes: { size: string; default_rate: number; sale_rate: number }[];
	}[];
};

const addCleanup = useCleanup();

function readSettings(api: Api) {
	return api.get<Settings>('frappe.client.get', {
		doctype: SETTINGS,
		name: SETTINGS,
	});
}

function writeSettings(api: Api, values: Settings) {
	return api.post('frappe.client.set_value', {
		doctype: SETTINGS,
		name: SETTINGS,
		fieldname: values,
	});
}

function admin(api: Api, method: string, args: Record<string, unknown> = {}) {
	return api.get<Record<string, unknown>>(`commera.api.admin.${method}`, args);
}

async function openPage(
	browser: Browser,
	role: 'admin' | 'merchant' | 'guest',
	problems: string[],
) {
	const context = await newContext(browser, role);
	addCleanup(() => context.close());
	const page = await context.newPage();
	watchPage(page, problems);
	return {
		context,
		page,
		api: Api.for(context, role === 'guest' ? '/' : '/commera'),
	};
}

function onboardingStep(page: Page, key: string) {
	return page.locator(`[data-onboarding-step="${key}"]`);
}

async function pressContinue(
	page: Page,
	from: string,
	to: string,
	label = 'Continue',
) {
	await onboardingStep(page, from).getByRole('button', { name: label }).click();
	await expect(onboardingStep(page, to)).toBeVisible();
}

async function reopenOnboarding(page: Page, api: Api) {
	const settings = await readSettings(api);
	if (settings.onboarding_completed)
		await writeSettings(api, { onboarding_completed: 0 });
	await page.goto('/commera');
	await page.evaluate((key) => localStorage.removeItem(key), STEP_KEY);
	await page.reload();
	await expect(onboardingStep(page, 'you')).toBeVisible();
	return settings;
}

async function restoreOnboarding(
	api: Api,
	settings: Settings,
	record: Onboarding,
) {
	await api.post('commera.api.admin.onboarding.save_brand', {
		brand_logo: record.brand_logo || '',
	});
	if (!(await readSettings(api)).company) return;
	await writeSettings(api, {
		store_name: settings.store_name || '',
		onboarding_completed: settings.onboarding_completed ? 1 : 0,
		...(settings.default_price_list
			? { default_price_list: settings.default_price_list }
			: {}),
	});
}

function withoutAbortedRequests(problems: string[]) {
	return realProblems(problems).filter(
		(entry) =>
			!(entry.startsWith('REQFAIL') && entry.endsWith('net::ERR_ABORTED')) &&
			!(
				entry.startsWith('CONSOLE') &&
				entry.includes('AbortError: signal is aborted')
			),
	);
}

async function finishOnboarding(page: Page, api: Api) {
	const failed = page.getByText('Store setup stopped');
	const onboarding = page.locator('[data-onboarding]');
	await expect
		.poll(
			async () => {
				if (await failed.isVisible()) return 'failed';
				return (await onboarding.count()) ? 'open' : 'home';
			},
			{ timeout: SETUP_TIMEOUT, intervals: [1_000] },
		)
		.toMatch(/^(failed|home)$/);
	if (await failed.isVisible()) {
		const { error } = await admin(api, 'onboarding.get_setup_status');
		throw new Error(`the store setup job failed: ${error}`);
	}
	await expect(page.locator('body')).toContainText('Orders');
	const guide = page.getByRole('dialog', {
		name: 'Let your agent do the work',
	});
	await checkAgentGuide(page, api, guide);
	await page.reload();
	await expect(page.locator('body')).toContainText('Orders');
	await expect(page.locator('[data-onboarding]')).toHaveCount(0);
	await expect(guide).toHaveCount(0);
}

async function checkAgentGuide(page: Page, api: Api, guide: Locator) {
	if (
		!(await page.evaluate(() => Reflect.get(window, 'mcp_settings_available')))
	)
		return;
	const settings = await admin(api, 'ai_agents.get_ai_agent_settings');
	if (!settings.enable_mcp || !settings.mcp_url) return;

	await expect(guide.locator('code:visible')).toHaveText(
		String(settings.mcp_url),
	);
	const layout = () =>
		guide.evaluate((dialog) => [
			dialog.clientHeight,
			dialog.querySelector<HTMLElement>('[aria-pressed]')?.offsetTop,
			...Array.from(dialog.querySelectorAll('li'), (step) => step.offsetTop),
		]);
	await page.evaluate(async () => {
		await document.fonts.ready;
	});
	const providers = [
		['ChatGPT', 'help.openai.com'],
		['Claude', 'support.claude.com'],
		['Antigravity', 'antigravity.google'],
	];
	const canCopy = await page.evaluate(() => window.isSecureContext);
	if (canCopy) {
		await page
			.context()
			.grantPermissions(['clipboard-write', 'clipboard-read']);
	}
	const promptLayout = await layout();
	await expect(guide.getByRole('link')).toHaveAttribute(
		'href',
		'https://docs.bwh.tech/commera',
	);
	for (const [name] of providers) {
		const option = guide.getByRole('button', { name, exact: true });
		await option.click();
		await expect(option).toHaveAttribute('aria-pressed', 'true');
		await expect(guide.getByText(new RegExp(`store to ${name}`))).toBeVisible();
		if (canCopy) {
			await guide.getByRole('button', { name: 'Copy prompt' }).click();
			await expect(guide.getByText('Prompt copied')).toBeVisible();
			const prompt = await page.evaluate(() => navigator.clipboard.readText());
			expect(prompt).toContain(`store to ${name}`);
			expect(prompt).toContain(settings.mcp_url);
			expect(prompt).toContain('https://docs.bwh.tech/commera');
		}
		expect(await layout()).toEqual(promptLayout);
	}
	if (canCopy) {
		await guide.getByRole('button', { name: 'Copy URL' }).click();
		await expect(
			guide.getByRole('button', { name: 'URL copied' }),
		).toBeVisible();
		expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(
			settings.mcp_url,
		);
	}
	await guide.getByRole('button', { name: 'Set up manually' }).click();
	const manualLayout = await layout();
	expect(manualLayout.slice(0, 2)).toEqual(promptLayout.slice(0, 2));
	for (const [name, host] of providers) {
		const option = guide.getByRole('button', { name, exact: true });
		await option.click();
		await expect(option).toHaveAttribute('aria-pressed', 'true');
		const link = guide.getByRole('link', { name: `${name} setup guide` });
		await expect(link).toHaveAttribute('href', new RegExp(`^https://${host}/`));
		expect(await layout()).toEqual(manualLayout);
	}
	await guide.getByRole('button', { name: 'Not now' }).click();
	await expect(guide).toHaveCount(0);
}

function importDialog(page: Page) {
	return page.getByRole('dialog').filter({ hasText: 'Import products' });
}

async function footerButton(dialog: Locator, name: string | RegExp) {
	const button = dialog.getByRole('button', { name });
	await expect(button).toBeEnabled();
	await button.click();
}

async function getSeededCategory(api: Api) {
	const [template] = await api.get<{ item_group: string }[]>(
		'frappe.client.get_list',
		{
			doctype: 'Item',
			filters: { has_variants: 1, disabled: 0 },
			fields: ['item_group'],
			limit_page_length: 1,
		},
	);
	return template.item_group;
}

async function addErpnextItems(adminApi: Api, itemCodes: string[]) {
	const settings = await readSettings(adminApi);
	const category = await getSeededCategory(adminApi);
	for (const itemCode of itemCodes) {
		await adminApi.post('frappe.client.insert', {
			doc: {
				doctype: 'Item',
				item_code: itemCode,
				item_name: itemCode,
				item_group: category,
				stock_uom: 'Nos',
				is_stock_item: 1,
				is_sales_item: 1,
				valuation_rate: 100,
				image: PRODUCT_PHOTO,
			},
		});
		addCleanup(() =>
			adminApi.post('frappe.client.set_value', {
				doctype: 'Item',
				name: itemCode,
				fieldname: 'disabled',
				value: 1,
			}),
		);
		await adminApi.post('frappe.client.insert', {
			doc: {
				doctype: 'Item Price',
				item_code: itemCode,
				price_list: settings.default_price_list,
				price_list_rate: 777,
			},
		});
	}
	const stockEntry = await adminApi.post<Record<string, unknown>>(
		'frappe.client.insert',
		{
			doc: {
				doctype: 'Stock Entry',
				stock_entry_type: 'Material Receipt',
				company: settings.company,
				items: itemCodes.map((itemCode) => ({
					item_code: itemCode,
					qty: 5,
					t_warehouse: settings.ecommerce_warehouse,
					basic_rate: 100,
				})),
			},
		},
	);
	await adminApi.post('frappe.client.submit', { doc: stockEntry });
}

async function archiveProducts(api: Api, itemTemplates: string[]) {
	for (const itemTemplate of itemTemplates) {
		await api.post('commera.api.admin.catalog.update_product', {
			item_template: itemTemplate,
			disabled: 1,
		});
	}
}

async function findProducts(
	api: Api,
	title: string,
	{ withOption = false } = {},
) {
	return api.get<{ name: string; item_style: string; is_published: number }[]>(
		'frappe.client.get_list',
		{
			doctype: 'Style Attribute Variant',
			filters: { display_name: withOption ? ['like', `${title}%`] : title },
			fields: ['name', 'item_style', 'is_published', 'route'],
		},
	);
}

test.describe(() => {
	test.describe.configure({ retries: 0 });

	test('a new owner onboards a fresh site with real clicks and lands on Home for good', async ({
		browser,
	}) => {
		test.skip(
			!FRESH_BASE,
			'COMMERA_FRESH_BASE names no site where setup never ran',
		);
		test.setTimeout(SETUP_TIMEOUT + 180_000);
		const storeName = e2eName('Fresh Store');
		const problems: string[] = [];
		const context = await browser.newContext({
			baseURL: FRESH_BASE,
			...recordVideo(),
		});
		await blockTelemetry(context);
		await login(context.request, ADMIN.email, ADMIN.password, FRESH_BASE);
		const page = await context.newPage();
		watchPage(page, problems);
		const api = Api.for(context, '/commera', FRESH_BASE);

		const record = (await admin(
			api,
			'onboarding.get_onboarding',
		)) as Onboarding;
		const { active_theme: theme } = await admin(api, 'theme.get_editor_data');
		const settings = await reopenOnboarding(page, api);
		addCleanup(async () => {
			await restoreOnboarding(api, settings, record);
			await context.close();
		});

		const you = onboardingStep(page, 'you');
		const fullName = you.locator('input').first();
		if (!(await fullName.inputValue()).trim()) await fullName.fill('E2E Owner');
		await pressContinue(page, 'you', 'store');

		const store = onboardingStep(page, 'store');
		await store.locator('[data-onboarding-logo-input]').setInputFiles({
			name: 'e2e-logo.png',
			mimeType: 'image/png',
			buffer: LOGO_PNG,
		});
		await expect(store.getByAltText('Your logo')).toBeVisible();
		await store.getByLabel('Store name').fill(storeName);
		const accounting = store.locator('[data-onboarding-accounting]');
		await accounting.click();
		await expect(accounting).toHaveAttribute('aria-expanded', 'true');
		await expect(store).toContainText('Chart of accounts');
		const country = store.getByRole('button', { name: 'Country (required)' });
		if ((await country.textContent())?.includes('Search countries')) {
			await country.click();
			await page.keyboard.type('India');
			await page.getByRole('option', { name: 'India', exact: true }).click();
		}

		await page.getByRole('button', { name: 'Back' }).click();
		await pressContinue(page, 'you', 'store');
		await expect(
			onboardingStep(page, 'store').getByLabel('Store name'),
		).toHaveValue(storeName);
		await pressContinue(page, 'store', 'done', 'Create store');
		await finishOnboarding(page, api);

		const addProduct = page.getByRole('button', {
			name: 'Add product',
			exact: true,
		});
		await expect(
			page
				.locator('[data-task="products"]')
				.getByRole('button', { name: 'Add product' }),
		).toBeVisible();
		// The hero's next step and the products task card.
		await expect(addProduct).toHaveCount(2);
		await expect(
			page.getByRole('button', { name: 'Import products' }),
		).toHaveCount(0);

		await expect(
			page.getByRole('heading', { name: 'Set up your store' }),
		).toBeVisible();
		await expect(page.getByText('Needed to sell')).toHaveCount(0);
		const shipping = page.locator('[data-task="shipping"]');
		await shipping.hover();
		await shipping.getByRole('button', { name: 'Dismiss card' }).click();
		await expect(shipping).toHaveCount(0);
		await page.getByRole('button', { name: 'Show 1 dismissed' }).click();
		await expect(shipping).toBeVisible();

		const saved = await readSettings(api);
		expect(saved).toMatchObject({
			store_name: storeName,
			onboarding_completed: 1,
		});
		expect(saved.company).toBeTruthy();
		const after = (await admin(api, 'onboarding.get_onboarding')) as Onboarding;
		expect(after.brand_logo).toBeTruthy();
		expect((await admin(api, 'theme.get_editor_data')).active_theme).toBe(
			theme,
		);
		expect(withoutAbortedRequests(problems)).toEqual([]);
	});
});

test('an ERPNext site onboards onto its own company, price list and warehouse', async ({
	browser,
}) => {
	const problems: string[] = [];
	const { page, api } = await openPage(browser, 'admin', problems);
	const storeName = e2eName('ERPNext Store');
	const priceListName = e2eName('Selling');

	const record = (await admin(api, 'onboarding.get_onboarding')) as Onboarding;
	expect(
		record.existing_store,
		'a seeded site is onboarded as an existing ERPNext store',
	).toBeTruthy();
	const before = await readSettings(api);
	const priceList = await api.post<{ name: string }>('frappe.client.insert', {
		doc: {
			doctype: 'Price List',
			price_list_name: priceListName,
			currency: 'INR',
			selling: 1,
			enabled: 1,
		},
	});
	addCleanup(() =>
		api.post('frappe.client.set_value', {
			doctype: 'Price List',
			name: priceList.name,
			fieldname: 'enabled',
			value: 0,
		}),
	);
	const settings = await reopenOnboarding(page, api);
	addCleanup(() => restoreOnboarding(api, settings, record));

	await pressContinue(page, 'you', 'store');
	const store = onboardingStep(page, 'store');
	await store.getByLabel('Store name').fill(storeName);
	const accounting = store.locator('[data-onboarding-accounting]');
	if ((await accounting.getAttribute('aria-expanded')) !== 'true')
		await accounting.click();
	await store.getByRole('button', { name: 'Price list' }).click();
	await page.getByRole('option', { name: priceListName }).click();
	await pressContinue(page, 'store', 'done', 'Connect store');
	await finishOnboarding(page, api);

	const saved = await readSettings(api);
	expect(saved).toMatchObject({
		store_name: storeName,
		company: before.company,
		default_price_list: priceListName,
		onboarding_completed: 1,
	});
	const warehouse = await api.get<{ company: string }>(
		'frappe.client.get_value',
		{
			doctype: 'Warehouse',
			filters: saved.ecommerce_warehouse,
			fieldname: 'company',
		},
	);
	expect(warehouse.company).toBe(before.company);
	expect(withoutAbortedRequests(problems)).toEqual([]);
});

test('ERPNext items import as drafts, publish with one click and sell on the storefront', async ({
	browser,
}) => {
	test.setTimeout(180_000);
	const problems: string[] = [];
	const { page, api } = await openPage(browser, 'admin', problems);
	const adminApi = api;
	const itemCodes = [e2eName('ERP-A'), e2eName('ERP-B')];
	await addErpnextItems(adminApi, itemCodes);

	await page.goto('/commera/products');
	await page.getByRole('button', { name: 'Import' }).first().click();
	const dialog = importDialog(page);
	await dialog.getByRole('button', { name: /ERPNext/ }).click();
	await footerButton(dialog, 'Continue');
	const selectionToggle = dialog.getByRole('button', {
		name: /^(Select all|Clear selection)$/,
	});
	await expect(selectionToggle).toBeEnabled();
	for (let attempt = 0; attempt < 2; attempt++) {
		if (/\b0 of \d+ selected/.test((await dialog.textContent()) ?? '')) break;
		const label = await selectionToggle.textContent();
		await selectionToggle.click();
		await expect(selectionToggle).not.toHaveText(label ?? '');
	}
	await expect(dialog).toContainText(/\b0 of \d+ selected/);
	await dialog.getByPlaceholder('Search items').fill(PREFIX);
	for (const itemCode of itemCodes) {
		await expect(
			dialog.getByText(itemCode, { exact: true }).first(),
		).toBeVisible();
	}
	for (const itemCode of itemCodes) {
		await expect(async () => {
			await dialog
				.getByRole('row')
				.filter({ hasText: itemCode })
				.getByRole('checkbox')
				.check({ timeout: 2_000 });
		}).toPass();
	}
	await footerButton(dialog, 'Import 2 items');
	await expect(dialog).toContainText('2 products added, not published yet', {
		timeout: 60_000,
	});

	const drafts = (
		await Promise.all(
			itemCodes.map((itemCode) => findProducts(adminApi, itemCode)),
		)
	).flat();
	addCleanup(() => archiveProducts(api, itemCodes));
	expect(drafts.map((row) => row.item_style).sort()).toEqual(
		[...itemCodes].sort(),
	);
	expect(drafts.every((row) => row.is_published === 0)).toBe(true);

	await dialog.getByRole('button', { name: 'Publish all' }).click();
	await expect(dialog).toContainText('2 products published');
	const published = (
		await Promise.all(
			itemCodes.map((itemCode) => findProducts(adminApi, itemCode)),
		)
	).flat();
	expect(published.every((row) => row.is_published === 1)).toBe(true);

	const shopper = await openPage(browser, 'guest', problems);
	const [product] = await findProducts(adminApi, itemCodes[0]);
	await shopper.page.goto(
		`/products/${(product as unknown as { route: string }).route}`,
	);
	await expect(
		shopper.page.getByRole('heading', { level: 1, name: itemCodes[0] }),
	).toBeVisible();
	const addToCart = shopper.page
		.getByRole('button', { name: /^(Add to cart|Added)$/ })
		.first();
	await addToCart.click();
	await expect(addToCart).toHaveAccessibleName('Added');
	await expect
		.poll(async () => {
			const cart = await shopper.api.get<{
				lines: { variant: { item_code: string } }[];
			} | null>('commera.api.storefront.browser_cart.get_server_cart');
			return cart?.lines.map((line) => line.variant.item_code) ?? [];
		})
		.toContain(itemCodes[0]);
	expect(withoutAbortedRequests(problems)).toEqual([]);
});

test('a spreadsheet import creates the product with its sizes', async ({
	browser,
}) => {
	test.setTimeout(180_000);
	const problems: string[] = [];
	const { page, api } = await openPage(browser, 'admin', problems);
	const title = e2eName('Hold Tee');
	const csv = readFileSync(CSV_FIXTURE, 'utf8')
		.replaceAll('E2E Hold Tee', title)
		.replaceAll('Tops', await getSeededCategory(api));

	await page.goto('/commera/products');
	await page.getByRole('button', { name: 'Import' }).first().click();
	const dialog = importDialog(page);
	const spreadsheet = dialog.getByRole('button', { name: /Spreadsheet/ });
	const upload = dialog.getByRole('heading', {
		name: 'Upload your product file',
	});
	await expect(spreadsheet.or(upload)).toBeVisible();
	if (await spreadsheet.isVisible()) {
		await spreadsheet.click();
		await footerButton(dialog, 'Continue');
	}
	await dialog.locator('input[type="file"]').setInputFiles({
		name: 'import-two-rows.csv',
		mimeType: 'text/csv',
		buffer: Buffer.from(csv),
	});
	await footerButton(dialog, 'Continue');
	await footerButton(dialog, 'Continue');
	await footerButton(dialog, 'Skip photos');
	await footerButton(dialog, /^Import 1 product \(2 variants\)$/);
	await expect(dialog).toContainText('1 product added, not published yet', {
		timeout: 60_000,
	});

	const rows = await findProducts(api, title, { withOption: true });
	addCleanup(() =>
		archiveProducts(api, [...new Set(rows.map((row) => row.item_style))]),
	);
	expect(rows).toHaveLength(1);
	const product = await api.get<Product>(
		'commera.api.admin.catalog.get_product',
		{
			item_template: rows[0].item_style,
		},
	);
	expect(product.title).toBe(title);
	expect(
		product.variants
			.flatMap((variant) => variant.sizes.map((row) => row.size))
			.sort(),
	).toEqual(['L', 'M']);
	expect(realProblems(problems)).toEqual([]);
});

test('the owner adds a collection, an attribute and a product from the option and size grid', async ({
	browser,
}) => {
	test.setTimeout(180_000);
	const problems: string[] = [];
	const { page, api } = await openPage(browser, 'admin', problems);
	const collection = e2eName('Collection');
	const attribute = `${PREFIX}Fabric`;
	const title = e2eName('Tee');
	const category = await getSeededCategory(api);

	await page.goto('/commera/collections');
	await page.getByRole('button', { name: 'Create collection' }).click();
	const collectionDialog = page.getByRole('dialog', { name: 'New collection' });
	await collectionDialog
		.getByRole('textbox', { name: /^Title/ })
		.fill(collection);
	await collectionDialog
		.getByRole('button', { name: 'Add collection' })
		.click();
	await expect(page.locator('body')).toContainText(collection);
	const collections = await api.get<{ label: string; value: string }[]>(
		'commera.api.admin.catalog.get_collections',
	);
	const added = collections.find((row) => row.label === collection);
	expect(added).toBeTruthy();
	addCleanup(() =>
		api.post('commera.api.admin.catalog.delete_collection', {
			collection: added?.value,
		}),
	);

	await page.goto('/commera/attributes');
	await page.getByRole('button', { name: 'New option' }).click();
	const attributeInputs = page.getByRole('dialog').locator('input');
	await attributeInputs.nth(0).fill(attribute);
	await attributeInputs.nth(1).fill('Linen, Denim');
	await page
		.getByRole('dialog')
		.getByRole('button', { name: 'Create option' })
		.click();
	await expect
		.poll(async () => {
			const attributes = await api.get<
				{ name: string; values: { value: string }[] }[]
			>('commera.api.admin.catalog.get_attributes');
			return attributes
				.find((row) => row.name === attribute)
				?.values.map((row) => row.value);
		})
		.toEqual(['Linen', 'Denim']);
	addCleanup(() =>
		api.post('frappe.client.set_value', {
			doctype: 'Item Attribute',
			name: attribute,
			fieldname: 'disabled',
			value: 1,
		}),
	);

	await page.goto('/commera/products');
	await page.getByRole('button', { name: 'Add product' }).first().click();
	const dialog = page.getByRole('dialog', { name: 'Add product' });
	await dialog.getByRole('textbox', { name: /^Title/ }).fill(title);
	await dialog
		.getByRole('spinbutton', { name: 'Price (required)', exact: true })
		.fill('999');
	await dialog.getByRole('button', { name: 'Add discounted price' }).click();
	await dialog
		.getByRole('spinbutton', {
			name: 'Discounted price',
			exact: true,
		})
		.first()
		.fill('799');
	await dialog
		.locator('div')
		.filter({ has: page.locator('label', { hasText: /^Category/ }) })
		.last()
		.getByRole('button')
		.first()
		.click();
	await page.getByPlaceholder('Search categories').fill(category);
	await page
		.getByRole('option', { name: new RegExp(`^${category}`) })
		.first()
		.click();

	const pickValues = async (option: string, values: string[]) => {
		await dialog.getByRole('button', { name: option, exact: true }).click();
		const list = page.getByRole('listbox');
		for (const value of values)
			await list.getByRole('option', { name: value, exact: true }).click();
		await page.keyboard.press('Escape');
		await expect(list).toHaveCount(0);
	};
	await dialog.getByRole('button', { name: 'Color', exact: true }).click();
	await expect(
		dialog.getByRole('button', { name: 'Remove Color' }),
	).toBeVisible();
	await pickValues('Color', ['Red', 'Blue']);
	await dialog.getByRole('button', { name: /^(Add option|Other)$/ }).click();
	await page.keyboard.type(attribute);
	await page
		.getByRole('listbox')
		.getByRole('option', { name: attribute, exact: true })
		.click();
	await pickValues(attribute, ['Linen', 'Denim']);
	await expect(dialog).toContainText('4 variants');
	await dialog.getByRole('button', { name: 'Add product' }).click();

	await expect(page).toHaveURL(/\/commera\/products\/[^/?#]+$/);
	const itemTemplate = decodeURIComponent(page.url().split('/').pop() || '');
	addCleanup(() => archiveProducts(api, [itemTemplate]));
	await page.waitForLoadState('networkidle');
	await page.reload();
	await expect(page.locator('body')).toContainText(title);

	const product = await api.get<Product>(
		'commera.api.admin.catalog.get_product',
		{
			item_template: itemTemplate,
		},
	);
	expect(product.title).toBe(title);
	expect(product.category).toBe(category);
	expect(product.options).toEqual([
		{ attribute: 'Color', values: ['Red', 'Blue'] },
		{ attribute, values: ['Linen', 'Denim'] },
	]);
	const items = product.variants.flatMap((variant) => variant.sizes);
	expect(items).toHaveLength(4);
	expect(
		items.every((item) => item.sale_rate === 799 && item.default_rate === 999),
	).toBe(true);
	expect(withoutAbortedRequests(problems)).toEqual([]);
});

test('a merchant runs the ERPNext import', async ({ browser }) => {
	test.setTimeout(120_000);
	const problems: string[] = [];
	const adminApi = (await openPage(browser, 'admin', problems)).api;
	const { api } = await openPage(browser, 'merchant', problems);
	const itemCode = e2eName('ERP-Merchant');
	await addErpnextItems(adminApi, [itemCode]);
	addCleanup(() => archiveProducts(adminApi, [itemCode]));

	const { job_id: jobId } = await api.post<{ job_id: string }>(
		'commera.api.admin.erpnext_import.start_erpnext_import',
		{ item_codes: [itemCode] },
	);
	await expect
		.poll(
			async () =>
				(
					await api.get<{ status: string }>(
						'commera.api.admin.erpnext_import.get_erpnext_import_status',
						{ job_id: jobId },
					)
				).status,
			{ timeout: 60_000 },
		)
		.toMatch(/^(done|failed)$/);
	const status = await api.get<{ created: number; failed: unknown[] }>(
		'commera.api.admin.erpnext_import.get_erpnext_import_status',
		{ job_id: jobId },
	);
	expect(status.failed).toEqual([]);
	expect(status.created).toBe(1);
});

test('a merchant adds a product', async ({ browser }) => {
	const problems: string[] = [];
	const adminApi = (await openPage(browser, 'admin', problems)).api;
	const { api } = await openPage(browser, 'merchant', problems);
	const product = await api.post<{ name: string }>(
		'commera.api.admin.catalog.create_product',
		{
			title: e2eName('Merchant Tee'),
			category: await getSeededCategory(adminApi),
			options: [
				{ attribute: 'Color', values: ['Red'] },
				{ attribute: 'Size', values: ['M'] },
			],
			price: 999,
			sale_price: 799,
		},
	);
	addCleanup(() => archiveProducts(adminApi, [product.name]));
	expect(product.name).toBeTruthy();

	const created = await api.get<Product>(
		'commera.api.admin.catalog.get_product',
		{ item_template: product.name },
	);
	expect(created.options).toEqual([
		{ attribute: 'Color', values: ['Red'] },
		{ attribute: 'Size', values: ['M'] },
	]);
	const items = created.variants.flatMap((variant) => variant.sizes);
	expect(items).toHaveLength(1);
	expect(items[0]).toMatchObject({ default_rate: 999, sale_rate: 799 });
	expect(withoutAbortedRequests(problems)).toEqual([]);
});
