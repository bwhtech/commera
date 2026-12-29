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
		| 'builder'
		| 'helpdesk';
	symbol: string;
	label: string;
	title: string;
	copy: string;
	height: number;
}

const docs = 'https://docs.bwh.tech/commera';

// The preload and picture must select the same file at each hero breakpoint.
export const SHOP_IMAGE = {
	sizes: '(max-width: 540px) 77.5vw, (max-width: 830px) min(75.6vw, 460px), (max-width: 1080px) 40vw, min(38vw, 530px)',
	srcset: [384, 540, 672, 800, 960, 1080]
		.map((width) => `/assets/landing/shop-${width}.avif ${width}w`)
		.join(', '),
};

export const LINKS = {
	site: 'https://commera.app/',
	plans: 'https://frappe.io/cloud/new/pricing',
	helpdesk: 'https://frappe.io/helpdesk',
	signup: 'https://dashboard.frappe.io/r/b97f2b75c8?product=commera&utm_source=commera.app',
	storefront: 'https://demo.commera.app',
	dashboard: 'https://demo.commera.app/demo',
	docs,
	themeGuide: `${docs}/build-a-theme/overview`,
	pluginGuide: `${docs}/build-a-plugin/overview`,
	onboarding: 'https://cal.com/rl0007/commera-onboarding',
	github: 'https://github.com/bwhtech/commera',
	features: '/features/',
	fulfilment: '/features/order-fulfilment/',
	aiAgents: '/features/ai-agents/',
	accounting: '/features/accounting/',
	india: '/india/',
	inventory: '/features/inventory-management/',
	business: '/features/sell-to-businesses/',
	customisations: '/features/customisations/',
	framework: 'https://frappe.io/framework',
	privacy: '/privacy/',
	terms: '/terms/',
	report: '/report/',
	reportApi: 'https://uat.commera.app/api/method/commera_report',
} as const;

/** The business that operates Commera Cloud, as named on the legal pages. */
export const LEGAL = {
	entity: 'BWH Technologies LLP',
	llpin: 'ACL\u20110993',
	address: ['C/O Mohd Afzal Nagaria, Majid Road, Vrindavan Colony, Mata Santosi Ward', 'Jagdalpur, Bastar, Chhattisgarh 494001, India'],
	email: 'team@bwh.tech',
} as const;

export const NAV_LINKS = [
	{ href: '/#storefront', label: 'Storefront' },
	{ href: '/#integrations', label: 'Integrations' },
	{ href: '/#agents', label: 'AI agents' },
	{ href: '/#platform', label: 'Dashboard' },
	{ href: '/#pricing', label: 'Pricing' },
	{ href: '/changelog/', label: 'Changelog' },
] as const;

export const PRODUCT_SCREENS: ScreenItem[] = [
	{
		slug: 'products',
		symbol: 'tag',
		label: 'Products',
		title: 'Sophisticated listing, made simple',
		copy: 'Add photos, prices, and sizes to one listing instead of creating a separate one for every colour.',
		height: 847,
	},
	{
		slug: 'product-page',
		symbol: 'store',
		label: 'Product page',
		title: 'Ready for shoppers',
		copy: 'Commera builds the product page for you. Shoppers can pick a colour, check the photo, and choose their size.',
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
		copy: 'Shape every page, from your home page to your product listings. Choose filters, sorting, and layout, then preview on desktop and mobile.',
		height: 611,
	},
];

export const DASHBOARD_SCREENS: ScreenItem[] = [
	{
		slug: 'orders',
		symbol: 'shopping-bag',
		label: 'Ship orders',
		title: 'Order management',
		copy: 'Order #01835 went out in parts. One parcel arrived, one shipped, and one still needs packing.',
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
		copy: 'Compare sales, average order value, and refunds. Trace payments back to invoices in your books.',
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
	copy: 'Track redemptions, remaining uses, and total savings for automatic offers and discount codes.',
	height: 566,
};

export const HELPDESK_SCREEN: ScreenItem = {
	slug: 'helpdesk',
	symbol: 'package',
	label: 'Helpdesk',
	title: 'A missing item in order #01835',
	copy: 'Maya’s mugs shipped in a second box. Custom fields on her Helpdesk ticket show the order number, carrier, and package status alongside her message.',
	height: 591,
};

export const SCREENS: ScreenItem[] = [
	...PRODUCT_SCREENS,
	...STOREFRONT_SCREENS,
	...DASHBOARD_SCREENS,
	DISCOUNT_SCREEN,
	HELPDESK_SCREEN,
];

export const PAYMENT_PARTNERS = [
	{ file: 'stripe.svg', width: 88, height: 37, alt: 'Stripe' },
	{ file: 'razorpay.svg', width: 142, height: 30, alt: 'Razorpay' },
	{ file: 'telr.webp', width: 80, height: 39, alt: 'Telr' },
	{ file: 'tabby.svg', width: 100, height: 29, alt: 'Tabby' },
	{ file: 'mpesa.svg', width: 136, height: 50, alt: 'M-Pesa' },
] as const;

export const SHIPPING_PARTNERS = [
	{ file: 'shiprocket.svg', width: 143, height: 34, alt: 'Shiprocket', tag: 'Rates & labels' },
	{ file: 'aftership.svg', width: 134, height: 32, alt: 'AfterShip', tag: 'Live tracking' },
] as const;

export const DISCOUNT_TAGS = [
	'Coupon codes',
	'Automatic',
	'Buy X Get Y',
	'Free shipping',
	'Test Cart',
] as const;

export const MARKET_LOCALES = [
	{
		id: 'en',
		label: 'EN · USD',
		dir: 'ltr',
		lang: 'en',
		url: '/en/us/canvas-chore-jacket',
		store: 'ATELIER GOODS',
		title: 'Canvas chore jacket',
		meta: 'Rust · In stock',
		price: '$128.00',
		cta: 'Add to cart',
		progressLabel: 'English · Primary market',
		progressPct: 100,
	},
	{
		id: 'ar',
		label: 'العربية · AED',
		dir: 'rtl',
		lang: 'ar',
		url: '/ar/ae/canvas-chore-jacket',
		store: 'ATELIER GOODS',
		title: 'سترة كانفاس كلاسيكية',
		meta: 'صدئ · متوفر للشحن',
		price: '\u20C3\u00A0470',
		cta: 'أضف إلى السلة',
		progressLabel: 'Arabic · Translated & RTL',
		progressPct: 96,
	},
] as const;

export const FUNNEL_STEPS = [
	{ label: 'Viewed', count: 4820 },
	{ label: 'Added to cart', count: 1190 },
	{ label: 'Checkout', count: 412 },
	{ label: 'Purchased', count: 184 },
] as const;

export const FUNNEL_SOURCES = [
	{ label: 'Google', share: '48%', ai: false },
	{ label: 'Direct', share: '31%', ai: false },
	{ label: 'ChatGPT & AI', share: '14%', ai: true },
] as const;

export const CUSTOMER_EMAILS = [
	{
		tone: 'accent',
		title: 'Back in stock',
		subject: 'Canvas chore jacket (Rust, M) is back',
		detail: 'Sent automatically when inventory restocks',
		pill: '24 notified',
	},
	{
		tone: 'success',
		title: 'Order shipped',
		subject: 'Order #01835 is on its way',
		detail: 'Includes live carrier tracking and parcel items',
		pill: 'Tracking link',
	},
	{
		tone: 'neutral',
		title: 'Refund issued',
		subject: 'Partial refund processed · $64.00',
		detail: 'Preview any template and send yourself a test',
		pill: 'Custom template',
	},
] as const;

export const BUILT_IN_ESSENTIALS = [
	{
		icon: 'checkout',
		title: 'Guest checkout & COD',
		copy: 'Passwordless email-code sign-in, trackable order links, and Cash on Delivery rules.',
	},
	{
		icon: 'pickup',
		title: 'Store pickup',
		copy: 'Let shoppers collect orders from any warehouse or retail branch.',
	},
	{
		icon: 'returns',
		title: 'Returns & partial refunds',
		copy: 'Log return reasons and restock returned items straight back into your books.',
	},
	{
		icon: 'seo',
		title: 'SEO & Google Shopping',
		copy: 'Sitemaps, dynamic OG cards, llms.txt, and a live Google Merchant feed.',
	},
	{
		icon: 'search',
		title: 'Instant search & wishlists',
		copy: 'Typeahead search, faceted filters, size charts, and shareable cart links.',
	},
	{
		icon: 'webhooks',
		title: 'Signed webhooks',
		copy: 'HMAC-verified events with automatic retries, delivery logs, and replay.',
	},
] as const;
