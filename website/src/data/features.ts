import { INTRO as BUSINESS_INTRO, QUESTIONS as BUSINESS_QUESTIONS } from './business';
import { QUESTIONS as GIFT_CARD_QUESTIONS } from './gift-cards';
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
	art?: string;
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
	giftCards: {
		href: LINKS.giftCards,
		label: 'Gift cards',
		icon: 'gift',
		title: 'Sell digital gift cards online',
		headline: ['Gift cards.', 'No ', 'guesswork.'],
		intro: 'Your customers know who else would love your store. A gift card lets friends and family find their own favourites.',
		art: 'A cream gift card tied with an orange bow.',
		og: {
			subtitle: ['Sell a gift card today.', 'Let the recipient choose later.'],
			illustration: 'gift-card.svg',
			alt: 'A gift card wrapped in an orange ribbon.',
		},
		closingCta: {
			heading: 'Ready to offer Gift Cards?',
			text: 'Choose the amounts you want to offer and add gift cards to your store.',
		},
		faq: 'FAQs',
		questions: GIFT_CARD_QUESTIONS,
		more: ['Explore accounting', LINKS.accounting],
	},
	business: {
		href: LINKS.business,
		label: 'Sell to businesses',
		icon: 'store',
		title: 'Sell to businesses with B2B accounts, pricing, and quotes',
		headline: ['Sell to businesses', 'from the same ', 'store.'],
		intro: BUSINESS_INTRO,
		og: {
			subtitle: ['Business accounts, custom prices,', 'and quotes for larger orders.'],
			illustration: 'retail-and-bulk.svg',
			alt: 'An orange shopping bag beside a pallet of shipping cartons.',
		},
		closingCta: {
			heading: 'Ready to sell to businesses?',
			text: 'Open your store, set your business prices, and invite your first buyer to apply.',
		},
		faq: 'FAQs',
		questions: BUSINESS_QUESTIONS,
		more: ['Explore order fulfilment', LINKS.fulfilment],
	},
	customisations: {
		href: LINKS.customisations,
		label: 'Customisations',
		icon: 'layers',
		title: 'Customisations Pro Max',
		headline: ['Customisations', 'Pro ', 'Max'],
		intro: 'Make Commera fit the way you sell. Tell your AI agent what you need, or use the visual builders to create your own themes, pages, and apps.',
		art: 'A toolbox shaped like a miniature shop, with a striped awning, a pencil, a ruler, a spanner, and a paintbrush.',
		og: {
			subtitle: ['Make Commera fit the way you sell.', 'Build visually or with your AI agent.'],
			illustration: 'toolbox.svg',
			alt: 'A shop doubles as a toolbox, with a pencil, a ruler, a spanner, and a paintbrush above its striped awning.',
		},
		secondaryCta: 'See examples',
		closingCta: {
			heading: 'What would you build for your store?',
			text: 'Tell your AI agent about a task your team still does by hand. Ask it to build a plugin that takes care of it.',
		},
		faq: 'FAQs',
		questions: [
			['Do I need to write code?', 'No. Connect your own AI agent and describe the theme, app, or plugin you want. You can also build pages and apps visually, preview your changes, and publish when you’re ready.'],
			['Can I build without an AI agent?', 'Yes. Use the theme editor to change your storefront, the theme builder to design new pages, and Studio to build apps for your team.'],
			['Can I keep my current theme?', 'Yes. Edit the existing theme, or work on a new one and preview it before you switch.'],
			['Can a plugin store its own data?', 'Yes. A repair shop could keep a service history for each item. A florist could save delivery instructions and a preferred drop-off time for each order.'],
		],
		more: ['Read the plugin guide', LINKS.pluginGuide],
	},
} as const satisfies Record<string, FeaturePage>;

export const PRODUCT_PAGES = { ...FEATURES, india: INDIA } as const satisfies Record<string, FeaturePage>;
