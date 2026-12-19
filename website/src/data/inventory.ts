export const INTRO =
	'Commera runs on ERPNext’s stock engine. Every order, return, adjustment, and warehouse transfer updates your real stock ledger automatically.';

export const INVENTORY_IMAGES = '/assets/inventory/';

export const STOCK_CONTROL = {
	id: 'stock-control',
	badge: 'Powered by ERPNext',
	title: 'Every unit tracked, down to the variant.',
	copy: 'It is not just a count of items, it is a full-blown ledger based inventory. Works on Day 1, will work for you when you are shipping from multiple-warehouses!',
	width: 1800,
	height: 1075,
	tabs: [
		{
			id: 'variant-stock',
			label: 'Stock by variant',
			icon: 'package',
			alt: 'Commera Stock page showing variant thumbnails, SKUs, Committed, Available, and On-hand quantities with low-stock and out-of-stock highlights.',
		},
		{
			id: 'adjustments',
			label: 'Adjustments',
			icon: 'layers',
			alt: 'Commera Stock Adjustments log reading from ERPNext Stock Ledger Entries with dates, SKUs, positive and negative unit changes, and reasons.',
		},
		{
			id: 'stock-ledger',
			label: 'Stock Ledger',
			icon: 'book-open',
			alt: 'ERPNext Stock Ledger report showing In Qty, Out Qty, Balance Qty, Valuation Rate, Balance Value, Warehouse, and linked Voucher Numbers.',
		},
	],
	pillars: [
		{
			title: 'Committed vs. available',
			copy: 'Unshipped orders reserve units right away so two shoppers never buy the last piece.',
		},
		{
			title: 'Bulk stock receiving',
			copy: 'Select variants and log incoming deliveries in one step with duplicate-safe booking.',
		},
		{
			title: 'Immutable stock ledger',
			copy: 'Every sale, return, receipt, and transfer writes a dated entry in ERPNext.',
		},
		{
			title: 'Live stock valuation',
			copy: 'Stock value and Cost of Goods Sold stay synced with your Balance Sheet and P&L.',
		},
	],
} as const;

export const INVENTORY_REPORTS = {
	id: 'inventory-reports',
	title: 'Stock intelligence, in realtime.',
	copy: 'Always stay ahead of stockouts and slow movers with live reports across Commera and ERPNext.',
	width: 1800,
	height: 1075,
	tabs: [
		{
			id: 'inventory-report',
			label: 'Inventory report',
			icon: 'trending-up',
			alt: 'Commera Analytics Inventory report showing stock value, units on hand, days of cover, capital in dead stock, value over time chart, and velocity bars.',
		},
		{
			id: 'stock-balance',
			label: 'Stock Balance',
			icon: 'chart-column',
			alt: 'ERPNext Stock Balance report showing Opening, In, Out, Balance Qty, Valuation Rate, and Balance Value across warehouses.',
		},
		{
			id: 'stock-projected',
			label: 'Projected Qty',
			icon: 'warehouse',
			alt: 'ERPNext Stock Projected Qty report showing Actual Qty, Reserved Qty, Ordered Qty from supplier Purchase Orders, and Projected Qty.',
		},
		{
			id: 'stock-ageing',
			label: 'Stock Ageing',
			icon: 'package',
			alt: 'ERPNext Stock Ageing report showing average shelf age and 0 to 30, 31 to 60, and 61 to 90 day inventory buckets.',
		},
	],
} as const;

export const PICKUP_SECTION = {
	id: 'pickup-locations',
	title: 'Warehouses and store pickup, synced.',
	copy: 'Run multiple warehouses in ERPNext and let local shoppers collect online orders from any retail branch.',
	image: 'pickup-locations',
	width: 1600,
	height: 1120,
	alt: 'Commera Pickup locations settings showing Store pickup enabled across Main Warehouse, Portland Flagship Store, and Brooklyn Studio with addresses.',
	points: [
		{
			title: 'Real ERPNext warehouses',
			copy: 'Every fulfillment hub, stockroom, and retail store maps straight to an ERPNext warehouse.',
		},
		{
			title: 'Click-and-collect at checkout',
			copy: 'Enable pickup per location with street addresses, map pins, and pickup-ready order notifications.',
		},
		{
			title: 'Transfers and supplier POs',
			copy: 'Move stock between branches, receive Purchase Orders, and keep every location balanced.',
		},
	],
} as const;

export const RESTOCK_SECTION = {
	id: 'restock-alerts',
	title: 'Restock before shelves run dry.',
	copy: 'Set per-product restock thresholds to catch low sizes early, collect shopper alerts on sold-out variants, and email them automatically the moment stock returns.',
	width: 1800,
	height: 1230,
	tabs: [
		{
			id: 'product-stock',
			label: 'Variant & restock levels',
			icon: 'tag',
			alt: 'Commera Product detail page showing variant sizes, on-hand counts, low-stock highlights, restock threshold, and Add stock action.',
		},
		{
			id: 'back-in-stock-email',
			label: 'Back-in-stock email',
			icon: 'mail',
			alt: 'Commera Back in stock customer email for Atelier Goods showing the restocked product photo, variant, price, and Shop now button.',
		},
	],
	highlights: [
		{
			title: 'Per-product restock levels',
			copy: 'Set a custom low-stock threshold per product so fast sellers flag early.',
		},
		{
			title: 'Back-in-stock shopper alerts',
			copy: 'Capture demand on sold-out sizes and notify waiting buyers when inventory lands.',
		},
		{
			title: 'Returns back to stock',
			copy: 'Restock returned units straight into your warehouse alongside their Credit Note.',
		},
		{
			title: 'Ready for manufacturing',
			copy: 'Add Bills of Materials, Work Orders, and raw-material tracking in ERPNext anytime.',
		},
	],
} as const;

export const QUESTIONS: [string, string][] = [
	[
		'Does Commera prevent overselling when multiple shoppers check out at once?',
		'Yes. Confirmed orders reserve stock immediately, so Commera tracks Committed and Available units separately and stops shoppers from buying units already promised to another order.',
	],
	[
		'Can I manage stock across multiple warehouses and retail stores?',
		'Yes. Commera runs on ERPNext’s multi-warehouse stock engine. Track balances by location, transfer units between branches, and enable store pickup per warehouse.',
	],
	[
		'How are stock value and Cost of Goods Sold calculated?',
		'ERPNext values every receipt, sale, and return automatically using FIFO or moving-average valuation, posting Stock in Hand and COGS straight to your General Ledger.',
	],
	[
		'Can shoppers get notified when a sold-out size comes back in stock?',
		'Yes. Shoppers can subscribe for a restock alert on any out-of-stock variant, and Commera sends a branded back-in-stock email automatically once you add inventory.',
	],
	[
		'Can I handle supplier Purchase Orders and manufacturing in the same system?',
		'Yes. Raise Purchase Orders, book Purchase Receipts, run Stock Reconciliations, and manage Bills of Materials directly in ERPNext without syncing to a separate ERP.',
	],
];

export const MARKDOWN_STORIES = [
	{
		title: STOCK_CONTROL.title,
		copy: STOCK_CONTROL.copy,
		path: INVENTORY_IMAGES + 'variant-stock',
		alt: STOCK_CONTROL.tabs[0].alt,
	},
	...STOCK_CONTROL.pillars,
	{
		title: INVENTORY_REPORTS.title,
		copy: INVENTORY_REPORTS.copy,
		path: INVENTORY_IMAGES + 'inventory-report',
		alt: INVENTORY_REPORTS.tabs[0].alt,
	},
	{
		title: PICKUP_SECTION.title,
		copy: PICKUP_SECTION.copy,
		path: INVENTORY_IMAGES + PICKUP_SECTION.image,
		alt: PICKUP_SECTION.alt,
	},
	...PICKUP_SECTION.points,
	{
		title: RESTOCK_SECTION.title,
		copy: RESTOCK_SECTION.copy,
		path: INVENTORY_IMAGES + 'back-in-stock-email',
		alt: RESTOCK_SECTION.tabs[1].alt,
	},
	...RESTOCK_SECTION.highlights,
];
