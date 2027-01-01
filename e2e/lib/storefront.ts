import { type Locator, type Page, expect } from '@playwright/test';
import { getSignupCode } from './bench';

export const SHOP = '';

export type Address = {
	first_name: string;
	last_name: string;
	email: string;
	phone_number: string;
	full_address: string;
	landmark: string;
	state: string;
	city: string;
	po_box: string;
};

const ADDRESS_LABELS: [string, keyof Address][] = [
	['First name', 'first_name'],
	['Last name', 'last_name'],
	['Address', 'full_address'],
	['Apartment, suite, landmark (optional)', 'landmark'],
	['City', 'city'],
	['PIN code', 'po_box'],
	['Phone', 'phone_number'],
];

export function makeAddress(email: string): Address {
	return {
		first_name: 'E2E',
		last_name: 'Shopper',
		email,
		phone_number: '+91 98200 12345',
		full_address: '12 Marine Drive',
		landmark: 'Near the station',
		state: 'Maharashtra',
		city: 'Mumbai',
		po_box: '400001',
	};
}

export async function addToCart(page: Page, productRoute: string) {
	await page.goto(`${SHOP}/products/${productRoute}`);
	const main = page.getByRole('main');
	const size = main.getByRole('button', { name: 'L', exact: true });
	await size.click();
	await expect(size).toHaveAttribute('aria-pressed', 'true');
	await main.getByRole('button', { name: 'Add to cart' }).first().click();
	await expect(
		page.getByRole('status').filter({ hasText: 'Added to your cart' }),
	).toBeAttached();
	const cart = page.getByRole('dialog', { name: 'Cart' });
	await cart.getByRole('button', { name: 'Close' }).click();
	await expect(cart).toBeHidden();
}

function openAuth(page: Page) {
	return page
		.getByRole('banner')
		.getByRole('link', { name: 'Account' })
		.click();
}

function getAuthDialog(page: Page) {
	return page
		.getByRole('dialog')
		.filter({ has: page.getByRole('textbox', { name: 'Email address' }) });
}

export async function sendCode(page: Page, button: Locator) {
	const sent = page.waitForResponse(
		(response) =>
			/commera\.api\.storefront\.auth\.send_\w+_code/.test(response.url()),
		{ timeout: 15_000 },
	);
	await button.click();
	const response = await sent.catch(() => null);
	if (!response) return 'no send request';
	const body = (await response.text().catch(() => '')).slice(0, 300);
	return `${response.url()} ${response
		.request()
		.postData()} -> ${response.status()} ${body}`;
}

export async function enterCode(
	page: Page,
	email: string,
	purpose: 'login' | 'signup',
	sent: string,
) {
	let code: number | null = null;
	await expect
		.poll(
			() => {
				code = getSignupCode(email, purpose);
				return code;
			},
			{
				timeout: 30_000,
				message: `no ${purpose} code in Redis for ${email}; send: ${sent}`,
			},
		)
		.toBeTruthy();
	await page
		.getByRole('textbox', { name: 'Code', exact: true })
		.fill(String(code));
}

export async function signUp(page: Page, email: string) {
	await openAuth(page);
	const dialog = getAuthDialog(page);
	await dialog.getByRole('button', { name: 'Create an account' }).click();
	await dialog.getByRole('textbox', { name: 'First name' }).fill('E2E');
	await dialog.getByRole('textbox', { name: 'Last name' }).fill('Shopper');
	await dialog.getByRole('textbox', { name: 'Email address' }).fill(email);
	const sent = await sendCode(
		page,
		dialog.getByRole('button', { name: 'Send code' }),
	);
	await enterCode(page, email, 'signup', sent);
	await page.getByRole('button', { name: 'Create account' }).click();
	await expect(
		page.getByRole('textbox', { name: 'Code', exact: true }),
	).toBeHidden();
}

export async function signIn(page: Page, email: string) {
	await openAuth(page);
	const dialog = getAuthDialog(page);
	await dialog.getByRole('textbox', { name: 'Email address' }).fill(email);
	const sent = await sendCode(
		page,
		dialog.getByRole('button', { name: 'Send code' }),
	);
	await enterCode(page, email, 'login', sent);
	await page.getByRole('button', { name: 'Log in', exact: true }).click();
	await expect(
		page.getByRole('textbox', { name: 'Code', exact: true }),
	).toBeHidden();
}

export async function openCheckout(page: Page) {
	await page.goto(`${SHOP}/cart`);
	await page
		.getByRole('main')
		.getByRole('button', { name: 'Check out' })
		.click();
	await page.waitForURL(/\/cart\/checkout/);
	await expect(page.getByRole('heading', { name: 'Checkout' })).toBeVisible();
}

export async function saveAddress(page: Page, address: Address) {
	const main = page.getByRole('main');
	const email = main.getByRole('textbox', { name: 'Email', exact: true });
	await expect(main.getByRole('textbox', { name: 'First name' })).toBeVisible();
	if (await email.isVisible()) await email.fill(address.email);
	// Choosing a country clears the state and swaps the state and postcode fields.
	await main
		.getByRole('combobox', { name: 'Country' })
		.selectOption({ label: 'India' });
	await main
		.getByRole('combobox', { name: 'State', exact: true })
		.selectOption(address.state);
	for (const [label, field] of ADDRESS_LABELS)
		await main
			.getByRole('textbox', { name: label, exact: true })
			.fill(address[field]);
	const options = page.waitForResponse(/checkout\.list_shipping_options/);
	await main.getByRole('button', { name: /^Continue to / }).click();
	await options;
	await expect(main.getByText(address.full_address).first()).toBeVisible();
}

export async function chooseDelivery(page: Page) {
	const main = page.getByRole('main');
	const prompt = main.getByText('Choose a delivery option first.');
	if (await prompt.isVisible())
		await main
			.getByRole('radio', { name: /Delivery/ })
			.first()
			.check();
	await expect(prompt).toBeHidden();
}

export async function choosePayment(page: Page, label: string) {
	await page.getByRole('main').getByRole('radio', { name: label }).check();
}

export async function getShownTotal(page: Page) {
	return page.evaluate(() => {
		const element = document.querySelector('[x-data^="checkout"]');
		const data = (
			window as unknown as {
				Alpine: { $data: (el: Element) => { total: number } };
			}
		).Alpine.$data(element as Element);
		return Number(data.total);
	});
}

export async function placeOrder(page: Page) {
	const button = page
		.getByRole('main')
		.getByRole('button', { name: /^(Pay|Place order)/ });
	await expect(button).toBeEnabled();
	await button.click();
}

export async function readConfirmation(page: Page) {
	await page.waitForURL(/\/account\/orders\/confirmation/);
	await expect(
		page.getByRole('heading', { name: 'Thank you for your order' }),
	).toBeVisible();
	const orderLine = page
		.getByRole('main')
		.getByRole('paragraph')
		.filter({ hasText: /^Order \S+$/ });
	await expect(orderLine).toBeVisible();
	return (await orderLine.innerText()).replace(/^Order /, '').trim();
}

export async function checkoutWithCod(page: Page, email: string) {
	await saveAddress(page, makeAddress(email));
	await chooseDelivery(page);
	await choosePayment(page, 'Cash on Delivery');
	const total = await getShownTotal(page);
	await placeOrder(page);
	return { orderName: await readConfirmation(page), total };
}

export async function viewOrder(page: Page, orderName: string) {
	await page.getByRole('link', { name: 'View order' }).click();
	await page.waitForURL(/\/account\/orders\/detail/);
	await expect(
		page.getByRole('button', { name: `Copy order reference ${orderName}` }),
	).toBeVisible();
}

export function getAppliedDiscount(page: Page, code: string) {
	return page.getByRole('complementary').getByText(`Discount (${code})`);
}
