import type { BrowserContext, Page } from '@playwright/test';
import { Api } from '../lib/api';
import { newContext } from '../lib/auth';
import { PREFIX, e2eName, useCleanup } from '../lib/data';
import { expect, realProblems, test, watchPage } from '../lib/fixtures';
import {
	createShopper,
	disableShopper,
	placeCodOrder,
	removeOrder,
	shopperEmail,
	signInShopper,
} from '../lib/orders';
import { withSettings } from '../lib/settings';
import {
	SHOP,
	addToCart,
	checkoutWithCod,
	choosePayment,
	getAppliedDiscount,
	makeAddress,
	openCheckout,
	placeOrder,
	readConfirmation,
	signIn,
	viewOrder,
} from '../lib/storefront';

const PRODUCT = 'printed-spread-shirt-rust';
const ITEM = 'PRINTED-SPREAD-SHIRT-RUS-L';
const DISCOUNTED_PRODUCT = 'mesh-leggings-red';
const DISCOUNTED_ITEM = 'MESH-LEGGINGS-RED-L';
const WHOLESALE_PRICE = 1234;

test.describe('shopper orders', () => {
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
		const email = await createShopper(adminApi, attempt(label));
		users.push(email);
		return email;
	}

	async function withDiscount(
		values: Record<string, unknown>,
		run: () => Promise<void>,
	) {
		const { name } = await adminApi.post<{ name: string }>(
			'commera.api.admin.discounts.save_discount',
			{ discount: values },
		);
		try {
			await run();
		} finally {
			await adminApi.post('frappe.client.set_value', {
				doctype: 'Commera Discount',
				name,
				fieldname: 'enabled',
				value: 0,
			});
		}
	}

	test('a shopper cancels their own order', async ({ browser }) => {
		const shopper = await signInShopper(browser, await newShopper('cancel'));
		const orderName = await placeCodOrder(shopper, ITEM);
		orders.push(orderName);
		const page = await shopper.context.newPage();
		const problems: string[] = [];
		watchPage(page, problems);

		await page.goto(`${SHOP}/account/orders/detail?order_id=${orderName}`);
		const cancel = page
			.getByRole('main')
			.getByRole('button', { name: 'Cancel order' });
		await cancel.first().click();
		await page
			.locator('#cancel-order-panel')
			.getByRole('button', { name: 'Cancel order' })
			.click();
		await expect(
			page.getByText('This order was cancelled before shipment'),
		).toBeVisible();
		await expect(cancel).toHaveCount(0);
		expect(realProblems(problems)).toEqual([]);
	});

	test('a new tracking link opens the order, and the old link stops working', async ({
		browser,
		page,
	}) => {
		const email = await newShopper('track');
		const shopper = await signInShopper(browser, email);
		const orderName = await placeCodOrder(shopper, ITEM);
		orders.push(orderName);
		const oldLink = await getOrderLink(adminApi, orderName);

		await page.goto(`${SHOP}/track-order`);
		await page.getByRole('textbox', { name: 'Order number' }).fill(orderName);
		await page.getByRole('main').getByLabel('Email address').fill(email);
		await page.getByRole('button', { name: 'Email me the link' }).click();
		await expect(
			page.getByText(/we have emailed you a link to it/),
		).toBeVisible();
		await expect
			.poll(() => getOrderLink(adminApi, orderName), { timeout: 60_000 })
			.not.toBe(oldLink);

		const reference = page.getByRole('button', {
			name: `Copy order reference ${orderName}`,
		});
		await page.goto(await getOrderLink(adminApi, orderName));
		await expect(reference).toBeVisible();
		await page.goto(oldLink);
		await expect(reference).toHaveCount(0);
		await expect(page.getByText(makeAddress(email).full_address)).toHaveCount(
			0,
		);
	});

	test('a once per customer code is refused the second time', async ({
		browser,
	}) => {
		const code = `${PREFIX}-${attempt('ONCE')}`.toUpperCase();
		const email = await newShopper('once');
		const shopper = await signInShopper(browser, email);
		const page = await shopper.context.newPage();
		await withDiscount(
			{
				method: 'Code',
				discount_type: 'Amount Off Order',
				value_type: 'Percentage',
				value: 10,
				code,
				once_per_customer: 1,
			},
			async () => {
				await addToCart(page, PRODUCT);
				await openCheckout(page);
				await applyCode(page, code);
				await expect(getAppliedDiscount(page, code)).toBeVisible();
				const { orderName } = await checkoutWithCod(page, email);
				orders.push(orderName);

				await addToCart(page, PRODUCT);
				await openCheckout(page);
				await applyCode(page, code);
				await expect(page.getByText(/You have already used/)).toBeVisible();
				await expect(getAppliedDiscount(page, code)).toHaveCount(0);
			},
		);
	});

	test('a shopper applies for wholesale, the merchant approves, and the wholesale price shows', async ({
		browser,
	}) => {
		const priceList = e2eName(attempt('Wholesale'));
		const { name: customerPriceList } = await adminApi.post<{ name: string }>(
			'frappe.client.insert',
			{
				doc: {
					doctype: 'Price List',
					price_list_name: priceList,
					currency: 'INR',
					selling: 1,
					enabled: 1,
				},
			},
		);
		await adminApi.post('frappe.client.insert', {
			doc: {
				doctype: 'Item Price',
				item_code: ITEM,
				price_list: customerPriceList,
				price_list_rate: WHOLESALE_PRICE,
			},
		});
		const company = e2eName(attempt('Traders'));
		const email = await newShopper('wholesale');
		const shopper = await signInShopper(browser, email);
		const page = await shopper.context.newPage();

		await withSettings(
			adminApi,
			{ b2b_enabled: 1, b2b_default_price_list: customerPriceList },
			async () => {
				await page.goto(`${SHOP}/b2b/apply`);
				await page
					.getByRole('textbox', { name: 'Business name' })
					.fill(company);
				await page.getByRole('button', { name: 'Send request' }).click();
				await expect(
					page.getByRole('heading', { name: 'Request sent' }),
				).toBeVisible();

				const merchant = await newContext(browser, 'merchant');
				const merchantPage = await merchant.newPage();
				await merchantPage.goto('/commera/customers');
				await merchantPage.getByText(company).first().click();
				await merchantPage
					.getByRole('button', { name: 'Approve wholesale' })
					.click();
				await expect(
					merchantPage.getByText('Sees wholesale prices.'),
				).toBeVisible();

				await page.goto(`${SHOP}/b2b/apply`);
				await expect(
					page.getByRole('heading', { name: 'Wholesale account active' }),
				).toBeVisible();
				await page.goto(`${SHOP}/products/${PRODUCT}`);
				await page
					.getByRole('main')
					.getByRole('button', { name: 'L', exact: true })
					.click();
				await expect(
					page.getByRole('main').getByText(/1,234/).first(),
				).toBeVisible();
			},
		);
	});

	test('a guest picks up an order from the store', async ({ page }) => {
		await withPickup(adminApi, async () => {
			const orderName = await placePickupOrder(
				page,
				shopperEmail(attempt('pickup')),
			);
			orders.push(orderName);
			await viewOrder(page, orderName);
			await expect(
				page.getByRole('heading', { name: 'Pickup from' }).first(),
			).toBeVisible();
			await expect(page.getByText('Delivery address')).toHaveCount(0);
		});
	});

	test('a pickup order shows no shipping step', async ({ page }) => {
		test.fail(true, 'the progress bar always reads Shipped, then Delivered');
		await withPickup(adminApi, async () => {
			const orderName = await placePickupOrder(
				page,
				shopperEmail(attempt('pickup-steps')),
			);
			orders.push(orderName);
			await viewOrder(page, orderName);
			await expect(
				page.getByRole('list', { name: 'Order progress' }).getByText('Shipped'),
			).toHaveCount(0);
		});
	});

	test('a guest signs in with the email from their order', async ({
		browser,
		page,
	}) => {
		test.fail(true, 'no code is sent to an email that only has guest orders');
		const email = shopperEmail(attempt('guest-sign-in'));
		await addToCart(page, PRODUCT);
		await openCheckout(page);
		const { orderName } = await checkoutWithCod(page, email);
		orders.push(orderName);

		const later = await newContext(browser, 'guest');
		const laterPage = await later.newPage();
		await laterPage.goto(`${SHOP}/`);
		await signIn(laterPage, email);
		await laterPage.goto(`${SHOP}/account/orders`);
		await expect(laterPage.getByText(orderName).first()).toBeVisible();
	});

	test('check out asks a guest to sign in when guest checkout is off', async ({
		page,
	}) => {
		test.fail(true, 'the Check out button does nothing');
		await withSettings(adminApi, { allow_guest_checkout: 0 }, async () => {
			await addToCart(page, PRODUCT);
			await page.goto(`${SHOP}/cart`);
			await page
				.getByRole('main')
				.getByRole('button', { name: 'Check out' })
				.click();
			await expect(
				page
					.getByRole('heading', { name: 'Sign in to check out' })
					.or(page.getByRole('textbox', { name: 'Email address' }))
					.first(),
			).toBeVisible();
		});
	});

	test('a buy 2, get 1 free discount shows on the confirmation page', async ({
		page,
	}) => {
		test.fail(true, 'the subtotal is reduced instead, with no discount line');
		await withDiscount(
			{
				method: 'Automatic',
				title: e2eName(attempt('B2G1')),
				discount_type: 'Buy X Get Y',
				buy_requirement: 'Quantity',
				buy_value: 2,
				get_quantity: 1,
				get_value_type: 'Free',
				targets: ['Buys', 'Gets'].map((role) => ({
					role,
					target_type: 'Item',
					target: DISCOUNTED_ITEM,
				})),
			},
			async () => {
				for (let unit = 0; unit < 3; unit++)
					await addToCart(page, DISCOUNTED_PRODUCT);
				await openCheckout(page);
				const { orderName } = await checkoutWithCod(
					page,
					shopperEmail(attempt('b2g1')),
				);
				orders.push(orderName);
				await expect(
					page.getByRole('main').getByText(/^Discount/),
				).toBeVisible();
			},
		);
	});
});

function attempt(label: string) {
	return `${label}-${test.info().retry}`;
}

async function applyCode(page: Page, code: string) {
	const summary = page.getByRole('complementary');
	await summary.getByRole('textbox', { name: /^Discount code/ }).fill(code);
	await summary.getByRole('button', { name: 'Apply', exact: true }).click();
}

async function getOrderLink(api: Api, orderName: string) {
	const { custom_order_access_key: key } = await api.post<{
		custom_order_access_key: string;
	}>('frappe.client.get_value', {
		doctype: 'Sales Order',
		filters: { name: orderName },
		fieldname: 'custom_order_access_key',
	});
	return `${SHOP}/account/orders/detail?order_id=${orderName}&key=${key}`;
}

async function withPickup(api: Api, run: () => Promise<void>) {
	const { ecommerce_warehouse: warehouse } = await api.post<{
		ecommerce_warehouse: string;
	}>('frappe.client.get_value', {
		doctype: 'Commera Settings',
		fieldname: 'ecommerce_warehouse',
	});
	const allowPickup = (allow_pickup: 0 | 1) =>
		api.post('commera.api.admin.settings.save_warehouse_pickup', {
			warehouse,
			allow_pickup,
		});
	await api.post('commera.api.admin.settings.save_pickup_address', {
		warehouse,
		values: {
			address_line1: '4 Shop Street',
			city: 'Mumbai',
			state: 'Maharashtra',
			pincode: '400001',
			country: 'India',
		},
	});
	await allowPickup(1);
	try {
		await withSettings(api, { store_pickup_enabled: 1 }, run);
	} finally {
		await allowPickup(0);
	}
}

async function placePickupOrder(page: Page, email: string) {
	await addToCart(page, PRODUCT);
	await openCheckout(page);
	const main = page.getByRole('main');
	await main.getByRole('textbox', { name: 'Email', exact: true }).fill(email);
	await main.getByRole('radio', { name: 'Pick up' }).check();
	await main.getByRole('radio', { name: /4 Shop Street/ }).check();
	await main.getByRole('button', { name: 'Continue to payment' }).click();
	await choosePayment(page, 'Cash on Delivery');
	await placeOrder(page);
	return readConfirmation(page);
}
