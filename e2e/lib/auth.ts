import { type APIRequestContext, type Browser, test } from '@playwright/test';
import { ADMIN_STATE, BASE, MERCHANT_STATE } from './env';
import { blockTelemetry, openedContexts } from './fixtures';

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

// Playwright's `video` option only records the contexts it creates itself.
export function recordVideo() {
	return process.env.CI
		? { recordVideo: { dir: test.info().outputPath('videos') } }
		: {};
}

export async function newContext(browser: Browser, role: Role) {
	const context = await browser.newContext({
		storageState: STATES[role],
		...recordVideo(),
	});
	await blockTelemetry(context);
	openedContexts.add(context);
	return context;
}
