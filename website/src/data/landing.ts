export interface ScreenItem {
	slug:
		| 'dashboard'
		| 'orders'
		| 'products'
		| 'inventory'
		| 'revenue'
		| 'discounts'
		| 'editor'
		| 'builder';
	symbol: string;
	label: string;
	title: string;
	copy: string;
	height: number;
}

export const LINKS = {
	site: 'https://commera.app/',
	signup: 'https://dashboard.frappe.io/dashboard/signup?product=commera',
	storefront: 'https://uat.commera.app',
	dashboard: 'https://uat.commera.app/commera',
	docs: 'https://docs.bwh.tech/commera',
	onboarding: 'https://cal.com/rl0007/commera-onboarding',
	github: 'https://github.com/bwhtech/commera',
} as const;

export const NAV_LINKS = [
	{ href: '#platform', label: 'Platform' },
	{ href: '#themes', label: 'Themes' },
	{ href: '#discounts', label: 'Discounts' },
	{ href: '#agents', label: 'AI agents' },
	{ href: '#integrations', label: 'Integrations' },
	{ href: '#pricing', label: 'Pricing' },
] as const;

export const SCREENS: ScreenItem[] = [
	{
		slug: 'dashboard',
		symbol: 'layout-dashboard',
		label: 'Overview',
		title: 'Merchant dashboard',
		copy: 'Follow revenue over the last twelve months and see which orders still need to ship.',
		height: 688,
	},
	{
		slug: 'orders',
		symbol: 'shopping-bag',
		label: 'Orders',
		title: 'Order management',
		copy: 'Split one order into several packages. Track each shipment and see which items still need to ship.',
		height: 618,
	},
	{
		slug: 'products',
		symbol: 'store',
		label: 'Products',
		title: 'Product catalogue',
		copy: 'Organise collections, price variants and publish products in multiple languages.',
		height: 665,
	},
	{
		slug: 'inventory',
		symbol: 'package',
		label: 'Inventory',
		title: 'Inventory by variant',
		copy: 'See what’s on hand, what’s committed to orders and what’s available to sell.',
		height: 638,
	},
	{
		slug: 'revenue',
		symbol: 'book-open',
		label: 'Revenue',
		title: 'Revenue report',
		copy: 'Compare sales, average order value and refunds. Trace payments back to invoices in your books.',
		height: 586,
	},
	{
		slug: 'discounts',
		symbol: 'tag',
		label: 'Discounts',
		title: 'Coupons and discounts',
		copy: 'Track redemptions, remaining uses and total savings for automatic offers and discount codes.',
		height: 566,
	},
	{
		slug: 'editor',
		symbol: 'panels-top-left',
		label: 'Editor',
		title: 'Visual theme editor',
		copy: 'Arrange sections, update copy and preview the storefront at different screen sizes before you publish.',
		height: 611,
	},
	{
		slug: 'builder',
		symbol: 'sparkles',
		label: 'Builder',
		title: 'AI theme design in Builder',
		copy: 'Describe your store to Builder’s AI. Refine the layout, typography and product sections on the canvas.',
		height: 607,
	},
];

export const PAYMENT_PARTNERS = [
	{ file: 'stripe.svg', width: 88, height: 37, alt: 'Stripe' },
	{ file: 'razorpay.svg', width: 142, height: 30, alt: 'Razorpay' },
	{ file: 'telr.webp', width: 80, height: 39, alt: 'Telr' },
	{ file: 'tabby.svg', width: 100, height: 29, alt: 'Tabby' },
] as const;

export const SHIPPING_PARTNERS = [
	{ file: 'shiprocket.svg', width: 143, height: 34, alt: 'Shiprocket', tag: 'Rates & labels' },
	{ file: 'aftership.svg', width: 134, height: 32, alt: 'AfterShip', tag: 'Live tracking' },
] as const;

export const AGENT_PROTOCOLS = [
	{
		symbol: 'sparkles',
		label: 'Merchant dashboard agent',
		copy: 'Ask about sales, find products running low or draft a discount right in your dashboard.',
	},
	{
		symbol: 'workflow',
		label: 'MCP server',
		copy: 'Connect your preferred AI agent to Commera so it can work with your catalogue and orders.',
	},
	{
		symbol: 'globe',
		label: 'WebMCP storefront',
		copy: 'Let shoppers use browser agents to find products, check availability and build a cart.',
	},
] as const;

export const AGENT_CONVERSATIONS = [
	{
		topic: 'Stock',
		question: 'What needs restocking?',
		answer: 'Two variants are running low.',
		rows: [
			['Speckled pitcher · Delft', '3 left'],
			['Enamel bowl · Sage', '6 left'],
		],
	},
	{
		topic: 'Sales',
		question: 'How were sales today?',
		answer: 'Sales are up 18% compared with yesterday.',
		rows: [
			['Total sales', '$2,478'],
			['Orders', '32'],
		],
	},
	{
		topic: 'Discounts',
		question: 'Draft a weekend offer',
		answer: 'Here’s a draft for your tableware collection, ready for review.',
		rows: [
			['Discount code', 'WEEKEND15'],
			['Saturday and Sunday', '15% off'],
		],
	},
] as const;

export const DISCOUNT_OFFERS = [
	{
		title: '15% off a first order',
		copy: 'Give new customers 15% off with WELCOME15. Set a limit on how much they can save.',
	},
	{
		title: 'Buy two, get one free',
		copy: 'Choose which products qualify, what shoppers get and how many times the offer applies per order.',
	},
	{
		title: 'Free shipping over $75',
		copy: 'Pick eligible delivery options and decide whether the offer combines with other discounts.',
	},
] as const;
