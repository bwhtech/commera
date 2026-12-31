import type { Page } from '@playwright/test';
import { Api } from '../lib/api';
import { e2eName, useCleanup } from '../lib/data';
import { ADMIN_STATE } from '../lib/env';
import { expect, realProblems, test } from '../lib/fixtures';

const ADMIN_API = 'commera.api.admin.';

type MenuNode = {
	name: string;
	label: string;
	visible: number;
	children: MenuNode[];
};
type MenuRow = { name: string; title: string; menu_type: string };

function exactText(label: string) {
	return new RegExp(
		`^\\s*${label.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}\\s*$`,
	);
}

function byText(page: Page, selector: string, label: string) {
	return page
		.locator(`${selector}:visible`)
		.filter({ hasText: exactText(label) })
		.first();
}

async function openMenu(page: Page, menu: string) {
	await page.goto(`/commera/storefront/menus/${encodeURIComponent(menu)}`);
	await expect(
		page.getByRole('button', { name: 'Menu settings' }),
	).toBeVisible();
}

async function openRowMenu(page: Page, label: string, ariaLabel: string) {
	// "Menu settings" shows before the rows load, so poll until the row's button renders.
	const missing = new Error(`no "${ariaLabel}" menu for row "${label}"`);
	const handle = await page
		.waitForFunction(
			({ needle, aria }) => {
				const buttons = [
					...document.querySelectorAll(`button[aria-label="${aria}"]`),
				];
				return buttons.find((button) => {
					const row = button.closest('div, li');
					const container = row?.parentElement?.closest('div') ?? row;
					return (
						((container as HTMLElement | null)?.innerText || '')
							.trim()
							.split('\n')[0] === needle
					);
				});
			},
			{ needle: label, aria: ariaLabel },
			{ timeout: 15_000 },
		)
		.catch(() => {
			throw missing;
		});
	const element = handle.asElement();
	if (!element) throw missing;
	await element.click();
}

async function typeIntoDialog(page: Page, value: string) {
	await page.locator('[role="dialog"] input').first().fill(value);
}

function editorProblems(problems: string[]) {
	return realProblems(problems).filter(
		(entry) => !entry.endsWith('net::ERR_ABORTED'),
	);
}

async function confirmDialog(page: Page, label: string) {
	await byText(page, '[role="dialog"] button', label).click();
	await expect(page.locator('[role="dialog"]:visible')).toHaveCount(0);
}

test.describe('storefront', () => {
	test.use({ storageState: ADMIN_STATE });

	const cleanup = useCleanup();
	let api: Api;

	test.beforeAll(async ({ playwright }) => {
		const requestContext = await playwright.request.newContext({
			storageState: ADMIN_STATE,
		});
		api = new Api(requestContext);
		cleanup(() => requestContext.dispose());
	});

	const createMenu = async (menuType: 'Header' | 'Footer') => {
		const menu = await api.post<MenuRow>(`${ADMIN_API}menus.create_menu`, {
			title: e2eName(menuType),
			menu_type: menuType,
		});
		cleanup(() =>
			api
				.post(`${ADMIN_API}menus.delete_menu`, { name: menu.name })
				.catch(() => {}),
		);
		return menu.name;
	};
	const getMenu = async (menu: string) =>
		(
			await api.get<{ menu: MenuNode[] }>(`${ADMIN_API}menus.get_editor_data`, {
				menu,
			})
		).menu;

	test('lists a menu with its type', async ({ page, problems }) => {
		const menu = await createMenu('Footer');
		const row = (await api.get<MenuRow[]>(`${ADMIN_API}menus.get_menus`)).find(
			(entry) => entry.name === menu,
		);
		await page.goto('/commera/storefront/menus');
		await expect(page.locator('body')).toContainText(row?.title ?? menu);
		expect(editorProblems(problems)).toEqual([]);
	});

	test('keeps the list beside the open menu', async ({ page, problems }) => {
		const header = await createMenu('Header');
		const footer = await createMenu('Footer');
		await page.goto('/commera/storefront/menus');
		await expect(page, 'no menu opened by default').toHaveURL(
			/\/storefront\/menus\/[^/]+$/,
		);

		const list = page.getByRole('navigation', { name: 'Menus' });
		for (const menu of [header, footer]) {
			const link = list.locator(`a[href$="/storefront/menus/${menu}"]`);
			await link.click();
			await expect(page).toHaveURL(new RegExp(`/storefront/menus/${menu}$`));
			await expect(link).toHaveAttribute('aria-current', 'page');
		}
		expect(editorProblems(problems)).toEqual([]);
	});

	test('goes back to the list where the menu fills the page', async ({
		page,
	}) => {
		const menu = await createMenu('Header');
		await page.setViewportSize({ width: 800, height: 1000 });
		await openMenu(page, menu);
		await page.getByRole('main').getByRole('link', { name: 'Menus' }).click();
		await expect(page).toHaveURL(/\/storefront\/menus$/);
		await expect(
			page.locator(`a[href$="/storefront/menus/${menu}"]`),
		).toBeVisible();
	});

	test('hides an entry from its details at once', async ({
		page,
		problems,
	}) => {
		const menu = await createMenu('Header');
		const entry = e2eName('Nav');
		await api.post(`${ADMIN_API}menus.add_node`, { menu, display_name: entry });
		await openMenu(page, menu);
		await byText(page, '[data-entry-name]', entry).click();
		await page.getByRole('switch', { name: 'Show in menu' }).click();
		await expect
			.poll(async () =>
				Boolean(
					(await getMenu(menu)).find((row) => row.label === entry)?.visible,
				),
			)
			.toBe(false);
		await expect(page.getByRole('img', { name: 'Hidden' })).toBeVisible();
		expect(editorProblems(problems)).toEqual([]);
	});

	test('shows the hidden parent from a nested entry with the keyboard', async ({
		page,
		problems,
	}) => {
		const menu = await createMenu('Header');
		const parent = e2eName('Nav');
		const child = e2eName('Nav Child');
		await api.post(`${ADMIN_API}menus.add_node`, {
			menu,
			display_name: parent,
		});
		const parentName = (await getMenu(menu)).find(
			(row) => row.label === parent,
		)?.name;
		await api.post(`${ADMIN_API}menus.add_node`, {
			menu,
			parent: parentName,
			display_name: child,
		});
		await api.post(`${ADMIN_API}menus.set_visibility`, {
			name: parentName,
			visible: 0,
		});

		await openMenu(page, menu);
		await page.locator('[data-entry-name]').filter({ hasText: child }).click();
		await page.getByRole('button', { name: `Show "${parent}"` }).press('Enter');
		await expect(page.getByText(`Hidden because "${parent}"`)).toBeHidden();
		await expect(
			page.getByRole('switch', { name: 'Show in menu' }),
			'focus was lost with the button',
		).toBeFocused();
		expect(
			(await getMenu(menu)).find((row) => row.label === parent)?.visible,
		).toBeTruthy();
		expect(editorProblems(problems)).toEqual([]);
	});

	test('adds and deletes a navigation section', async ({ page, problems }) => {
		const menu = await createMenu('Header');
		const entry = e2eName('Nav');
		await openMenu(page, menu);

		await byText(page, 'button', 'Add section').click();
		await page.locator('[role="dialog"] input').first().press('Enter');
		await expect(
			page.getByRole('dialog', { name: 'Add section' }),
			'Enter on an empty form gave no reason',
		).toContainText('Enter a label to add this entry.');
		await typeIntoDialog(page, entry);
		await confirmDialog(page, 'Add');

		await expect
			.poll(async () =>
				(await getMenu(menu)).some((row) => row.label === entry),
			)
			.toBe(true);

		await openMenu(page, menu);
		await expect(
			page.locator('body'),
			'the new section did not survive a reload',
		).toContainText(entry);

		await openRowMenu(page, entry, 'Entry actions');
		await byText(page, '[role="menuitem"]', 'Delete').click();
		await confirmDialog(page, 'Delete entry');

		await openMenu(page, menu);
		await expect(
			page.locator('body'),
			'the deleted section came back after a reload',
		).not.toContainText(entry);
		expect(
			(await getMenu(menu)).some((row) => row.label === entry),
			'the section is still persisted',
		).toBe(false);

		expect(
			editorProblems(problems),
			'the navigation editor reported browser problems',
		).toEqual([]);
	});

	test('shows an entry added inside a section without expanding it', async ({
		page,
		problems,
	}) => {
		const menu = await createMenu('Header');
		const entry = e2eName('Nav');
		const childEntry = e2eName('Nav Child');
		await api.post(`${ADMIN_API}menus.add_node`, { menu, display_name: entry });

		await openMenu(page, menu);
		await openRowMenu(page, entry, 'Entry actions');
		await byText(page, '[role="menuitem"]', 'Add entry inside').click();
		await typeIntoDialog(page, childEntry);
		await confirmDialog(page, 'Add');

		await expect
			.poll(
				async () =>
					(await getMenu(menu))
						.find((row) => row.label === entry)
						?.children.some((row) => row.label === childEntry),
				{ message: 'the child entry is not persisted under its section' },
			)
			.toBe(true);
		await expect(
			page.locator('body'),
			'the new child is hidden inside a collapsed section',
		).toContainText(childEntry);

		await openMenu(page, menu);
		await expect(
			page.locator('body'),
			'top-level sections no longer open on load',
		).toContainText(childEntry);
		expect(
			editorProblems(problems),
			'the navigation editor reported browser problems',
		).toEqual([]);
	});

	test('draws an icon on every editor menu item', async ({ page }) => {
		const menu = await createMenu('Header');
		await api.post(`${ADMIN_API}menus.add_node`, {
			menu,
			display_name: e2eName('Icons'),
		});
		const missing: string[] = [];
		for (const aria of ['Entry actions']) {
			await openMenu(page, menu);
			const trigger = page.locator(`button[aria-label="${aria}"]`).first();
			await expect(trigger, `no "${aria}" menu on screen`).toBeVisible();
			await trigger.click();
			const menuItems = page.locator('[role="menuitem"]');
			await expect(
				menuItems.first(),
				`the "${aria}" menu opened empty`,
			).toBeVisible();
			const items = await menuItems.evaluateAll((nodes) =>
				nodes.map((node) => ({
					label: (node as HTMLElement).innerText.trim(),
					icon: Boolean(node.querySelector('svg, [class*="lucide-"]')),
				})),
			);
			missing.push(
				...items
					.filter((item) => !item.icon)
					.map((item) => `${aria}: ${item.label}`),
			);
			await page.keyboard.press('Escape');
		}
		expect(missing, 'menu items without an icon').toEqual([]);
	});

	test('adds a footer column and deletes the menu', async ({
		page,
		problems,
	}) => {
		const menu = await createMenu('Footer');
		const column = e2eName('Column');
		await openMenu(page, menu);

		await byText(page, 'button', 'Add column').click();
		await typeIntoDialog(page, column);
		await confirmDialog(page, 'Add');
		await expect
			.poll(async () =>
				(await getMenu(menu)).some((row) => row.label === column),
			)
			.toBe(true);

		await page.getByRole('button', { name: 'Menu settings' }).click();
		await byText(page, 'aside button', 'Delete menu').click();
		await confirmDialog(page, 'Delete menu');
		await expect(
			page.locator(`a[href$="/storefront/menus/${menu}"]`),
			'the deleted menu is still listed',
		).toHaveCount(0);
		await expect(page).not.toHaveURL(new RegExp(`/storefront/menus/${menu}$`));

		expect(
			(await api.get<MenuRow[]>(`${ADMIN_API}menus.get_menus`)).some(
				(row) => row.name === menu,
			),
			'the deleted menu is still persisted',
		).toBe(false);
		expect(
			editorProblems(problems),
			'the footer editor reported browser problems',
		).toEqual([]);
	});
});
