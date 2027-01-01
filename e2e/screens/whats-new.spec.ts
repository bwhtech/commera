import type { Locator } from '@playwright/test';
import { ADMIN_STATE } from '../lib/env';
import { expect, test } from '../lib/fixtures';

test.use({ storageState: ADMIN_STATE });

async function expectCaptionAboveFooter(dialog: Locator) {
	const summary = dialog.locator('[aria-live="polite"] p:visible');
	const link = dialog.getByRole('link', { name: 'Full changelog' });
	await expect(summary).toBeInViewport({ ratio: 1 });
	await expect(link).toBeInViewport({ ratio: 1 });
	const text = await summary.boundingBox();
	const footer = await link.boundingBox();
	expect(text!.y + text!.height).toBeLessThanOrEqual(footer!.y);
}

test('a dismissed update stays in About until a new release arrives', async ({ page }) => {
	await page.goto('/commera');
	const dismiss = page.getByRole('button', { name: 'Dismiss this update' });
	await dismiss.click();
	await page.reload();
	await expect(page.locator('#commera-sidebar')).toBeVisible();
	await expect(dismiss).toHaveCount(0);

	await page.goto('/commera/settings/about');
	await page.getByRole('button', { name: /^(View all \d+ updates|View update)$/ }).click();
	await expect(page.getByRole('button', { name: 'Play updates' })).toBeVisible();
	await expect(page.getByRole('link', { name: 'Full changelog' })).toHaveAttribute(
		'href',
		'https://commera.app/changelog/',
	);

	await page.evaluate(() => {
		const key = Object.keys(localStorage).find((name) => name.startsWith('commera:whats-new:'));
		if (!key) throw new Error('Missing last seen release');
		localStorage.setItem(key, 'previous-release');
	});
	await page.goto('/commera');
	await expect(dismiss).toBeVisible();
});

test('the mobile tour has one back button that returns to About', async ({ page }) => {
	await page.setViewportSize({ width: 320, height: 640 });
	await page.goto('/commera/settings/about');
	const viewUpdates = page.getByRole('button', { name: /^(View all \d+ updates|View update)$/ });
	await viewUpdates.click();
	await expect(page.getByRole('heading', { name: "What's new" })).toBeVisible();
	await expect(page.getByRole('button', { name: 'Back', exact: true })).toHaveCount(0);
	await page.getByRole('button', { name: 'Back to About' }).click();
	await expect(viewUpdates).toBeInViewport();
	await page.getByRole('button', { name: 'Back', exact: true }).click();
	await expect(page.getByRole('tab', { name: 'About' })).toBeVisible();
});

test('the sidebar tour can be navigated with reduced motion', async ({ page }) => {
	await page.goto('/commera');
	await page.locator('#commera-sidebar').getByRole('button', { name: /What's new/ }).click();
	const dialog = page.getByRole('dialog', { name: "What's new" });
	await expect(dialog.getByRole('button', { name: 'Play updates' })).toBeVisible();
	await expectCaptionAboveFooter(dialog);
	const current = dialog.locator('[aria-current="step"]');
	const title = await current.getAttribute('aria-label');
	await dialog.getByRole('button', { name: 'Next', exact: true }).click();
	await expectCaptionAboveFooter(dialog);
	await expect(current).not.toHaveAttribute('aria-label', title!);
	await dialog.getByRole('button', { name: 'Previous' }).press('Enter');
	await expect(dialog.getByRole('button', { name: 'Next', exact: true })).toBeFocused();
	await expect(current).toHaveAttribute('aria-label', title!);
	await page.keyboard.press('Escape');
	await expect(dialog).toHaveCount(0);
	await expect(page.getByRole('button', { name: 'Dismiss this update' })).toHaveCount(0);
});

test('the tour keeps its controls on screen and pauses for manual navigation', async ({ page }) => {
	await page.setViewportSize({ width: 320, height: 640 });
	await page.emulateMedia({ reducedMotion: 'no-preference' });
	await page.goto('/commera/menu');
	await page.getByRole('button', { name: /What's new/ }).click();
	const dialog = page.getByRole('dialog', { name: "What's new" });
	const next = dialog.getByRole('button', { name: 'Next', exact: true });
	await expect(dialog.getByRole('button', { name: 'Pause updates' })).toBeVisible();
	await expect(next).toBeInViewport({ ratio: 1 });
	await next.click();
	await expect(dialog.getByRole('button', { name: 'Play updates' })).toBeVisible();
	await expect(next).toBeInViewport({ ratio: 1 });
	await next.press('ArrowRight');
	const done = dialog.getByRole('button', { name: 'Done', exact: true });
	await expect(done).toBeInViewport({ ratio: 1 });
	await expectCaptionAboveFooter(dialog);
	await done.press('ArrowLeft');
	await expect(next).toBeVisible();
	await dialog.getByRole('button', { name: 'Play updates' }).click();
	await expect(dialog.getByRole('button', { name: 'Pause updates' })).toBeVisible();
});
