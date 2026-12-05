import type { BrowserContext } from '@playwright/test';
import { Api } from '../lib/api';
import { newContext } from '../lib/auth';
import { useCleanup } from '../lib/data';
import { expect, realProblems, test, watchPage } from '../lib/fixtures';
import {
	createShopper,
	getNames,
	removeOrder,
	signInShopper,
} from '../lib/orders';
import {
	addToCart,
	chooseDelivery,
	choosePayment,
	getShownTotal,
	makeAddress,
	openCheckout,
	placeOrder,
	readConfirmation,
	saveAddress,
	viewOrder,
} from '../lib/storefront';
import {
	STRIPE_SECRET_KEY,
	disableStripeGateway,
	payOnStripe,
	setStripeGateway,
	waitForStripeWebhook,
} from '../lib/stripe';

const PRODUCT = 'solid-cutaway-shirt-gray';

type SalesOrder = {
	docstatus: number;
	grand_total: number;
	rounded_total: number;
	contact_email: string;
};

test.describe('shopper pays with Stripe', () => {
	test.skip(
		!STRIPE_SECRET_KEY,
		'STRIPE_TEST_SECRET_KEY is not set, as on a pull request from a fork',
	);
	// Each attempt is a real Stripe payment; a retry would only hide a flaky webhook.
	test.describe.configure({ timeout: 240_000, retries: 0 });

	let admin: BrowserContext;
	let adminApi: Api;
	const orders: string[] = [];
	const users: string[] = [];
	let gatewayOn = false;
	const cleanup = useCleanup();

	test.beforeAll(async ({ browser }) => {
		admin = await newContext(browser, 'admin');
		adminApi = Api.for(admin);
		cleanup(() => admin.close());
		cleanup(async () => {
			if (gatewayOn) await disableStripeGateway(adminApi);
			for (const user of users)
				await adminApi.post('frappe.client.set_value', {
					doctype: 'User',
					name: user,
					fieldname: 'enabled',
					value: 0,
				});
			for (const order of orders) await removeOrder(adminApi, order);
		});
	});

	test("a signed-in shopper pays on Stripe's hosted page", async ({
		browser,
	}) => {
		setStripeGateway();
		gatewayOn = true;
		const email = await createShopper(adminApi, 'stripe');
		users.push(email);
		const shopper = await signInShopper(browser, email);
		const page = await shopper.context.newPage();
		const problems: string[] = [];
		watchPage(page, problems);

		await addToCart(page, PRODUCT);
		await openCheckout(page);
		await saveAddress(page, makeAddress(email));
		await chooseDelivery(page);
		await choosePayment(page, 'Stripe');
		const total = await getShownTotal(page);
		await placeOrder(page);
		expect(realProblems(problems)).toEqual([]);

		await payOnStripe(page, 'E2E Shopper');
		await page.waitForURL(/\/account\/orders\/confirmation\?.*session_id=/, {
			timeout: 60_000,
		});
		// Only our own pages are checked; Stripe's hosted page logs its own console noise.
		problems.length = 0;
		const sessionId = new URL(page.url()).searchParams.get('session_id');
		const orderName = await readConfirmation(page);
		orders.push(orderName);
		await viewOrder(page, orderName);

		const [paymentRequest] = await adminApi.post<
			{ name: string; status: string; amount: number }[]
		>('frappe.client.get_list', {
			doctype: 'Gateway Payment Request',
			filters: { order_ref: sessionId },
			fields: ['name', 'status', 'amount'],
		});
		await waitForStripeWebhook(adminApi, paymentRequest.name);
		expect(paymentRequest.amount).toBeCloseTo(total, 2);

		const order = await adminApi.post<SalesOrder>('frappe.client.get', {
			doctype: 'Sales Order',
			name: orderName,
		});
		expect(order.docstatus).toBe(1);
		expect(order.contact_email).toBe(email);
		expect(order.rounded_total || order.grand_total).toBeCloseTo(total, 2);

		const invoices = await getNames(adminApi, 'Sales Invoice', [
			['Sales Invoice Item', 'sales_order', '=', orderName],
			['docstatus', '=', 1],
		]);
		expect(invoices).toHaveLength(1);
		const paymentRows = await adminApi.post<
			{ name: string; paid_amount: number }[]
		>('frappe.client.get_list', {
			doctype: 'Payment Entry',
			filters: [
				[
					'Payment Entry Reference',
					'reference_name',
					'in',
					[orderName, ...invoices],
				],
				['docstatus', '=', 1],
			],
			fields: ['name', 'paid_amount'],
		});
		const payments = [
			...new Map(paymentRows.map((row) => [row.name, row])).values(),
		];
		expect(payments).toHaveLength(1);
		expect(payments[0].paid_amount).toBeCloseTo(total, 2);
		expect(realProblems(problems)).toEqual([]);
		await shopper.context.close();
	});
});
