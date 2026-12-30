import { expect, realProblems, test } from '../lib/fixtures';

const ROUTES = [
	['/', 'Your store is'],
	['/orders', 'To ship'],
	['/products', 'Add product'],
	['/collections', 'Create collection'],
	['/attributes', 'New option'],
	['/inventory', 'Select items to add stock'],
	['/inventory/adjustments', 'Reason'],
	['/pricing', 'Edit prices'],
	['/discounts', 'Create discount'],
	['/gift-cards', 'Issue gift card'],
	['/customers', 'Newest customers'],
	['/reviews', 'Unpublished'],
	// The e2e bench has no Insights app: Commera draws two reports itself, and the others ask for it.
	['/analytics/sales', 'Order value includes unconfirmed orders'],
	['/analytics/storefront', 'Who reaches the store'],
	['/analytics/inventory', 'This report needs Frappe Insights'],
	['/analytics/customers', 'This report needs Frappe Insights'],
	['/storefront/theme', 'Current theme'],
	['/storefront/menus', 'Menu settings'],
	['/storefront/translations', 'Add language'],
	['/storefront/pages', 'Create page'],
	['/settings', 'Manage your settings'],
] as const;

test.describe('every dashboard route renders', () => {
	for (const [route, marker] of ROUTES) {
		test(route, async ({ page, problems }) => {
			await page.goto(`/commera${route}`);
			await expect(page.locator('body')).toContainText(marker);
			await page.waitForLoadState('networkidle');
			expect(realProblems(problems)).toEqual([]);
		});
	}
});
