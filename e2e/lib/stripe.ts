import { type Page, expect } from '@playwright/test';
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

export async function payOnStripe(page: Page, cardholder: string) {
	await page.waitForURL(/^https:\/\/checkout\.stripe\.com\//, {
		timeout: 30_000,
	});
	const cardNumber = page.getByPlaceholder('1234 1234 1234 1234');
	const cardOption = page.getByTestId('card-accordion-item-button');
	await expect(cardNumber.or(cardOption)).toBeVisible();
	if (await cardOption.isVisible()) await cardOption.click();

	await cardNumber.fill(STRIPE_TEST_CARD);
	await page.getByPlaceholder('MM / YY').fill('12 / 34');
	await page.getByPlaceholder('CVC').fill('123');
	await page.getByLabel('Cardholder name').fill(cardholder);
	const postalCode = page.getByPlaceholder('ZIP');
	if (await postalCode.isVisible()) await postalCode.fill('10001');
	await page.getByTestId('hosted-payment-submit-button').click();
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
