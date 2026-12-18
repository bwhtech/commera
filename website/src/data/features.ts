import { LINKS } from './landing';
import { INTRO as FULFILMENT_INTRO, QUESTIONS as FULFILMENT_QUESTIONS } from './fulfilment';
import { INTRO as AI_INTRO, QUESTIONS as AI_QUESTIONS } from './ai-agents';
import type { OgArtSpec } from './og';

export interface FeatureClosingCta {
	heading?: string;
	text?: string;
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
	more: readonly [string, string];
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
			subtitle: ['Multiple shipments per order,', 'labels, tracking and notifications.'],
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
		art: 'An orange Commera printer feeds out a checklist with three green ticks.',
		og: {
			subtitle: ['Inbuilt AI assistant, MCP server', 'and WebMCP storefront support.'],
			art: {
				layers: [
					'ai-agents/motion/printer-1280.webp',
					'ai-agents/motion/paper-1280.webp',
					'ai-agents/motion/sparks-1280.webp',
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
} as const satisfies Record<string, FeaturePage>;
