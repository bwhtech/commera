import { type Frame, type Page, expect } from '@playwright/test';
import type { Api } from './api';
import { bench } from './bench';
import { BASE } from './env';

export const STRIPE_SECRET_KEY = process.env.STRIPE_TEST_SECRET_KEY;
export const STRIPE_TEST_CARD = '4242 4242 4242 4242';

export function setStripeGateway() {
	return bench('save_stripe_gateway', { base_url: BASE });
}

export function disableStripeGateway(adminApi: Api) {
	return adminApi.post('commera.api.admin.payments.save_payment_integration', {
		slug: 'stripe',
		enabled: 0,
	});
}

// Stripe renders the checkout form in an iframe, and has renamed its placeholders before.
const CARD_NUMBER = /^(Card number|1234 1234 1234 1234)$/;

async function getStripeForm(page: Page) {
	let form: Frame | undefined;
	await expect
		.poll(
			async () => {
				for (const frame of page.frames()) {
					if (frame.isDetached()) continue;
					const cardNumber = await frame
						.getByPlaceholder(CARD_NUMBER)
						.count()
						.catch(() => 0);
					if (cardNumber) {
						form = frame;
						return true;
					}
					const cardOption = frame.getByText('Card', { exact: true }).first();
					if (await cardOption.isVisible().catch(() => false))
						await cardOption.click().catch(() => {});
				}
				return false;
			},
			{ timeout: 30_000, message: 'no card number field on Stripe Checkout' },
		)
		.toBe(true);
	return form as Frame;
}

export async function payOnStripe(page: Page, cardholder: string) {
	await page.waitForURL(/^https:\/\/checkout\.stripe\.com\//, {
		timeout: 30_000,
	});
	const form = await getStripeForm(page);
	await form.getByPlaceholder(CARD_NUMBER).fill(STRIPE_TEST_CARD);
	await form.getByPlaceholder('MM / YY').fill('12 / 34');
	await form.getByPlaceholder(/^(Security code|CVC)$/).fill('123');
	await form
		.getByPlaceholder('First and last name')
		.or(form.getByLabel('Cardholder name'))
		.fill(cardholder);
	const postalCode = form.getByPlaceholder(/ZIP/);
	if (await postalCode.isVisible()) await postalCode.fill('10001');
	const saveForLink = form.getByRole('checkbox', {
		name: /Save my information/,
	});
	if ((await saveForLink.count()) && (await saveForLink.isChecked()))
		await saveForLink.uncheck();
	await form.getByRole('button', { name: 'Pay', exact: true }).click();
}

export async function waitForStripeWebhook(
	adminApi: Api,
	paymentRequest: string,
) {
	await expect
		.poll(
			async () => {
				const logs = await adminApi.post<{ status: string }[]>(
					'frappe.client.get_list',
					{
						doctype: 'Integration Request',
						filters: {
							integration_request_service: 'Stripe Webhook',
							reference_docname: paymentRequest,
						},
						fields: ['status'],
					},
				);
				return logs.map((log) => log.status);
			},
			{
				timeout: 90_000,
				message: `no completed Stripe webhook for ${paymentRequest}; is stripe listen forwarding?`,
			},
		)
		.toContain('Completed');
}
