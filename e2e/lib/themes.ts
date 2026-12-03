import type { PlaywrightWorkerArgs } from '@playwright/test';
import { Api } from './api';
import { ADMIN_STATE } from './env';
import { test } from './fixtures';

type EditorData = { themes: { name: string; live: boolean }[] };

const ACTIVATE = 'commera.api.admin.theme.activate_theme';

async function withAdminApi(
	playwright: PlaywrightWorkerArgs['playwright'],
	run: (api: Api) => Promise<unknown>,
) {
	const requestContext = await playwright.request.newContext({
		storageState: ADMIN_STATE,
	});
	try {
		await run(new Api(requestContext));
	} finally {
		await requestContext.dispose();
	}
}

export function useLiveTheme(themeName: string) {
	let previousTheme: string | undefined;

	test.beforeAll(async ({ playwright }) => {
		await withAdminApi(playwright, async (api) => {
			const data = await api.get<EditorData>(
				'commera.api.admin.theme.get_editor_data',
			);
			previousTheme = data.themes.find((theme) => theme.live)?.name;
			if (previousTheme !== themeName)
				await api.post(ACTIVATE, { theme: themeName });
		});
	});

	test.afterAll(async ({ playwright }) => {
		if (!previousTheme || previousTheme === themeName) return;
		await withAdminApi(playwright, (api) =>
			api.post(ACTIVATE, { theme: previousTheme }),
		);
	});
}
