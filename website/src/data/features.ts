import { INDIA } from './india';
import { LINKS } from './landing';
import { INTRO as FULFILMENT_INTRO, QUESTIONS as FULFILMENT_QUESTIONS } from './fulfilment';
import { INTRO as AI_INTRO, QUESTIONS as AI_QUESTIONS } from './ai-agents';
import { INTRO as ACCOUNTING_INTRO, QUESTIONS as ACCOUNTING_QUESTIONS } from './accounting';
import { INTRO as INVENTORY_INTRO, QUESTIONS as INVENTORY_QUESTIONS } from './inventory';

export interface FeatureClosingCta {
	heading?: string;
	text?: string;
	secondaryLabel?: string;
}

export interface FeatureOgMeta {
	subtitle: readonly string[];
	illustration: string;
	illustrationLeft?: number;
	alt: string;
}

export interface FeaturePage {
	href: string;
	label: string;
	icon: string;
	title: string;
	headline: readonly [string, string, string];
	intro: string;
	art: string;
	og: FeatureOgMeta;
	secondaryCta?: string;
	closingCta?: FeatureClosingCta;
	faq: string;
	questions: readonly (readonly [string, string])[];
	more?: readonly [string, string];
}

export const FEATURES = {
	fulfilment: {
		href: LINKS.fulfilment,
		label: 'Order fulfilment',
		icon: 'package',
		title: 'Order fulfilment and split shipments',
		headline: ['Order to delivery.', 'Easy ', 'peasy.'],
		intro: FULFILMENT_INTRO,
		art: 'An orange Commera delivery truck with three parcels ready to go.',
		og: {
			subtitle: ['Multiple shipments per order,', 'labels, tracking, and notifications.'],
			illustration: 'truck.svg',
			alt: 'An orange Commera delivery truck on the move.',
		},
		faq: 'FAQs',
		questions: FULFILMENT_QUESTIONS,
		more: ['Explore shipping integrations', '/#integrations'],
	},
	aiAgents: {
		href: LINKS.aiAgents,
		label: 'AI agents',
		icon: 'sparkles',
		title: 'Work with AI agents',
		headline: ['Work with AI agents.', 'Stay in ', 'control.'],
		intro: AI_INTRO,
		art: 'Flow smiles beside a green approval key and two orange sparkles.',
		og: {
			subtitle: ['Inbuilt AI assistant, MCP server,', 'and WebMCP storefront support.'],
			illustration: 'flow.svg',
			illustrationLeft: 675,
			alt: 'Flow smiles beside a green approval button and three sparkles.',
		},
		secondaryCta: 'See the magic',
		closingCta: {
			heading: 'Ready to experience the magic?',
			text: 'Start building with Commera and you get free AI credits to play around, even on the trial.',
		},
		faq: 'FAQs',
		questions: AI_QUESTIONS,
		more: ['See how to connect your assistant', '#connect'],
	},
	accounting: {
		href: LINKS.accounting,
		label: 'Accounting & tax',
		icon: 'book-open',
		title: 'Accounting, financial reports, and tax compliance',
		headline: ['Real accounting.', 'Always ', 'balanced.'],
		intro: ACCOUNTING_INTRO,
		art: 'An orange Commera calculator printing an itemised receipt beside gold coins.',
		og: {
			subtitle: ['Automatic double-entry ERPNext ledger,', 'financial reports, global tax, and India GST.'],
			illustration: 'calculator.svg',
			alt: 'An orange calculator with a receipt and gold coins.',
		},
		secondaryCta: 'See the ledger',
		closingCta: {
			heading: 'Ready for a store that handles the numbers?',
			text: 'Start a Commera store and get real ERPNext accounting, financial reports, and tax compliance from your first order.',
			secondaryLabel: 'Help me set up',
		},
		faq: 'FAQs',
		questions: ACCOUNTING_QUESTIONS,
		more: ['Explore ecommerce for India', LINKS.india],
	},
	inventory: {
		href: LINKS.inventory,
		label: 'Inventory management',
		icon: 'warehouse',
		title: 'Inventory management, warehouses, and stock control',
		headline: ['Real inventory.', 'Always ', 'accurate.'],
		intro: INVENTORY_INTRO,
		art: 'A cream and orange Commera inventory rack with an open stock bin, a barcode reader, and a physical stock counter.',
		og: {
			subtitle: ['Variant stock, multi-warehouse control,', 'ERPNext Stock Ledger, and restock alerts.'],
			illustration: 'shelves.svg',
			alt: 'Warehouse shelves hold labelled cartons and an orange stock bin.',
		},
		secondaryCta: 'See the stock ledger',
		closingCta: {
			heading: 'Ready for stock numbers you can trust?',
			text: 'Start a Commera store and get real ERPNext inventory, warehouse tracking, and live stock valuation from day one.',
			secondaryLabel: 'Help me set up',
		},
		faq: 'FAQs',
		questions: INVENTORY_QUESTIONS,
	},
} as const satisfies Record<string, FeaturePage>;

export const PRODUCT_PAGES = { ...FEATURES, india: INDIA } as const satisfies Record<string, FeaturePage>;
