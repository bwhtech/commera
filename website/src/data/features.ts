import { LINKS } from './landing';
import { INTRO as FULFILMENT_INTRO, QUESTIONS as FULFILMENT_QUESTIONS } from './fulfilment';
import { INTRO as AI_INTRO, QUESTIONS as AI_QUESTIONS } from './ai-agents';
import { INTRO as ACCOUNTING_INTRO, QUESTIONS as ACCOUNTING_QUESTIONS } from './accounting';
import { INTRO as INVENTORY_INTRO, QUESTIONS as INVENTORY_QUESTIONS } from './inventory';
import type { OgArtSpec } from './og';

export interface FeatureClosingCta {
	heading?: string;
	text?: string;
	secondaryLabel?: string;
}

export interface FeatureOgMeta {
	subtitle: readonly string[];
	art?: OgArtSpec;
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
			art: {
				layers: [
					'fulfilment/motion/chassis-1280.webp',
					'fulfilment/motion/body-1280.webp',
					'fulfilment/motion/parcels-1280.webp',
				],
				width: 614,
				left: 576,
				top: 72,
			},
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
			subtitle: ['Inbuilt AI assistant, MCP server', 'and WebMCP storefront support.'],
			art: {
				layers: [
					'ai-agents/motion/flow-1280.webp',
					'ai-agents/motion/done-1280.webp',
					'ai-agents/motion/key-1280.webp',
					'ai-agents/motion/glints-1280.webp',
				],
				width: 632,
				left: 610,
				top: 56,
			},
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
			art: {
				layers: ['accounting/calculator-1280.webp'],
				width: 590,
				left: 604,
				top: 68,
			},
		},
		secondaryCta: 'See the ledger',
		closingCta: {
			heading: 'Ready for a store that handles the numbers?',
			text: 'Start a Commera store and get real ERPNext accounting, financial reports, and tax compliance from your first order.',
			secondaryLabel: 'Help me set up',
		},
		faq: 'FAQs',
		questions: ACCOUNTING_QUESTIONS,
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
			art: {
				layers: ['inventory/rack-1280.webp'],
				width: 572,
				left: 626,
				top: 72,
			},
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
