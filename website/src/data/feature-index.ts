import { FEATURES } from './features';
import { INDIA } from './india';

export const introduction = 'Build your storefront, ship orders, and keep stock and accounts in sync with every sale.';

export const highlights = [
	{
		label: 'Storefront',
		href: '/#storefront',
		og: { illustration: 'shop.svg' },
		summary: 'List a product once and let shoppers pick their size and colour on the same page.',
	},
	{
		...FEATURES.inventory,
		summary: 'See what’s available, reserved, or running low for each variant across warehouses.',
	},
	{
		...FEATURES.fulfilment,
		summary: 'Split an order into parcels, print labels, and send tracking updates as each one ships.',
	},
	{
		...FEATURES.accounting,
		summary: 'Set tax rates and see every sale and refund in your ERPNext financial reports.',
	},
	{
		...FEATURES.aiAgents,
		summary: 'Ask Flow what to reorder or get help designing your storefront with AI.',
	},
	{
		...FEATURES.customisations,
		summary: 'Design pages, automate follow-ups, and build apps for the way your team works.',
	},
	{
		...FEATURES.giftCards,
		summary: 'Let shoppers send a gift card today or pick a date for it to arrive.',
	},
];

export const audiences = [
	{
		...FEATURES.business,
		summary: 'Give each business its own prices and credit limit. Send quotes for bulk orders.',
	},
	{
		...INDIA,
		summary: 'Accept UPI, issue GST invoices, and ship across India with Shiprocket.',
	},
];

export const moreFeatures = [
	{ label: 'Themes', icon: 'panels-top-left', href: '/#themes', summary: 'Build a theme from a prompt or by hand.' },
	{ label: 'Global markets', icon: 'globe', href: '/#markets', summary: 'Offer local prices, currencies, and languages.' },
	{ label: 'Payments & shipping', icon: 'truck', href: '/#integrations', summary: 'Connect payment providers and couriers.' },
	{ label: 'Merchant dashboard', icon: 'layout-dashboard', href: '/#platform', summary: 'Check sales and orders waiting to ship.' },
	{ label: 'Helpdesk', icon: 'users', href: '/#helpdesk', summary: 'See order details on support tickets.' },
	{ label: 'Discounts', icon: 'tag', href: '/#discounts', summary: 'Test coupons and offers before they go live.' },
	{ label: 'Product reviews', icon: 'star', href: '/#reviews', summary: 'Choose which customer reviews to publish.' },
	{ label: 'Customer emails', icon: 'mail', href: '/#emails', summary: 'Send back-in-stock alerts to shoppers.' },
	{ label: 'Storefront analytics', icon: 'chart-column', href: '/#analytics', summary: 'Find out where shoppers leave checkout.' },
];
