import { ACCOUNTING_IMAGES, INDIA_GST_SECTION } from './accounting';
import { LINKS } from './landing';

export const INDIA = {
	href: LINKS.india,
	label: 'Ecommerce for India',
	icon: 'store',
	title: 'Ecommerce for India with built-in GST, UPI, and shipping',
	headline: ['Ecommerce', 'for ', 'India.'],
	intro: 'Start an online store with GST and e-Invoicing built in. Let customers pay by UPI or cash on delivery, and ship orders across India.',
	art: 'An orange delivery scooter with a marigold garland and three parcels strapped to the back.',
	og: {
		subtitle: ['Built-in GST and e-Invoicing.', 'UPI and cash on delivery.'],
		illustration: 'india.svg',
		illustrationLeft: 655,
		alt: 'An orange delivery scooter carrying parcels in front of a GST invoice.',
	},
	secondaryCta: 'See GST in action',
	closingCta: {
		heading: 'Ready to sell across India?',
		text: 'Start your store or book a call for help setting up GST, payments, and shipping.',
	},
	faq: 'Questions about selling in India?',
	questions: [
		[
			'Can I set up my store without a GSTIN?',
			'Yes. You can skip the GSTIN during setup. If you register later, add your GSTIN and business address under Settings → Taxes. Your accountant can advise you on when you need to register.',
		],
		[
			'Can I show prices that already include GST?',
			'Yes. Choose whether your listed prices include GST or whether Commera adds it at checkout. Preview the shopper’s total before saving.',
		],
		[
			'What happens when a customer returns an item?',
			'When you submit a return for invoiced items, Commera automatically issues a credit note against the original invoice. It reverses the sale and GST for just the items returned. You refund the customer separately.',
		],
		[
			'Do I need a portal connection to calculate GST?',
			'No. Checkout calculations and tax invoices work without one. To fetch government records, file GSTR-1 directly, or generate e-Invoices and e-Waybills, connect the relevant portals. These services may use paid API credits.',
		],
		[
			'Does Commera file my returns automatically?',
			'No. You or your accountant review the figures before filing. You can file GSTR-1 directly after connecting the GST Portal or export a JSON file for upload. File GSTR-3B on the GST Portal.',
		],
	],
	more: ['Explore accounting and tax', LINKS.accounting],
} as const;

export const STOREFRONT = {
	title: 'Take your local shop online.',
	copy: 'Choose a theme, add product photos, and set prices in rupees. Show GST in the listed price or add it at checkout.',
	screens: [
		{
			id: 'bastar-list',
			label: 'Product list',
			alt: 'Bastar Art lists a Dhokra deer pair, a wooden fish comb, and a carved keepsake box with prices in rupees.',
		},
		{
			id: 'bastar-detail',
			label: 'Product details',
			alt: 'The Dhokra deer pair costs ₹2,400 including taxes, with a quantity selector and an Add to cart button.',
		},
	],
};

const [settings, invoice] = INDIA_GST_SECTION.tabs;

export const GST = {
	title: 'GST Compliance, ready to go.',
	copy: 'Add your GSTIN, business address, and default tax rate in Settings → Taxes. Commera calculates GST at checkout and itemises it on every invoice.',
	tabs: [
		{
			...invoice,
			label: 'Tax invoice',
			mobileCrop: [697, 880, 510, 211],
		},
		{
			...settings,
			mobileCrop: [447, 183, 565, 559],
		},
	] as const,
	points: [
		{
			title: 'Different rates for different products',
			path: ACCOUNTING_IMAGES + settings.id,
			alt: settings.alt,
			copy: 'Add an HSN or SAC code to each product. Override the default rate for items in another slab or mark them exempt.',
		},
		{
			title: 'Business purchases at checkout',
			copy: 'Business buyers can enter their GSTIN at checkout. Commera checks its format and includes it on their invoice alongside yours.',
		},
		{
			title: 'Itemised tax invoices',
			copy: 'Customers can download a PDF with the place of supply, HSN codes, taxable amounts, and a breakdown of GST by rate.',
		},
		{
			title: 'e-Waybills for shipments',
			copy: 'Add transport details to an eligible invoice. With the portal connected, you can generate the e-Waybill along with the e-Invoice.',
		},
	],
};

export const INDIA_IMAGES = '/assets/india/';

export const E_INVOICE = {
	title: 'Automatic e-Invoicing.',
	copy: 'Connect the e-Invoice portal and enable automatic generation. Submit an eligible invoice and Commera gets the Invoice Reference Number (IRN) and signed QR code for you.',
	path: INDIA_IMAGES + 'e-invoice',
	alt: 'A registered export invoice showing the IRN, acknowledgement number, date, and signed QR code.',
};

export const EXAMPLE = {
	title: 'Selling across state lines?',
	copy: 'When a Mumbai store ships to Pune, Commera splits GST into CGST and SGST. Ship the same order to Bengaluru and Commera applies IGST instead.',
	destinations: [
		{ type: 'local', city: 'Pune', state: 'Maharashtra', lines: [['CGST · 9%', '₹90'], ['SGST · 9%', '₹90']] },
		{ type: 'interstate', city: 'Bengaluru', state: 'Karnataka', lines: [['IGST · 18%', '₹180']] },
	],
};

export const REPORTS = {
	title: 'GST reports for your accountant.',
	copy: 'Every sales invoice and credit note goes into your GST Sales Register. Check sales by HSN code or tax rate, then prepare returns from the same records.',
	tabs: [
		{
			id: 'gstr-1',
			label: 'GSTR-1',
			purpose: 'Sales',
			icon: 'receipt-text',
			alt: 'October GSTR-1 summary with two business invoices, an export, and a credit note reducing taxable sales by ₹20,000.',
			mobileCrop: [45, 667, 845, 607],
			title: 'Review sales in GSTR-1',
			copy: 'Compare sales and credit notes with the GST Portal before you upload and file GSTR-1.',
		},
		{
			id: 'purchases',
			label: 'GSTR-2B',
			purpose: 'Purchases',
			icon: 'layers',
			alt: 'Purchase reconciliation showing an exact match, a ₹1,800 tax mismatch, and bills missing from either the books or GSTR-2B.',
			mobileCrop: [59, 671, 883, 772],
			title: 'Match bills with GSTR-2B',
			copy: 'Match bills with supplier records to spot missing invoices and differences in input tax credit.',
		},
		{
			id: 'gstr-3b',
			label: 'GSTR-3B',
			purpose: 'Tax return',
			icon: 'book-open',
			alt: 'November GSTR-3B download options and a summary of taxable sales with integrated, central, and state tax amounts.',
			mobileCrop: [922, 18, 990, 472],
			title: 'Prepare GSTR-3B',
			copy: 'Review tax and input credits. Download JSON, Excel, or PDF, and file GSTR-3B on the GST Portal.',
		},
	] as const,
};

export const PARTNERS = [
	{
		logos: [
			{ name: 'Razorpay', file: 'razorpay.svg', width: 142, height: 30 },
			{ name: 'PayU', file: 'payu.svg', width: 57, height: 32 },
		],
		title: 'UPI and cash on delivery',
		copy: 'Accept UPI and card payments with Razorpay or PayU. Offer cash on delivery and set an optional COD fee.',
		link: 'Compare payment fees',
		href: '/vs-shopify/',
	},
	{
		logos: [{ name: 'Shiprocket', file: 'shiprocket.svg', width: 143, height: 34 }],
		title: 'Ship by PIN code',
		copy: 'Show delivery rates for the customer’s PIN code at checkout. Book the shipment, print a label, and track the parcel from the order.',
		link: 'Explore order fulfilment',
		href: LINKS.fulfilment,
	},
];

export const MARKDOWN_STORIES = [
	{
		title: STOREFRONT.title,
		copy: STOREFRONT.copy,
		path: INDIA_IMAGES + STOREFRONT.screens[0].id,
		alt: STOREFRONT.screens[0].alt,
	},
	{
		title: STOREFRONT.screens[1].label,
		copy: 'The Bastar Art sample store shows the tax-inclusive price before shoppers add an item to their cart.',
		path: INDIA_IMAGES + STOREFRONT.screens[1].id,
		alt: STOREFRONT.screens[1].alt,
	},
	{ title: GST.title, copy: GST.copy, path: ACCOUNTING_IMAGES + invoice.id, alt: invoice.alt },
	...GST.points,
	E_INVOICE,
	{
		title: EXAMPLE.title,
		copy: EXAMPLE.copy + ' On a ₹1,000 order at 18% GST, the customer pays ₹1,180 in either city. ' +
			EXAMPLE.destinations.map(({ city, lines }) =>
				city + ' — ' + lines.map(([label, amount]) => label + ' ' + amount).join(' and ')
			).join('. ') + '.',
	},
	{ title: REPORTS.title, copy: REPORTS.copy },
	...REPORTS.tabs.map((tab) => ({ ...tab, path: INDIA_IMAGES + tab.id })),
	...PARTNERS,
];
