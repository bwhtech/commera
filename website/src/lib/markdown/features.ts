import { CUSTOMERS, CUSTOMER_SLIDES, PRICING, STEPS } from '../../data/business';
import { MARKDOWN_STORIES as CUSTOMISATION_STORIES } from '../../data/customisations';
import { MARKDOWN_STORIES as INDIA_STORIES } from '../../data/india';
import { audiences, highlights, introduction, moreFeatures } from '../../data/feature-index';
import { FEATURES, PRODUCT_PAGES } from '../../data/features';
import { MARKDOWN_STORIES as AI_STORIES } from '../../data/ai-agents';
import { MARKDOWN_STORIES as ACCOUNTING_STORIES } from '../../data/accounting';
import { MARKDOWN_STORIES as INVENTORY_STORIES } from '../../data/inventory';
import { STORIES as GIFT_CARD_STORIES } from '../../data/gift-cards';
import { ORDER_IMAGES, STORIES } from '../../data/fulfilment';
import { LINKS } from '../../data/landing';

interface FeatureStoryMarkdown {
	title: string;
	copy: string;
	path?: string;
	alt?: string;
}

const stories: Record<keyof typeof PRODUCT_PAGES, FeatureStoryMarkdown[]> = {
	fulfilment: Object.entries(STORIES).map(([name, story]) => ({ ...story, path: ORDER_IMAGES + name })),
	aiAgents: AI_STORIES,
	accounting: ACCOUNTING_STORIES,
	giftCards: GIFT_CARD_STORIES,
	inventory: INVENTORY_STORIES,
	business: [PRICING, ...STEPS, CUSTOMERS, ...CUSTOMER_SLIDES],
	customisations: CUSTOMISATION_STORIES,
	india: INDIA_STORIES,
};

export function renderFeature(name: keyof typeof PRODUCT_PAGES, site: URL): string {
	const { label, headline, intro, faq, questions, more, closingCta } = PRODUCT_PAGES[name];
	const secondaryCta = closingCta?.secondaryLabel ?? 'Book a setup call';
	return [
		`# ${label} with Commera`,
		headline[0] + ' ' + headline[1] + headline[2],
		intro,
		...stories[name].map(({ title, copy, path, alt }) =>
			path && alt
				? `## ${title}\n\n${copy}\n\n![${alt}](${new URL(path + '.webp', site)})`
				: `## ${title}\n\n${copy}`
		),
		`## ${faq}`,
		...questions.map(([question, answer]) => `### ${question}\n\n${answer}`),
		...(more ? [`[${more[0]}](${new URL(more[1], new URL(PRODUCT_PAGES[name].href, site))})`] : []),
		`[Start your store](${LINKS.signup}) · [${secondaryCta}](${LINKS.onboarding})`,
	].join('\n\n') + '\n';
}

export const featureKeys = Object.keys(FEATURES) as (keyof typeof FEATURES)[];

export function renderFeatureIndex(site: URL): string {
	const links = (items: { label: string; href: string; summary: string }[]) =>
		items.map(({ label, href, summary }) => `- [${label}](${new URL(href, site)}) — ${summary}`).join('\n');
	return [
		'# Commera features',
		introduction,
		links(highlights),
		'## Who it’s for',
		links(audiences),
		'## More features',
		links(moreFeatures),
	].join('\n\n') + '\n';
}
