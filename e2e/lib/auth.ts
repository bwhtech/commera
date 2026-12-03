import type { APIRequestContext, Browser } from '@playwright/test';
import { ADMIN_STATE, BASE, MERCHANT_STATE } from './env';
import { blockTelemetry } from './fixtures';

export type Role = 'admin' | 'merchant' | 'guest';

const STATES: Record<Role, string | undefined> = {
	admin: ADMIN_STATE,
	merchant: MERCHANT_STATE,
	guest: undefined,
};

export async function login(
	request: APIRequestContext,
	email: string,
	password: string,
	base = BASE,
) {
	const response = await request.post(`${base}/api/method/login`, {
		data: { usr: email, pwd: password },
	});
	if (!response.ok()) {
		throw new Error(
			`login as ${email} failed at ${base}: HTTP ${response.status()}`,
		);
	}
}

export async function newContext(browser: Browser, role: Role) {
	const context = await browser.newContext({ storageState: STATES[role] });
	await blockTelemetry(context);
	return context;
}
