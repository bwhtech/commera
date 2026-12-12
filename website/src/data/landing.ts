export interface ScreenItem {
	slug:
		| 'dashboard'
		| 'orders'
		| 'products'
		| 'product-page'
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

const docs = 'https://docs.bwh.tech/commera';

export const LINKS = {
	site: 'https://commera.app/',
	plans: 'https://frappe.io/cloud/pricing',
	signup: 'https://dashboard.frappe.io/dashboard/signup?product=commera',
	storefront: 'https://uat.commera.app',
	dashboard: 'https://uat.commera.app/commera',
	docs,
	themeGuide: `${docs}/build-a-theme/overview`,
	pluginGuide: `${docs}/build-a-plugin/overview`,
	onboarding: 'https://cal.com/rl0007/commera-onboarding',
	github: 'https://github.com/bwhtech/commera',
} as const;

export const NAV_LINKS = [
	{ href: '#storefront', label: 'Storefront' },
	{ href: '#integrations', label: 'Integrations' },
	{ href: '#agents', label: 'AI agents' },
	{ href: '#platform', label: 'Dashboard' },
	{ href: '#discounts', label: 'Discounts' },
	{ href: '#pricing', label: 'Pricing' },
] as const;

export const PRODUCT_SCREENS: ScreenItem[] = [
	{
		slug: 'products',
		symbol: 'tag',
		label: 'Products',
		title: 'Enter the details once',
		copy: 'Add photos, prices and sizes to one listing instead of creating a separate one for every colour.',
		height: 847,
	},
	{
		slug: 'product-page',
		symbol: 'store',
		label: 'Product page',
		title: 'Ready for shoppers',
		copy: 'Commera builds the product page for you. Shoppers can pick a colour, check the photo and choose their size.',
		height: 847,
	},
];

export const STOREFRONT_SCREENS: ScreenItem[] = [
	{
		slug: 'builder',
		symbol: 'sparkles',
		label: 'Builder',
		title: 'Design your store with AI',
		copy: 'Describe what you sell and the look you want. Commera drafts a layout you can edit.',
		height: 607,
	},
	{
		slug: 'editor',
		symbol: 'panels-top-left',
		label: 'Editor',
		title: 'Powerful theming engine',
		copy: 'Shape every page, from your home page to your product listings. Choose filters, sorting and layout, then preview on desktop and mobile.',
		height: 611,
	},
];

export const DASHBOARD_SCREENS: ScreenItem[] = [
	{
		slug: 'orders',
		symbol: 'shopping-bag',
		label: 'Ship orders',
		title: 'Order management',
		copy: 'Order #01835 went out in parts. One parcel arrived, one shipped and one still needs packing.',
		height: 618,
	},
	{
		slug: 'inventory',
		symbol: 'package',
		label: 'Check stock',
		title: 'Inventory by variant',
		copy: 'Before promising the last item to a customer, check how many are already reserved.',
		height: 638,
	},
	{
		slug: 'revenue',
		symbol: 'book-open',
		label: 'Match payments',
		title: 'Revenue report',
		copy: 'Compare sales, average order value and refunds. Trace payments back to invoices in your books.',
		height: 586,
	},
	{
		slug: 'dashboard',
		symbol: 'layout-dashboard',
		label: 'Track sales',
		title: 'Merchant dashboard',
		copy: 'See how sales compare with last month and how many orders still need to ship.',
		height: 688,
	},
];

export const DISCOUNT_SCREEN: ScreenItem = {
	slug: 'discounts',
	symbol: 'tag',
	label: 'Track offers',
	title: 'Coupons and discounts',
	copy: 'Track redemptions, remaining uses and total savings for automatic offers and discount codes.',
	height: 566,
};

export const SCREENS: ScreenItem[] = [
	...PRODUCT_SCREENS,
	...STOREFRONT_SCREENS,
	...DASHBOARD_SCREENS,
	DISCOUNT_SCREEN,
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
		label: 'Plan your next reorder',
		copy: 'Ask which sizes and colours are running low so you can reorder the right variants.',
	},
	{
		symbol: 'workflow',
		label: 'Use your own AI assistant',
		copy: 'Connect an AI assistant through MCP to look up products and orders in Commera.',
	},
	{
		symbol: 'globe',
		label: 'Help shoppers fill their cart',
		copy: 'Shoppers can ask their browser’s AI assistant to find a size in stock and add it to their cart.',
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
