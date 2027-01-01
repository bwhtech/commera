import type { Question } from '../components/FaqAccordion.astro';
import { LINKS } from './landing.ts';
import { plans, policy } from './shopify.ts';

export type PlanCostLevel = 1 | 2 | 3 | 4;
export type TextPart = string | { text: string; href: string } | { nowrap: string } | { meter: 1 | 2 | 3 };
export type RichText = string | TextPart[];

export interface TierRow {
	label: string;
	value: string;
	cost: PlanCostLevel | 'range';
}

export interface FeatureCell {
	value?: RichText;
	note?: RichText;
	tiers?: TierRow[];
	wideTiers?: boolean;
	tone?: 'win';
}

export interface FeatureGroup {
	id: string;
	short: string;
	rest: string;
	/** The optional country limits a row to visitors in that market. */
	rows: [name: string, ours: FeatureCell, theirs: FeatureCell, only?: 'IN'][];
}

const gatewayTiers: TierRow[] = plans.map((plan, index) => ({
	label: plan.name,
	value: `${plan.rate}%`,
	cost: (index + 1) as PlanCostLevel,
}));

const staffTiers: TierRow[] = plans.map((plan, index) => ({
	label: plan.name,
	value: plan.staff === Infinity ? 'Unlimited' : String(plan.staff),
	cost: (index + 1) as PlanCostLevel,
}));

export const featureGroups: FeatureGroup[] = [
	{
		id: 'features-ownership',
		short: 'Ownership',
		rest: ' and control',
		rows: [
			[
				'Hosting',
				{ value: 'Your own VM, or any server', note: ['Full VM access on ', { text: 'Frappe Hosting', href: policy.hosting }] },
				{ value: 'Included in subscription' },
			],
			[
				'Platform source',
				{
					value: 'Open source: read, change, and self-host it',
					note: [{ nowrap: 'AGPL-3.0' }, ' on ', { text: 'GitHub', href: LINKS.github }],
					tone: 'win',
				},
				{ value: 'Proprietary' },
			],
			[
				'Data access',
				{ value: 'Full database on your server', tone: 'win' },
				{ value: 'Exports & APIs' },
			],
			[
				'Leaving',
				{ value: 'Take the code, database, and files', tone: 'win' },
				{ value: 'Export data, rebuild the store elsewhere' },
			],
			[
				'Extensions',
				{ value: 'Frappe apps & plugins' },
				{ value: 'Shopify App Store' },
			],
		],
	},
	{
		id: 'features-payments',
		short: 'Payments',
		rest: ' and fees',
		rows: [
			[
				'Third-party gateway fee',
				{ value: '0%', note: 'No platform surcharge; gateway rates still apply', tone: 'win' },
				{ tiers: gatewayTiers },
			],
			[
				'Manual COD in India',
				{ value: '0%' },
				{ value: '0%' },
				'IN',
			],
			[
				'UPI in India',
				{ value: 'Through a supported gateway' },
				{ value: 'Through a third-party gateway' },
				'IN',
			],
			[
				'Cash on delivery',
				{
					value: 'Confirmation, capped fee, and partial collection',
					note: 'Plus COD-only and prepaid-only discounts',
					tone: 'win',
				},
				{
					value: 'Manual payment only',
					note: 'Fees, confirmation, partial collection, and COD discounts need apps',
				},
			],
		],
	},
	{
		id: 'features-storefront',
		short: 'Storefront',
		rest: ' and checkout',
		rows: [
			[
				'Products',
				{ value: 'Unlimited' },
				{ value: 'Unlimited' },
			],
			[
				'Variants per product',
				{ value: 'Up to 10,000', tone: 'win' },
				{ value: 'Up to 2,048' },
			],
			[
				'Separate page per colour',
				{
					value: 'Included for every product',
					note: 'Each colour gets its own URL, photos, and size picker',
					tone: 'win',
				},
				{
					tiers: [
						{ label: 'Basic–Advanced', value: 'Not available', cost: 'range' },
						{ label: 'Plus', value: 'Available', cost: 4 },
					],
					wideTiers: true,
				},
			],
			[
				'Checkout changes',
				{ value: 'Custom templates & hooks', note: 'Server-side code included' },
				{
					tiers: [
						{ label: 'Basic–Advanced', value: 'Standard', cost: 'range' },
						{ label: 'Plus', value: 'Custom extensions', cost: 4 },
					],
					wideTiers: true,
				},
			],
			[
				'Reviews and wishlist',
				{
					value: 'Built in, no app needed',
					note: 'Verified-purchase reviews and customer wishlists',
					tone: 'win',
				},
				{
					value: 'Third-party apps',
					note: 'Storefront reviews and wishlists are not built in',
				},
			],
			[
				'Gift cards',
				{
					value: 'Included, with ledger accounting',
					note: ['Liability and breakage post to the ledger. ', { text: 'See gift cards', href: LINKS.giftCards }],
					tone: 'win',
				},
				{
					value: 'Included',
					note: 'Tracks balances; liability and breakage entries need accounting software',
				},
			],
			[
				'Abandoned checkout emails',
				{ value: 'Built-in automation', note: 'Editable in visual builder' },
				{ value: 'Built-in automation' },
			],
		],
	},
	{
		id: 'features-staff',
		short: 'Staff',
		rest: ' and fulfilment',
		rows: [
			[
				'Additional staff',
				{ value: 'Unlimited', note: 'No per-user charge', tone: 'win' },
				{ tiers: staffTiers },
			],
			[
				'Inventory',
				{
					value: 'Full inventory system',
					note: ['Stock ledger, valuation, transfers, batches, and serial numbers in ', { text: 'ERPNext', href: policy.erpnextInventory }],
					tone: 'win',
				},
				{ value: 'Inventory by location' },
			],
			[
				'Live carrier rates',
				{
					value: 'Included at no extra cost',
					note: 'With markups, handling fees, and backup rates',
					tone: 'win',
				},
				{
					value: ['Advanced ', { meter: 3 }, ' and up'],
					note: ['Grow ', { meter: 2 }, ' needs annual billing or an add-on'],
				},
			],
			[
				'Local pickup',
				{ value: 'Pickup warehouses' },
				{ value: 'Pickup locations' },
			],
			[
				'Retail POS',
				{ value: 'ERPNext POS included', note: 'No extra cost' },
				{ value: 'Shopify POS', note: 'Pro costs extra' },
			],
		],
	},
	{
		id: 'features-accounting',
		short: 'Accounting',
		rest: ' and support',
		rows: [
			[
				'ERP',
				{ value: 'ERPNext included', note: 'Sales, purchasing, stock, and accounts in one database', tone: 'win' },
				{ value: 'Connector or API' },
			],
			[
				'General ledger',
				{
					value: 'Full double-entry accounting',
					note: ['Profit & loss, balance sheet, and trial balance. ', { text: 'See accounting', href: LINKS.accounting }],
					tone: 'win',
				},
				{ value: 'Accounting integration' },
			],
			[
				'Invoices',
				{ value: 'Built-in invoicing', note: 'Tax, payments, and credit notes post to the ledger' },
				{ value: 'Order invoices & apps' },
			],
			[
				'Support inbox',
				{ value: 'Frappe Helpdesk', note: 'Separate app, free' },
				{ value: 'Shopify Inbox', note: 'Built-in chat' },
			],
		],
	},
	{
		id: 'features-markets',
		short: 'Markets',
		rest: ' and tools',
		rows: [
			[
				'Languages',
				{ value: 'Translations & RTL' },
				{ value: 'Multiple languages', note: 'With compatible themes' },
			],
			[
				'Market prices',
				{ value: 'Price lists by market' },
				{ value: 'Markets & FX conversion', note: 'Where supported' },
			],
			[
				'Workflow automations',
				{ value: 'Built-in visual builder', note: 'Templates, store events & ERPNext actions' },
				{ value: 'Shopify Flow', note: ['HTTP requests need Grow ', { meter: 2 }, ' or higher'] },
			],
			[
				'AI assistant',
				{ value: 'Frappe Flow' },
				{ value: 'Sidekick' },
			],
			[
				'Product imports',
				{ value: 'Spreadsheet mapping' },
				{ value: 'Product CSV' },
			],
		],
	},
];

export const countRows = (country: 'IN' | 'US', groups = featureGroups) =>
	groups.flatMap((group) => group.rows).filter(([, , , only]) => !only || only === country).length;

export const faq: Question[] = [
	['Is Commera free?', [
		'The software is free under ', { text: 'AGPL-3.0', href: LINKS.github },
		'. You pay for hosting, implementation, and any services you use. ',
		{ text: 'Frappe Hosting', href: policy.hosting }, ' starts at ₹2,500 or $25 per month. You can also run your own server.',
	]],
	['Can I leave Frappe Hosting?', [
		'Yes. ', { text: 'Frappe Hosting', href: policy.hosting },
		' gives you full VM access, so you can take your code, database, and files to another server. Plan and test it like any server migration. Third-party plugins, gateways, and couriers keep their own terms.',
	]],
	['Who owns my data?', 'You do. Products, customers, orders, and accounts sit in the database on your server. You can open it, back it up, and export from it. Gateways and couriers keep their own records.'],
	['Can I change the code?', [
		'Yes. ', { text: 'Commera is open source', href: LINKS.github },
		' under AGPL-3.0, so you can read it, change it, and extend it with Frappe apps and plugins. If people use your modified version over a network, the licence asks you to offer them its source code.',
	]],
	['What if my gateway processes UPI for free?', [
		{ text: 'Shopify’s third-party transaction fee', href: policy.fees },
		' can still apply even if your gateway charges nothing. Commera adds no fee of its own.',
	]],
	['Can I use Shopify Payments in India?', [
		'India isn’t on ', { text: 'Shopify’s list of supported countries', href: policy.countries },
		'. Eligible US stores can use Shopify Payments to avoid the ',
		{ text: 'third-party transaction fee', href: policy.fees }, ' on those payments. Card processing costs still apply.',
	]],
	["What if I already use ERPNext?", "Commera uses the ERPNext items, stock, and sales documents on your site. With Shopify, a connector or your own integration has to transfer orders and stock changes between systems."],
	["Can I move my Shopify catalogue?", "Export products, map the spreadsheet columns, and check a sample of sizes, prices, and stock before importing the full catalogue. Translations have a separate CSV import. Plan a separate migration for customers and order history."],
	["When is Shopify a better fit?", "Consider Shopify if you rely on Shop Pay, a specific Shopify app, or Shopify retail hardware. A solo store using Shopify Payments may also pay less than the hosting example here. In any case, Shopify is proprietary, so someone else controls the platform your store runs on."],
];
