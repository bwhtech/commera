import type { BrowserContext } from '@playwright/test';
import { Api } from '../lib/api';
import { newContext } from '../lib/auth';
import { useCleanup } from '../lib/data';
import { expect, realProblems, test, watchPage } from '../lib/fixtures';
import {
	createShopper,
	disableShopper,
	getNames,
	placeCodOrder,
	removeOrder,
	signInShopper,
} from '../lib/orders';
import { withSettings } from '../lib/settings';
import { SHOP } from '../lib/storefront';

const ITEM = 'SOLID-CUTAWAY-SHIRT-GRE-L';
const LAST_UNIT_ITEM = 'KNIT-CARDIGAN-PUR-XL';

test.describe('order handling', () => {
	test.describe.configure({ timeout: 180_000 });
	let admin: BrowserContext;
	let adminApi: Api;
	const orders: string[] = [];
	const users: string[] = [];
	const cleanup = useCleanup();

	test.beforeAll(async ({ browser }) => {
		admin = await newContext(browser, 'admin');
		adminApi = Api.for(admin);
		cleanup(() => admin.close());
		cleanup(async () => {
			for (const user of users) await disableShopper(adminApi, user);
			for (const order of orders) await removeOrder(adminApi, order);
		});
	});

	async function newShopper(label: string) {
		const email = await createShopper(
			adminApi,
			`${label}-${test.info().retry}`,
		);
		users.push(email);
		return email;
	}

	test('the merchant confirms, packs, ships, and delivers a cash on delivery order, and the shopper sees it delivered', async ({
		browser,
	}) => {
		const shopper = await signInShopper(browser, await newShopper('deliver'));
		const orderName = await placeCodOrder(shopper, ITEM);
		orders.push(orderName);

		const merchant = await newContext(browser, 'merchant');
		const page = await merchant.newPage();
		const problems: string[] = [];
		watchPage(page, problems);
		await page.goto(`/commera/orders/${orderName}`);
		await page.getByRole('button', { name: 'Confirm order' }).click();
		await page.getByRole('button', { name: 'Start packing' }).click();
		await page.getByRole('button', { name: 'Ship package 1' }).click();
		await page.getByRole('button', { name: 'Mark as delivered' }).click();
		const dialog = page.getByRole('dialog', { name: 'Mark as delivered' });
		await dialog.getByRole('button', { name: 'Mark as delivered' }).click();
		await expect(dialog).toBeHidden();
		await expect(
			page.locator('section[aria-label="Payment"]').getByText('Paid').first(),
		).toBeVisible();
		expect(realProblems(problems)).toEqual([]);

		const shopperPage = await shopper.context.newPage();
		await shopperPage.goto(
			`${SHOP}/account/orders/detail?order_id=${orderName}`,
		);
		await expect(
			shopperPage.getByRole('heading', { name: /^Delivered/ }),
		).toBeVisible();
	});

	test('the orders, customers, and sales pages open after a refund', async ({
		browser,
	}) => {
		const shopper = await signInShopper(browser, await newShopper('refund'));
		const orderName = await placeCodOrder(shopper, ITEM);
		orders.push(orderName);
		await adminApi.post('commera.api.admin.orders.confirm_order', {
			sales_order: orderName,
		});
		await adminApi.post('commera.api.admin.fulfilment.fulfil_items', {
			sales_order: orderName,
		});
		const [deliveryNote] = await getNames(adminApi, 'Delivery Note', [
			['Delivery Note Item', 'against_sales_order', '=', orderName],
		]);
		const { grand_total, rounded_total } = await adminApi.post<{
			grand_total: number;
			rounded_total: number;
		}>('frappe.client.get', { doctype: 'Sales Order', name: orderName });
		const total = rounded_total || grand_total;
		await adminApi.post('commera.api.admin.fulfilment.mark_package_delivered', {
			sales_order: orderName,
			delivery_note: deliveryNote,
			collected: 'cash',
			amount: total,
		});
		await adminApi.post('commera.api.admin.refunds.create_order_refund', {
			order_id: orderName,
			amount: total,
		});

		const merchant = await newContext(browser, 'merchant');
		const page = await merchant.newPage();
		const problems: string[] = [];
		watchPage(page, problems);
		await page.goto(`/commera/orders/${orderName}`);
		await expect(page.locator('section[aria-label="Payment"]')).toContainText(
			'Refunded',
		);
		await page.goto('/commera/orders');
		await expect(
			page.locator(`a[href*="/commera/orders/${orderName}"]`).first(),
		).toBeVisible();
		await page.goto('/commera/customers');
		await expect(
			page.locator('a[href*="/commera/customers/"]').first(),
		).toBeVisible();
		for (const path of ['/commera/analytics/sales', '/commera']) {
			await page.goto(path);
			await page.waitForLoadState('networkidle');
		}
		expect(realProblems(problems)).toEqual([]);
	});

	test('a cash on delivery fee works before a charge account is chosen', async ({
		browser,
	}) => {
		test.fail(true, 'the order is refused until a charge account is set');
		const shopper = await signInShopper(browser, await newShopper('cod-fee'));
		await withSettings(
			adminApi,
			{
				charge_account_head: '',
				cod_charge: 49,
				cod_charge_applicable_below: 100_000,
			},
			async () => {
				orders.push(await placeCodOrder(shopper, ITEM));
			},
		);
	});

	test('two shoppers cannot both buy the last unit', async ({ browser }) => {
		test.fail(true, 'an unconfirmed order does not hold its stock');
		const first = await signInShopper(browser, await newShopper('last-one'));
		const second = await signInShopper(browser, await newShopper('last-two'));
		const { actual_qty: quantity } = await adminApi.post<{
			actual_qty: number;
		}>('frappe.client.get_value', {
			doctype: 'Bin',
			filters: { item_code: LAST_UNIT_ITEM, actual_qty: ['>', 0] },
			fieldname: 'actual_qty',
		});
		const setStock = (from: number, to: number) =>
			adminApi.post('commera.api.admin.inventory.set_stock', {
				counts: [
					{ item_code: LAST_UNIT_ITEM, expected_quantity: from, quantity: to },
				],
			});

		await setStock(quantity, 1);
		try {
			orders.push(await placeCodOrder(first, LAST_UNIT_ITEM));
			const secondOrder = await placeCodOrder(second, LAST_UNIT_ITEM).catch(
				() => null,
			);
			if (secondOrder) orders.push(secondOrder);
			expect(secondOrder).toBeNull();
		} finally {
			await setStock(1, quantity);
		}
	});
});
