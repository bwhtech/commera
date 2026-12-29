export const INTRO =
	'Commera is powered by ERPNext. You get a battle-tested accounting system on Day 1 without the hassle of manual entries. You focus on order fulfilment, ledgers are maintained automagically.';

export const ACCOUNTING_IMAGES = '/assets/accounting/';

export const LEDGER_FLOW = {
	id: 'erpnext-backend',
	badge: 'Powered by ERPNext',
	title: 'You make customers happy, we handle the Ledger.',
	copy: 'You don’t need an ERP integration or separate accounting software. Everything you need is right here, right when you need it.',
	width: 1800,
	height: 1075,
	tabs: [
		{
			id: 'order-payment',
			label: 'Order & payment',
			icon: 'shopping-bag',
			alt: 'Commera order detail screen for ORD-01328 showing three items totalling $286.00, $22.88 tax, and a $308.88 Stripe payment.',
		},
		{
			id: 'sales-invoice',
			label: 'Sales Invoice',
			icon: 'receipt-text',
			alt: 'ERPNext Sales Invoice INV-26-0001 for Maya George with Update Stock enabled, three line items, and linked Credit Note status.',
		},
		{
			id: 'general-ledger',
			label: 'General Ledger',
			icon: 'book-open',
			alt: 'ERPNext General Ledger showing balanced Debit and Credit entries of $909.28 across INV-26-0001, PAY-26-00001, Credit Note CN-26-0001, and refund PAY-26-00002.',
		},
	],
	pillars: [
		{
			title: 'Double-entry by default',
			copy: 'Every invoice, payment, and credit note posts balanced debits and credits.',
		},
		{
			title: 'Perpetual inventory & COGS',
			copy: 'Stock value and Cost of Goods Sold update with every sale and return.',
		},
		{
			title: 'Clean partial refunds',
			copy: 'Refunding an item issues a Credit Note that reverses tax, revenue, and stock.',
		},
		{
			title: 'Audit-ready trail',
			copy: 'Trace any figure in a report straight back to its voucher and order.',
		},
	],
} as const;

export const REPORTS_SHOWCASE = {
	id: 'financial-reports',
	title: 'Real financial statements, in real time.',
	copy: 'Always stay on top of your financials with best-in-class reporting.',
	width: 1800,
	height: 1075,
	tabs: [
		{
			id: 'profit-and-loss',
			label: 'Profit & Loss',
			icon: 'trending-up',
			alt: 'ERPNext Profit and Loss Statement for Atelier Goods showing $405,914.00 total income, $274,845.00 expense, $131,069.00 net profit, and quarterly bar chart.',
		},
		{
			id: 'balance-sheet',
			label: 'Balance Sheet',
			icon: 'chart-column',
			alt: 'ERPNext Balance Sheet for Atelier Goods showing $254,294.12 total assets, $3,425.12 liabilities, $119,800.00 equity, and $131,069.00 provisional profit.',
		},
		{
			id: 'trial-balance',
			label: 'Trial Balance',
			icon: 'book-open',
			alt: 'ERPNext Trial Balance report showing Opening, Debit, Credit, and Closing columns across Assets, Liabilities, Equity, and Income.',
		},
		{
			id: 'store-revenue',
			label: 'Store Revenue',
			icon: 'layout-dashboard',
			alt: 'Commera Analytics Revenue report showing gross order value, order count, average order value, refunded total, and revenue chart.',
		},
	],
} as const;

export const TAXATION_SECTION = {
	id: 'taxation',
	title: 'Taxation baked in.',
	copy: 'Easily configure tax rules and assign them at store or product level.',
	image: 'tax-settings',
	width: 1600,
	height: 1120,
	alt: 'Commera Tax Settings showing US Sales Tax 8%, Reduced Rate 5% default product tax, and a live shopper price preview before enabling tax-inclusive pricing.',
	points: [
		{
			title: 'Tax-inclusive or added at checkout',
			copy: 'Preview exact tax and shopper totals before changing how prices display.',
		},
		{
			title: 'Store, product, and market rates',
			copy: 'Set a store rate, override individual products, and assign templates per market.',
		},
		{
			title: 'ERPNext Tax Rules & B2B tax IDs',
			copy: 'Collect tax IDs at checkout and post each rule to the right ERPNext account.',
		},
	],
} as const;

export const INDIA_GST_SECTION = {
	id: 'india-gst',
	title: 'India GST, built right in.',
	copy: 'Add your GSTIN, choose your business address, and set product rates. Commera calculates GST at checkout and shows the tax breakdown on each invoice.',
	width: 1800,
	height: 1230,
	tabs: [
		{
			id: 'india-gst-settings',
			label: 'GST settings',
			icon: 'layers',
			alt: 'Commera India GST settings showing Registered for GST status, GSTIN 27AABCK4821M1Z5, Maharashtra address, Output GST templates, and expanded GST compliance settings.',
		},
		{
			id: 'gst-tax-invoice',
			label: 'GST tax invoice',
			icon: 'receipt-text',
			alt: 'Commera GST Tax Invoice for Kora Studio Pvt. Ltd. billed to Meridian Retail LLP showing GSTINs, HSN codes 69120010 and 62114290, CGST and SGST tax summary, and total ₹20,858.00.',
		},
	],
	highlights: [
		{
			title: 'Auto CGST, SGST, and IGST',
			copy: 'Commera uses your registration and the place of supply to work out the tax split.',
		},
		{
			title: 'HSN / SAC & slab rates',
			copy: 'Set a default rate and choose a different rate or exemption for individual products.',
		},
		{
			title: 'B2B GSTIN at checkout',
			copy: 'Commera checks the format of a business buyer’s GSTIN at checkout and prints it on the invoice.',
		},
		{
			title: 'GSTR-1, GSTR-3B, and e-Invoice',
			copy: 'Prepare returns from your invoices. Connect the government portals to generate e-Invoices and e-Waybills.',
		},
	],
} as const;

export const QUESTIONS: [string, string][] = [
	[
		'Do I need QuickBooks, Xero, or Tally alongside Commera?',
		'No. Invoices, payments, credit notes, stock valuation, and financial statements already live in ERPNext. You can also export any report as CSV or Excel anytime.',
	],
	[
		'Are the books really double-entry?',
		'Yes. Every order, tax line, payment, COGS entry, and refund posts balanced Debit and Credit rows in the General Ledger.',
	],
	[
		'Can my accountant access reports without changing my storefront?',
		'Yes. Give your accountant or CA an Accounts role in ERPNext to review the General Ledger, Profit & Loss, Balance Sheet, Trial Balance, and tax filings without touching your store.',
	],
	[
		'How does India GST work out of the box?',
		'Add your GSTIN and business address in Settings → Taxes, then check your product rates and HSN codes. Commera calculates GST at checkout and uses the same figures for tax invoices and returns.',
	],
	[
		'Can I sell across multiple countries with different tax rates?',
		'Yes. Set a default store rate, override products with reduced or zero-rated templates, and assign tax templates per market or ERPNext Tax Rules.',
	],
];

export const MARKDOWN_STORIES = [
	{
		title: LEDGER_FLOW.title,
		copy: LEDGER_FLOW.copy,
		path: ACCOUNTING_IMAGES + 'general-ledger',
		alt: LEDGER_FLOW.tabs[2].alt,
	},
	...LEDGER_FLOW.pillars,
	{
		title: REPORTS_SHOWCASE.title,
		copy: REPORTS_SHOWCASE.copy,
		path: ACCOUNTING_IMAGES + 'profit-and-loss',
		alt: REPORTS_SHOWCASE.tabs[0].alt,
	},
	{
		title: TAXATION_SECTION.title,
		copy: TAXATION_SECTION.copy,
		path: ACCOUNTING_IMAGES + TAXATION_SECTION.image,
		alt: TAXATION_SECTION.alt,
	},
	...TAXATION_SECTION.points,
	{
		title: INDIA_GST_SECTION.title,
		copy: INDIA_GST_SECTION.copy,
		path: ACCOUNTING_IMAGES + 'gst-tax-invoice',
		alt: INDIA_GST_SECTION.tabs[1].alt,
	},
	...INDIA_GST_SECTION.highlights,
];
