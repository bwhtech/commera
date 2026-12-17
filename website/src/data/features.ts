import { LINKS } from './landing';
import { INTRO, QUESTIONS } from './fulfilment';

export const FEATURES = {
	fulfilment: {
		href: LINKS.fulfilment,
		label: 'Order fulfilment',
		icon: 'package',
		title: 'Order fulfilment and split shipments',
		headline: ['Order to delivery.', 'Easy ', 'peasy.'],
		intro: INTRO,
		art: 'An orange Commera delivery truck with three parcels ready to go.',
		faq: 'FAQs',
		questions: QUESTIONS,
		more: ['Explore shipping integrations', '/#integrations'],
	},
} as const;
