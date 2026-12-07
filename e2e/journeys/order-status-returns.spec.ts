import type { Browser, BrowserContext, Page } from '@playwright/test';
import { Api } from '../lib/api';
import { newContext } from '../lib/auth';
import { useCleanup } from '../lib/data';
import { expect, realProblems, test, watchPage } from '../lib/fixtures';
import {
	deliver,
	getDeliveryNotes,
	getInvoices,
	getOrder,
	getRefunds,
	retireOrder,
	submitDoc,
	waitForInvoice,
	waitForStatus,
} from '../lib/fulfilment';
import {
	type Shopper,
	TEST_GATEWAY,
	createShopper,
	placeCodOrder,
	placePaidOrder,
	setTestGateway,
	signInShopper,
} from '../lib/orders';

const ITEM = 'SOLID-CUTAWAY-SHIRT-GRA-L';
const REASON = 'Wrong Size';

test.describe('order status and returns', () => {
	test.describe.configure({ timeout: 240_000 });
	let admin: BrowserContext;
	let adminApi: Api;
	let merchant: BrowserContext;
	let merchantApi: Api;
	const orders: string[] = [];
	const users: string[] = [];
	const shoppers: Shopper[] = [];
	const cleanup = useCleanup();

	test.beforeAll(async ({ browser }) => {
		admin = await newContext(browser, 'admin');
		adminApi = Api.for(admin);
		merchant = await newContext(browser, 'merchant');
		merchantApi = Api.for(merchant);
		cleanup(() => admin.close());
		cleanup(() => merchant.close());
		await setTestGateway(adminApi, true);
		cleanup(async () => {
			await setTestGateway(adminApi, false);
			for (const shopper of shoppers) await shopper.context.close();
			for (const user of users)
				await adminApi.post('frappe.client.set_value', {
					doctype: 'User',
					name: user,
					fieldname: 'enabled',
					value: 0,
				});
			for (const order of orders) await retireOrder(adminApi, order);
		});
	});

	async function newShopper(browser: Browser, label: string) {
		const email = await createShopper(
			adminApi,
			`${label}-${test.info().retry}`,
		);
		users.push(email);
		const shopper = await signInShopper(browser, email);
		shoppers.push(shopper);
		return shopper;
	}

	async function placeOrder(
		shopper: Shopper,
		payment: 'COD' | 'paid',
		qty = 1,
	) {
		const orderName =
			payment === 'COD'
				? await placeCodOrder(shopper, ITEM, qty)
				: await placePaidOrder(shopper, ITEM, TEST_GATEWAY, qty);
		orders.push(orderName);
		if (payment === 'COD')
			await merchantApi.post('commera.api.admin.orders.confirm_order', {
				sales_order: orderName,
			});
		await waitForStatus(adminApi, orderName, 'Order Received');
		return orderName;
	}

	async function deliverCodOrder(orderName: string) {
		await deliver(adminApi, orderName);
		await waitForStatus(adminApi, orderName, 'Delivered');
		await waitForInvoice(adminApi, orderName);
	}

	async function openDashboard() {
		const page = await merchant.newPage();
		const problems: string[] = [];
		watchPage(page, problems);
		return { page, problems };
	}

	async function expectDashboard(
		page: Page,
		orderName: string,
		state: string,
		payment?: string,
	) {
		await page.goto('/commera/orders');
		await page.getByPlaceholder('Search orders').fill(orderName);
		const row = page.locator(`a[href$="/commera/orders/${orderName}"]`);
		await expect(row).toHaveCount(1);
		await expect(row).toContainText(state);
		if (payment) await expect(row).toContainText(payment);

		await page.goto(`/commera/orders/${orderName}`);
		const items = page
			.locator('section')
			.filter({ has: page.getByRole('heading', { name: 'Items' }) });
		await expect(items.getByText(state, { exact: true })).toBeVisible();
	}

	async function expectShopperSees(
		shopper: Shopper,
		orderName: string,
		stage: string,
	) {
		const page = await shopper.context.newPage();
		const problems: string[] = [];
		watchPage(page, problems);
		await page.goto('/account/orders');
		const row = page
			.getByRole('link')
			.filter({ hasText: `Order ${orderName}` });
		await expect(row).toContainText(stage);
		await row.click();
		await page.waitForURL(/\/account\/orders\/detail/);
		await expect(page.getByText(stage, { exact: true }).first()).toBeVisible();
		await page.close();
		expect(realProblems(problems)).toEqual([]);
	}

	async function recordMoney(label: string, orderName: string) {
		const order = await getOrder(adminApi, orderName);
		const charge = (kind: string) =>
			order.taxes
				.filter((row) => row.commera_cart_charge === kind)
				.reduce((sum, row) => sum + row.tax_amount, 0);
		const creditNotes = await adminApi.post<
			{ name: string; grand_total: number }[]
		>('frappe.client.get_list', {
			doctype: 'Sales Invoice',
			filters: [
				['Sales Invoice Item', 'sales_order', '=', orderName],
				['is_return', '=', 1],
				['docstatus', '=', 1],
			],
			fields: ['name', 'grand_total'],
		});
		const refunds = await getRefunds(adminApi, orderName);
		test.info().annotations.push({
			type: 'money',
			description: JSON.stringify({
				label,
				order: orderName,
				payment: order.custom_ecommerce_payment_mode,
				items: order.items.map(
					(item) => `${item.qty} x ${item.item_code} @ ${item.rate}`,
				),
				total: order.total,
				discount: order.discount_amount,
				shipping: charge('delivery') + charge('shipping_rule'),
				cod_fee: charge('cod'),
				grand_total: order.rounded_total || order.grand_total,
				credited: creditNotes.map((note) => note.grand_total),
				refunded: refunds.map((refund) => refund.paid_amount),
			}),
		});
	}

	function returnItems(shopper: Shopper, orderName: string, qty?: number) {
		return shopper.api.post('commera.api.return.return_items', {
			sales_order_id: orderName,
			items: [{ item_code: ITEM, qty, reason: REASON }],
		});
	}

	async function submitReturn(orderName: string) {
		const returnNotes = await getDeliveryNotes(adminApi, orderName, 1);
		expect(returnNotes).toHaveLength(1);
		await submitDoc(adminApi, 'Delivery Note', returnNotes[0]);
		return returnNotes[0];
	}

	async function getQty(doctype: string, name: string) {
		const doc = await adminApi.post<{ items: { qty: number }[] }>(
			'frappe.client.get',
			{ doctype, name },
		);
		return doc.items.reduce((sum, item) => sum + item.qty, 0);
	}

	async function getCreditedQty(orderName: string) {
		const creditNotes = await getInvoices(adminApi, orderName, 1);
		expect(creditNotes).toHaveLength(1);
		return getQty('Sales Invoice', creditNotes[0]);
	}

	async function openOrderPage(shopper: Shopper, orderName: string) {
		const page = await shopper.context.newPage();
		const problems: string[] = [];
		watchPage(page, problems);
		await page.goto(
			`/account/orders/detail?order_id=${encodeURIComponent(orderName)}`,
		);
		return { page, problems };
	}

	async function openRefundDialog(page: Page) {
		await page.getByRole('button', { name: 'More actions' }).click();
		await page.getByRole('menuitem', { name: 'Refund' }).click();
		return page.getByRole('dialog', { name: 'Refund this order' });
	}

	async function placeDeliveredCodOrder(shopper: Shopper, qty = 1) {
		const orderName = await placeOrder(shopper, 'COD', qty);
		await deliverCodOrder(orderName);
		return orderName;
	}

	function refund(orderName: string, amount?: number) {
		return merchantApi.post('commera.api.orders.create_refund_payment_entry', {
			order_id: orderName,
			amount,
		});
	}

	test('a delivered cash on delivery order reads fulfilled for the merchant and the shopper', async ({
		browser,
	}) => {
		const shopper = await newShopper(browser, 'status-cod');
		const orderName = await placeOrder(shopper, 'COD');
		const { page, problems } = await openDashboard();
		await expectDashboard(page, orderName, 'To fulfil', 'Cash on delivery');
		await expectShopperSees(shopper, orderName, 'To fulfil');

		await deliverCodOrder(orderName);
		const order = await getOrder(adminApi, orderName);
		expect(order.status).toBe('Completed');
		expect(order.per_delivered).toBe(100);
		await expectDashboard(page, orderName, 'Fulfilled', 'Paid');
		await expectShopperSees(shopper, orderName, 'Fulfilled');
		await recordMoney('COD delivered', orderName);
		expect(realProblems(problems)).toEqual([]);
	});

	test('a delivered paid order reads fulfilled for the merchant and the shopper', async ({
		browser,
	}) => {
		const shopper = await newShopper(browser, 'status-paid');
		const orderName = await placeOrder(shopper, 'paid');
		const { page, problems } = await openDashboard();
		await expectDashboard(page, orderName, 'To fulfil', 'Paid');
		await expectShopperSees(shopper, orderName, 'To fulfil');

		await deliver(adminApi, orderName);
		await waitForStatus(adminApi, orderName, 'Delivered');
		const order = await getOrder(adminApi, orderName);
		expect(order.status).toBe('Completed');
		expect(await getInvoices(adminApi, orderName, 0)).toHaveLength(1);
		await expectDashboard(page, orderName, 'Fulfilled', 'Paid');
		await expectShopperSees(shopper, orderName, 'Fulfilled');
		expect(realProblems(problems)).toEqual([]);
	});

	test('a split delivery reads part fulfilled, then fulfilled', async ({
		browser,
	}) => {
		const shopper = await newShopper(browser, 'status-split');
		const orderName = await placeOrder(shopper, 'COD', 2);
		const { page, problems } = await openDashboard();

		await deliver(adminApi, orderName, 1);
		await waitForStatus(adminApi, orderName, 'Partially Shipped');
		let order = await getOrder(adminApi, orderName);
		expect(order.per_delivered).toBe(50);
		expect(await getInvoices(adminApi, orderName, 0)).toHaveLength(0);
		await expectDashboard(page, orderName, 'Partly fulfilled');
		await expectShopperSees(shopper, orderName, 'Partly fulfilled');

		await deliverCodOrder(orderName);
		order = await getOrder(adminApi, orderName);
		expect(order.per_delivered).toBe(100);
		expect(order.status).toBe('Completed');
		expect(await getDeliveryNotes(adminApi, orderName, 0)).toHaveLength(2);
		await expectDashboard(page, orderName, 'Fulfilled', 'Paid');
		await expectShopperSees(shopper, orderName, 'Fulfilled');
		expect(realProblems(problems)).toEqual([]);
	});

	test('cancelling the delivery note puts the order back to be fulfilled', async ({
		browser,
	}) => {
		const shopper = await newShopper(browser, 'status-undo');
		const orderName = await placeOrder(shopper, 'paid');
		const { page, problems } = await openDashboard();

		const deliveryNote = await deliver(adminApi, orderName);
		await waitForStatus(adminApi, orderName, 'Delivered');
		await expectDashboard(page, orderName, 'Fulfilled');
		await adminApi.post('frappe.client.cancel', {
			doctype: 'Delivery Note',
			name: deliveryNote,
		});
		await waitForStatus(adminApi, orderName, 'Order Received');
		const order = await getOrder(adminApi, orderName);
		expect(order.per_delivered).toBe(0);
		expect(order.status).toBe('To Deliver');
		await expectDashboard(page, orderName, 'To fulfil');
		await expectShopperSees(shopper, orderName, 'To fulfil');
		expect(realProblems(problems)).toEqual([]);
	});

	test('a shopper returns a delivered cash on delivery order in full', async ({
		browser,
	}) => {
		const shopper = await newShopper(browser, 'return-full');
		const orderName = await placeDeliveredCodOrder(shopper);

		const { page, problems } = await openOrderPage(shopper, orderName);
		await page.getByRole('button', { name: 'Return items' }).click();
		const form = page.locator('form').filter({
			has: page.getByRole('heading', { name: 'Choose items to return' }),
		});
		await form.getByRole('checkbox').check();
		await form
			.getByRole('combobox', { name: 'Reason for return' })
			.selectOption({ label: REASON });
		await form.getByRole('button', { name: 'Request return' }).dblclick();
		await expect(
			page.getByText('Your return request is being processed.'),
		).toBeVisible();
		await expect(
			page.getByRole('button', { name: 'Return items' }),
		).toBeHidden();

		const returnNote = await submitReturn(orderName);
		expect(await getQty('Delivery Note', returnNote)).toBe(-1);
		expect(await getCreditedQty(orderName)).toBe(-1);
		await waitForStatus(adminApi, orderName, 'Returned');

		const dashboard = await openDashboard();
		await expectDashboard(dashboard.page, orderName, 'Returned');
		await expectShopperSees(shopper, orderName, 'Returned');
		await recordMoney('COD full return', orderName);
		expect(realProblems(problems)).toEqual([]);
		expect(realProblems(dashboard.problems)).toEqual([]);
	});

	test('a shopper returns one of two delivered units', async ({ browser }) => {
		const shopper = await newShopper(browser, 'return-part');
		const orderName = await placeDeliveredCodOrder(shopper, 2);

		await returnItems(shopper, orderName, 1);
		const returnNote = await submitReturn(orderName);
		expect(await getQty('Delivery Note', returnNote)).toBe(-1);
		expect(await getCreditedQty(orderName)).toBe(-1);
		await waitForStatus(adminApi, orderName, 'Partially Returned');
		await recordMoney('COD partial return, 1 of 2', orderName);

		const { state } = await merchantApi.post<{ state: { label: string } }>(
			'commera.api.admin.orders.get_order',
			{ sales_order: orderName },
		);
		const [secondReturn] = await Promise.allSettled([
			returnItems(shopper, orderName, 1),
		]);
		test.info().annotations.push({
			type: 'partial-return',
			description: JSON.stringify({
				stage: state.label,
				second_unit:
					secondReturn.status === 'fulfilled'
						? 'accepted'
						: String(secondReturn.reason),
			}),
		});
	});

	test('two return requests at once raise one return', async ({ browser }) => {
		const shopper = await newShopper(browser, 'return-twice');
		const orderName = await placeDeliveredCodOrder(shopper);

		const results = await Promise.allSettled([
			returnItems(shopper, orderName),
			returnItems(shopper, orderName),
		]);
		expect(
			results.filter((result) => result.status === 'fulfilled'),
		).toHaveLength(1);
		expect(await getDeliveryNotes(adminApi, orderName, 1)).toHaveLength(1);
	});

	test('a return of more units than were delivered is refused', async ({
		browser,
	}) => {
		const shopper = await newShopper(browser, 'return-excess');
		const orderName = await placeDeliveredCodOrder(shopper);

		await expect(returnItems(shopper, orderName, 2)).rejects.toThrow(
			/Return between 1 and 1/,
		);
		expect(await getDeliveryNotes(adminApi, orderName, 1)).toHaveLength(0);
	});

	test('an undelivered or cancelled order cannot be returned', async ({
		browser,
	}) => {
		const shopper = await newShopper(browser, 'return-early');
		const undelivered = await placeOrder(shopper, 'COD');
		await expect(returnItems(shopper, undelivered)).rejects.toThrow(
			/not delivered yet/,
		);

		const cancelled = await placeOrder(shopper, 'COD');
		const { page, problems } = await openOrderPage(shopper, cancelled);
		await page.getByRole('button', { name: 'Cancel order' }).click();
		await page.getByRole('button', { name: 'Yes, cancel it' }).click();
		await expect(
			page.getByText('Cancelled', { exact: true }).first(),
		).toBeVisible();
		await expect(
			page.getByRole('button', { name: 'Return items' }),
		).toBeHidden();
		expect((await getOrder(adminApi, cancelled)).docstatus).toBe(2);
		await expect(returnItems(shopper, cancelled)).rejects.toThrow(
			/not delivered yet/,
		);

		for (const orderName of [undelivered, cancelled])
			expect(await getDeliveryNotes(adminApi, orderName, 1)).toHaveLength(0);
		expect(realProblems(problems)).toEqual([]);
	});

	test('the merchant refunds a delivered order in full from the dashboard', async ({
		browser,
	}) => {
		const shopper = await newShopper(browser, 'refund-full');
		const orderName = await placeDeliveredCodOrder(shopper);
		const { page, problems } = await openDashboard();

		await page.goto(`/commera/orders/${orderName}`);
		const dialog = await openRefundDialog(page);
		await dialog.getByRole('button', { name: /^Refund / }).dblclick();
		await expect(page.getByText(/Payment Entry .+ created\./)).toBeVisible();

		expect(await getRefunds(adminApi, orderName)).toHaveLength(1);
		await expectDashboard(page, orderName, 'Fulfilled', 'Paid');
		await expect(page.getByText('Refunded', { exact: true })).toBeVisible();
		await page.getByRole('button', { name: 'More actions' }).click();
		await expect(
			page.getByRole('menuitem', { name: 'Print invoice' }),
		).toBeVisible();
		await expect(page.getByRole('menuitem', { name: 'Refund' })).toHaveCount(0);
		await recordMoney('COD delivered, full refund', orderName);
		expect(realProblems(problems)).toEqual([]);
	});

	test('a partial refund, then the rest', async ({ browser }) => {
		const shopper = await newShopper(browser, 'refund-part');
		const orderName = await placeDeliveredCodOrder(shopper);
		const { page, problems } = await openDashboard();

		const order = await getOrder(adminApi, orderName);
		await refund(
			orderName,
			Math.floor((order.rounded_total || order.grand_total) / 2),
		);
		expect(await getRefunds(adminApi, orderName)).toHaveLength(1);
		await expectDashboard(page, orderName, 'Fulfilled', 'Paid');
		await expect(
			page.getByText('Partly refunded', { exact: true }),
		).toBeVisible();

		const dialog = await openRefundDialog(page);
		await expect(
			dialog.getByText(/has already been refunded on this order/),
		).toBeVisible();
		await dialog.getByRole('button', { name: /^Refund / }).click();
		await expect(page.getByText(/Payment Entry .+ created\./)).toBeVisible();

		expect(await getRefunds(adminApi, orderName)).toHaveLength(2);
		await expectDashboard(page, orderName, 'Fulfilled', 'Paid');
		await expect(page.getByText('Refunded', { exact: true })).toBeVisible();
		await recordMoney('COD delivered, half refund then the rest', orderName);
		expect(realProblems(problems)).toEqual([]);
	});

	test('two refunds at once pay out once', async ({ browser }) => {
		const shopper = await newShopper(browser, 'refund-twice');
		const orderName = await placeDeliveredCodOrder(shopper);

		const results = await Promise.allSettled([
			refund(orderName),
			refund(orderName),
		]);
		expect(
			results.filter((result) => result.status === 'fulfilled'),
		).toHaveLength(1);
		expect(await getRefunds(adminApi, orderName)).toHaveLength(1);
	});

	test('a refund larger than the balance is refused', async ({ browser }) => {
		const shopper = await newShopper(browser, 'refund-excess');
		const orderName = await placeDeliveredCodOrder(shopper);
		const { refundable_amount } = await merchantApi.post<{
			refundable_amount: number;
		}>('commera.api.orders.get_sales_order_refund_status', {
			order_id: orderName,
		});

		await expect(refund(orderName, refundable_amount + 1)).rejects.toThrow(
			/Refund amount must be between/,
		);
		expect(await getRefunds(adminApi, orderName)).toHaveLength(0);
	});
});
