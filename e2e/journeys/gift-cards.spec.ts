import type { BrowserContext, Page } from '@playwright/test';
import { Api } from '../lib/api';
import { newContext } from '../lib/auth';
import { markPaymentPaid } from '../lib/bench';
import { e2eName, useCleanup } from '../lib/data';
import { expect, realProblems, test, watchPage } from '../lib/fixtures';
import {
	TEST_GATEWAY,
	createShopper,
	disableShopper,
	getNames,
	openOnlineCheckout,
	removeOrder,
	setTestGateway,
	signInShopper,
} from '../lib/orders';
import {
	type Address,
	SHOP,
	addToCart,
	chooseDelivery,
	choosePayment,
	makeAddress,
	openCheckout,
	placeOrder,
	readConfirmation,
	saveAddress,
	viewOrder,
} from '../lib/storefront';

const PHYSICAL_PRODUCT = 'solid-cutaway-shirt-gray';
const DENOMINATION = 25;
const RECIPIENT_NAME = 'Amina Gift';
const RECIPIENT_MESSAGE = 'Happy birthday! Enjoy your gift card.';

const ADDRESS_LABELS: [string, keyof Address][] = [
	['First name', 'first_name'],
	['Last name', 'last_name'],
	['Address', 'full_address'],
	['Apartment, suite, landmark (optional)', 'landmark'],
	['City', 'city'],
	['PIN code', 'po_box'],
	['Phone', 'phone_number'],
];

type CreatedGiftCardProduct = {
	item_template: string;
	variant: string | null;
	handle: string;
	is_published: number;
	variants: { item_code: string; label: string; amount: number }[];
};

type GiftCardRecord = {
	name: string;
	masked_code: string;
	last_characters: string;
	balance: number;
	initial_value: number;
	status: string;
};

type EmailQueueDoc = {
	name: string;
	message: string;
	recipients: { recipient: string }[];
};

test.describe('gift cards lifecycle', () => {
	test.describe.configure({ timeout: 240_000 });
	let admin: BrowserContext;
	let adminApi: Api;
	let initialGiftCardsEnabled = 0;
	let gatewayOn = false;
	const createdProducts: CreatedGiftCardProduct[] = [];
	const orders: string[] = [];
	const users: string[] = [];
	const giftCards: string[] = [];
	const cleanup = useCleanup();

	test.beforeAll(async ({ browser }) => {
		admin = await newContext(browser, 'admin');
		adminApi = Api.for(admin);
		const settings = await adminApi.get<{ enabled?: number }>(
			'commera.api.admin.gift_cards.get_gift_card_settings',
		);
		initialGiftCardsEnabled = Number(settings?.enabled || 0);

		cleanup(() => admin.close());
		cleanup(async () => {
			if (gatewayOn) await setTestGateway(adminApi, false);
			for (const cardName of giftCards) {
				await cleanupGiftCard(adminApi, cardName);
			}
			for (const order of orders) {
				await removeOrder(adminApi, order);
			}
			for (const product of createdProducts) {
				await archiveGiftCardProduct(adminApi, product);
			}
			for (const user of users) {
				await disableShopper(adminApi, user);
			}
			if (!initialGiftCardsEnabled) {
				await adminApi.post(
					'commera.api.admin.gift_cards.save_gift_card_settings',
					{ enabled: 0 },
				);
			}
		});
	});

	test('merchant creates a gift card product, shopper buys and redeems it in split-tender checkout, and merchant refunds it back to the card', async ({
		browser,
	}) => {
		await setTestGateway(adminApi, true);
		gatewayOn = true;

		const attemptSuffix = `gc-${test.info().retry}`;
		const productTitle = e2eName(`Gift Card ${attemptSuffix}`);
		const recipientEmail = `${e2eName(
			`recipient-${attemptSuffix}`,
		)}@example.com`.toLowerCase();
		const buyerEmail = await createShopper(adminApi, `buyer-${attemptSuffix}`);
		users.push(buyerEmail);

		// 1. Merchant enables gift cards and creates a published gift card product.
		const merchant = await newContext(browser, 'merchant');
		const merchantPage = await merchant.newPage();
		const merchantProblems: string[] = [];
		watchPage(merchantPage, merchantProblems);

		await ensureGiftCardsEnabled(merchantPage);
		const createdProduct = await createGiftCardProduct(
			merchantPage,
			productTitle,
		);
		createdProducts.push(createdProduct);
		expect(createdProduct.is_published).toBe(1);
		expect(createdProduct.handle).toBeTruthy();

		// 2. Shopper buys the gift card for a recipient via digital-only checkout.
		const shopper = await signInShopper(browser, buyerEmail);
		const shopperPage = await shopper.context.newPage();
		const shopperProblems: string[] = [];
		watchPage(shopperPage, shopperProblems);

		await addGiftCardToCart(
			shopperPage,
			createdProduct.handle,
			String(DENOMINATION),
			{
				email: recipientEmail,
				name: RECIPIENT_NAME,
				message: RECIPIENT_MESSAGE,
			},
		);
		await openCheckout(shopperPage);

		const shopperMain = shopperPage.getByRole('main');
		await expect(
			shopperMain.getByRole('heading', { name: 'Billing details' }),
		).toBeVisible();
		await expect(
			shopperMain.getByText(
				'Digital gift cards are delivered by email. No shipping address is needed.',
			),
		).toBeVisible();

		await saveDigitalBillingAddress(shopperPage, makeAddress(buyerEmail));
		await expect(
			shopperMain.getByRole('heading', { name: 'Delivery option' }),
		).toBeHidden();
		await expect(
			shopperPage
				.getByRole('complementary')
				.getByText('Shipping', { exact: true }),
		).toBeHidden();
		await expect(
			shopperMain.getByRole('radio', { name: /Cash on Delivery/i }),
		).toHaveCount(0);

		await choosePayment(shopperPage, TEST_GATEWAY);
		const purchase = await completeOnlineGatewayCheckout(
			shopperPage,
			buyerEmail,
		);
		orders.push(purchase.orderName);
		expect(purchase.expectedTotal).toBeCloseTo(DENOMINATION, 2);

		// 3. Recipient opens /gift-cards/<token> from the queued email and verifies live card UI.
		const { card, cardPath } = await waitForRecipientGiftCardEmail(
			adminApi,
			purchase.orderName,
			recipientEmail,
		);
		giftCards.push(card.name);

		const recipient = await newContext(browser, 'guest');
		const recipientPage = await recipient.newPage();
		const recipientProblems: string[] = [];
		watchPage(recipientPage, recipientProblems);

		await recipientPage.goto(cardPath);
		await expect(
			recipientPage.getByRole('heading', { name: 'Digital gift card' }),
		).toBeVisible();
		await expect(recipientPage.locator('article')).toContainText(
			String(DENOMINATION),
		);
		await expect(
			recipientPage.getByText(`For ${RECIPIENT_NAME}`),
		).toBeVisible();
		await expect(recipientPage.getByText(RECIPIENT_MESSAGE)).toBeVisible();

		const codeElement = recipientPage.locator('article .select-all.font-mono');
		await expect(codeElement).toBeVisible();
		const giftCardCode = (await codeElement.innerText()).trim();
		expect(giftCardCode).toMatch(/^[A-Z0-9]{4}(?:-[A-Z0-9]{4}){3}$/);

		const qrSvg = recipientPage.locator('svg[aria-label="Gift card QR code"]');
		await expect(qrSvg).toBeVisible();
		const qrBox = await qrSvg.boundingBox();
		expect(qrBox?.width ?? 0).toBeGreaterThan(20);
		expect(qrBox?.height ?? 0).toBeGreaterThan(20);
		expect(realProblems(recipientProblems)).toEqual([]);
		await recipient.close();

		// 4. Shopper buys a higher-priced physical product using the gift card in split-tender checkout.
		await addToCart(shopperPage, PHYSICAL_PRODUCT);
		await openCheckout(shopperPage);

		const summary = shopperPage.getByRole('complementary');
		await summary
			.getByRole('textbox', { name: 'Discount code or gift card' })
			.fill(giftCardCode);
		await summary.getByRole('button', { name: 'Apply', exact: true }).click();
		await expect(
			summary.locator(`text=•••• ${card.last_characters} >> visible=true`),
		).toBeVisible();
		await expect(summary.getByText('Gift card applied')).toBeVisible();
		await expect(summary.getByText('Amount due')).toBeVisible();

		await saveOrReuseShippingAddress(shopperPage, makeAddress(buyerEmail));
		await chooseDelivery(shopperPage);

		const amounts = await getCheckoutAmounts(shopperPage);
		expect(amounts.total).toBeGreaterThan(DENOMINATION);
		expect(amounts.giftCardTotal).toBeCloseTo(DENOMINATION, 2);
		expect(amounts.amountDue).toBeCloseTo(amounts.total - DENOMINATION, 2);
		expect(amounts.amountDue).toBeGreaterThan(0);

		await expect(
			shopperMain.getByRole('radio', { name: /Cash on Delivery/i }),
		).toHaveCount(0);
		await choosePayment(shopperPage, TEST_GATEWAY);

		const splitPurchase = await completeOnlineGatewayCheckout(
			shopperPage,
			buyerEmail,
		);
		orders.push(splitPurchase.orderName);
		expect(splitPurchase.expectedTotal).toBeCloseTo(amounts.amountDue, 2);
		expect(realProblems(shopperProblems)).toEqual([]);
		await shopper.context.close();

		// 5. Merchant verifies split tender and balance, refunds back to the card, and checks detail.
		await merchantPage.goto(`/commera/orders/${splitPurchase.orderName}`);
		const paymentRail = merchantPage.locator('section[aria-label="Payment"]');
		await expect(paymentRail).toBeVisible();
		await expect(paymentRail).toContainText('Gift Card');
		await expect(paymentRail).toContainText(card.masked_code);
		await expect(paymentRail).toContainText(TEST_GATEWAY);

		const compactCode = `•••• ${card.last_characters}`;
		await merchantPage.goto('/commera/gift-cards');
		const cardRow = merchantPage
			.locator(`a[href="/commera/gift-cards/${card.name}"]`)
			.first();
		await expect(cardRow).toBeVisible();
		await expect(cardRow).toContainText(compactCode);
		await expect(cardRow).toContainText('Exhausted');

		await merchantPage.goto(`/commera/orders/${splitPurchase.orderName}`);
		await expect(paymentRail).toBeVisible();
		await merchantPage.getByRole('button', { name: 'More actions' }).click();
		await merchantPage.getByRole('menuitem', { name: 'Refund' }).click();

		const refundDialog = merchantPage.getByRole('dialog', {
			name: 'Refund this order',
		});
		await expect(refundDialog).toBeVisible();
		await expect(
			refundDialog.getByText('Refund allocation by tender'),
		).toBeVisible();

		const gatewayInput = refundDialog.locator('#refund-gateway-amount');
		const giftCardInput = refundDialog.locator(`#refund-gc-${card.name}`);
		await expect(gatewayInput).toBeVisible();
		await expect(giftCardInput).toBeVisible();

		// Allocate the refund solely back to the original gift card so no live gateway payout runs.
		await gatewayInput.fill('0');
		await expect(giftCardInput).toHaveValue(String(DENOMINATION));

		const refundResponse = merchantPage.waitForResponse(
			(response) =>
				response
					.url()
					.includes('commera.api.admin.refunds.create_order_refund') &&
				response.status() === 200,
		);
		await refundDialog.getByRole('button', { name: /^Refund / }).click();
		await refundResponse;
		await expect(refundDialog).toBeHidden();
		await expect(paymentRail).toContainText('Refunded');

		await merchantPage.goto(`/commera/gift-cards/${card.name}`);
		await expect(merchantPage.locator('[data-page-title]')).toContainText(
			compactCode,
		);
		const balanceCard = merchantPage
			.locator('section')
			.filter({ hasText: card.name })
			.first();
		await expect(balanceCard).toBeVisible();
		await expect(balanceCard.locator('.text-3xl')).toContainText(
			String(DENOMINATION),
		);
		await expect(merchantPage.getByText('Active').first()).toBeVisible();

		const txTable = merchantPage.locator('table');
		await expect(txTable).toContainText('Issued');
		await expect(txTable).toContainText('Redeemed');
		await expect(txTable).toContainText('Refunded');
		await expect(txTable).toContainText(splitPurchase.orderName);

		expect(realProblems(merchantProblems)).toEqual([]);
		await merchant.close();
	});

	test('an order with only a gift card shows no delivery progress', async ({
		browser,
	}) => {
		await setTestGateway(adminApi, true);
		gatewayOn = true;
		const label = `only-${test.info().retry}`;
		const merchant = await newContext(browser, 'merchant');
		const merchantPage = await merchant.newPage();
		await ensureGiftCardsEnabled(merchantPage);
		const product = await createGiftCardProduct(merchantPage, e2eName(label));
		createdProducts.push(product);

		const email = await createShopper(adminApi, label);
		users.push(email);
		const shopper = await signInShopper(browser, email);
		const page = await shopper.context.newPage();
		await addGiftCardToCart(page, product.handle, String(DENOMINATION), {
			email,
			name: RECIPIENT_NAME,
			message: RECIPIENT_MESSAGE,
		});
		await openCheckout(page);
		await saveDigitalBillingAddress(page, makeAddress(email));
		await choosePayment(page, TEST_GATEWAY);
		const { orderName } = await completeOnlineGatewayCheckout(page, email);
		orders.push(orderName);
		const { card } = await waitForRecipientGiftCardEmail(
			adminApi,
			orderName,
			email,
		);
		giftCards.push(card.name);

		await viewOrder(page, orderName);
		await expect(
			page.getByRole('list', { name: 'Order progress' }),
		).toHaveCount(0);
	});
});

async function ensureGiftCardsEnabled(page: Page) {
	const settingsLoaded = page.waitForResponse(
		/gift_cards\.get_gift_card_settings/,
	);
	await page.goto('/commera/gift-cards');
	await settingsLoaded;
	await expect(page.getByRole('heading', { name: 'Gift cards' })).toBeVisible();

	const offBanner = page.getByText('Gift cards are turned off');
	if (await offBanner.isVisible()) {
		await page.getByRole('button', { name: 'Open settings' }).click();
		const enableSwitch = page.getByRole('switch', {
			name: 'Enable gift cards',
		});
		await expect(enableSwitch).toBeVisible();
		const saved = page.waitForResponse(
			(response) =>
				response.url().includes('gift_cards.save_gift_card_settings') &&
				response.status() === 200,
		);
		await enableSwitch.click();
		await saved;
		await expect(enableSwitch).toBeChecked();

		const reloaded = page.waitForResponse(/gift_cards\.get_gift_card_settings/);
		await page.goto('/commera/gift-cards');
		await reloaded;
	}
	await expect(offBanner).toBeHidden();
}

async function createGiftCardProduct(
	page: Page,
	title: string,
): Promise<CreatedGiftCardProduct> {
	await page.getByRole('button', { name: 'Create gift card product' }).click();
	const dialog = page.getByRole('dialog');
	await expect(dialog).toBeVisible();

	await dialog.getByPlaceholder('Store Gift Card').fill(title);
	const firstDenomination = dialog.getByRole('spinbutton', {
		name: 'Denomination 1',
	});
	await expect(firstDenomination).toHaveValue(String(DENOMINATION));
	await dialog.getByRole('switch', { name: 'Publish on storefront' }).click();

	const createResponse = page.waitForResponse(
		(response) =>
			response.url().includes('gift_cards.create_gift_card_product') &&
			response.status() === 200,
	);
	await dialog.getByRole('button', { name: 'Create product' }).click();
	const payload = (await (await createResponse).json()) as {
		data?: CreatedGiftCardProduct;
		message?: CreatedGiftCardProduct;
	};
	const created = (payload.data ?? payload.message) as CreatedGiftCardProduct;

	await expect(
		dialog.getByText(`${created.item_template} is ready`),
	).toBeVisible();
	await dialog.getByRole('button', { name: 'Done' }).click();
	await expect(dialog).toBeHidden();
	return created;
}

async function addGiftCardToCart(
	page: Page,
	productHandle: string,
	denomination: string,
	recipient: { email: string; name: string; message: string },
) {
	await page.goto(`${SHOP}/products/${productHandle}`);
	const main = page.getByRole('main');
	await expect(
		main.getByText('Delivered by email', { exact: true }),
	).toBeVisible();

	const denomButton = main.getByRole('button', {
		name: new RegExp(`^\\D*${denomination}(?:\\.00)?\\D*$`),
	});
	await denomButton.click();
	await expect(denomButton).toHaveAttribute('aria-pressed', 'true');

	await main.getByText('Someone else', { exact: true }).click();
	await main.locator('input[name="recipient_email"]').fill(recipient.email);
	await main.locator('input[name="recipient_name"]').fill(recipient.name);
	await main
		.locator('textarea[name="recipient_message"]')
		.fill(recipient.message);

	await main.getByRole('button', { name: 'Add to cart' }).first().click();
	await expect(
		page.getByRole('status').filter({ hasText: 'Added to your cart' }),
	).toBeAttached();
	const cart = page.getByRole('dialog', { name: 'Cart' });
	await cart.getByRole('button', { name: 'Close' }).click();
	await expect(cart).toBeHidden();
}

async function saveDigitalBillingAddress(page: Page, address: Address) {
	const main = page.getByRole('main');
	await expect(main.getByRole('textbox', { name: 'First name' })).toBeVisible();
	await main
		.getByRole('combobox', { name: 'Country' })
		.selectOption({ label: 'India' });
	await main
		.getByRole('combobox', { name: 'State', exact: true })
		.selectOption(address.state);
	for (const [label, field] of ADDRESS_LABELS) {
		await main
			.getByRole('textbox', { name: label, exact: true })
			.fill(address[field]);
	}
	const methodsLoaded = page.waitForResponse(/checkout\.list_payment_methods/);
	await main.getByRole('button', { name: /^Continue to / }).click();
	await methodsLoaded;
	await expect(main.getByText(address.full_address).first()).toBeVisible();
}

async function saveOrReuseShippingAddress(page: Page, address: Address) {
	const main = page.getByRole('main');
	const continueButton = main.getByRole('button', { name: /^Continue to / });
	if (!(await continueButton.isVisible())) return;

	const firstName = main.getByRole('textbox', { name: 'First name' });
	if (await firstName.isVisible()) {
		await saveAddress(page, address);
		return;
	}
	const optionsLoaded = page.waitForResponse(/checkout\.list_shipping_options/);
	await continueButton.click();
	await optionsLoaded;
}

async function getCheckoutAmounts(page: Page) {
	return page.evaluate(() => {
		const element = document.querySelector('[x-data^="checkout"]');
		const data = (
			window as unknown as {
				Alpine: {
					$data: (el: Element) => {
						total: number;
						gift_card_total: number;
						amount_due: number;
					};
				};
			}
		).Alpine.$data(element as Element);
		return {
			total: Number(data.total),
			giftCardTotal: Number(data.gift_card_total),
			amountDue: Number(data.amount_due),
		};
	});
}

async function completeOnlineGatewayCheckout(page: Page, email: string) {
	let referenceId = '';
	let expectedTotal = 0;

	const startPaymentHandler = async (
		route: Parameters<Parameters<Page['route']>[1]>[0],
	) => {
		const body = route.request().postDataJSON() as {
			payment_method: string;
			expected_total: number;
		};
		expectedTotal = Number(body.expected_total);
		const checkout = openOnlineCheckout({
			email,
			payment_mode: body.payment_method,
			expected_total: body.expected_total,
		});
		referenceId = checkout.reference_id;
		await route.fulfill({
			json: {
				data: {
					redirect_url: checkout.order_url,
					reference_id: referenceId,
				},
			},
		});
	};
	const gatewayStubHandler = (
		route: Parameters<Parameters<Page['route']>[1]>[0],
	) => route.fulfill({ contentType: 'text/html', body: '<h1>Gateway</h1>' });

	const startPaymentUrl = /commera\.api\.storefront\.checkout\.start_payment/;
	const gatewayStubUrl = /^https:\/\/rzp\.io\//;

	await page.route(startPaymentUrl, startPaymentHandler);
	await page.route(gatewayStubUrl, gatewayStubHandler);
	try {
		await placeOrder(page);
		await page.waitForURL(gatewayStubUrl);
	} finally {
		await page.unroute(startPaymentUrl, startPaymentHandler);
		await page.unroute(gatewayStubUrl, gatewayStubHandler);
	}

	markPaymentPaid(referenceId);
	await page.goto(
		`${SHOP}/account/orders/confirmation?reference_id=${encodeURIComponent(
			referenceId,
		)}`,
	);
	const orderName = await readConfirmation(page);
	return { orderName, referenceId, expectedTotal };
}

async function waitForRecipientGiftCardEmail(
	api: Api,
	orderName: string,
	recipientEmail: string,
) {
	let cards: GiftCardRecord[] = [];
	await expect
		.poll(
			async () => {
				cards = await api.post<GiftCardRecord[]>('frappe.client.get_list', {
					doctype: 'Commera Gift Card',
					filters: { sales_order: orderName },
					fields: [
						'name',
						'last_characters',
						'balance',
						'initial_value',
						'status',
					],
				});
				return cards.length;
			},
			{ timeout: 60_000, message: `no gift card issued for ${orderName}` },
		)
		.toBe(1);

	const card = cards[0];
	const detail = await api.get<{ masked_code: string }>(
		'commera.api.admin.gift_cards.get_gift_card',
		{ name: card.name },
	);
	card.masked_code = detail.masked_code;

	let recipientDoc: EmailQueueDoc | null = null;
	await expect
		.poll(
			async () => {
				const rows = await api.post<{ name: string }[]>(
					'frappe.client.get_list',
					{
						doctype: 'Email Queue',
						filters: {
							reference_doctype: 'Commera Gift Card',
							reference_name: card.name,
						},
					},
				);
				for (const row of rows) {
					const doc = await api.post<EmailQueueDoc>('frappe.client.get', {
						doctype: 'Email Queue',
						name: row.name,
					});
					if (
						doc.recipients.some(
							(entry) =>
								entry.recipient.toLowerCase() === recipientEmail.toLowerCase(),
						)
					) {
						recipientDoc = doc;
						return true;
					}
				}
				return false;
			},
			{
				timeout: 120_000,
				message: `no Email Queue row to ${recipientEmail} for ${card.name}`,
			},
		)
		.toBe(true);

	const decoded = (recipientDoc as unknown as EmailQueueDoc).message
		.replace(/=\r?\n/g, '')
		.replace(/=3D/gi, '=');
	const match = decoded.match(
		/(\/(?:[a-z]{2}(?:-[a-z]{2})?\/)?gift-cards\/[A-Za-z0-9_-]+)/,
	);
	expect(match?.[1]).toBeTruthy();
	return { card, cardPath: match?.[1] as string };
}

async function archiveGiftCardProduct(
	api: Api,
	product: CreatedGiftCardProduct,
) {
	if (product.variant) {
		await api
			.post('frappe.client.set_value', {
				doctype: 'Style Attribute Variant',
				name: product.variant,
				fieldname: 'is_published',
				value: 0,
			})
			.catch(() => {});
	}
	for (const variant of product.variants) {
		await api
			.post('frappe.client.set_value', {
				doctype: 'Item',
				name: variant.item_code,
				fieldname: 'disabled',
				value: 1,
			})
			.catch(() => {});
	}
	await api
		.post('frappe.client.set_value', {
			doctype: 'Item',
			name: product.item_template,
			fieldname: 'disabled',
			value: 1,
		})
		.catch(() => {});
}

async function cleanupGiftCard(api: Api, cardName: string) {
	for (const doctype of ['Commera Event', 'Email Queue']) {
		const names = await getNames(api, doctype, {
			reference_doctype: 'Commera Gift Card',
			reference_name: cardName,
		});
		for (const name of names) {
			await api.post('frappe.client.delete', { doctype, name }).catch(() => {});
		}
	}
	await api
		.post('commera.api.admin.gift_cards.disable_gift_card', {
			name: cardName,
			reason: 'E2E cleanup',
			recognize_breakage: 0,
		})
		.catch(() => {});
}
