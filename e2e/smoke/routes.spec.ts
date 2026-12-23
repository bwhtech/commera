import { expect, realProblems, test } from '../lib/fixtures';

const ROUTES = [
	['/', 'Your store is'],
	['/orders', 'To ship'],
	['/products', 'Add product'],
	['/collections', 'Create collection'],
	['/attributes', 'New option'],
	['/inventory', 'Add stock'],
	['/inventory/adjustments', 'Reason'],
	['/pricing', 'Edit prices'],
	['/discounts', 'Create discount'],
	['/customers', 'Newest customers'],
	['/reviews', 'Unpublished'],
	// The e2e bench has no Insights app, so each report asks for it.
	['/analytics/sales', 'Analytics needs Frappe Insights'],
	['/analytics/storefront', 'Analytics needs Frappe Insights'],
	['/analytics/inventory', 'Analytics needs Frappe Insights'],
	['/analytics/customers', 'Analytics needs Frappe Insights'],
	['/storefront/theme', 'Built with sections'],
	['/storefront/menus', 'Create menu'],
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
