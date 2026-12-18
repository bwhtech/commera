import { FEATURES } from '../../data/features';
import { MARKDOWN_STORIES } from '../../data/ai-agents';
import { ORDER_IMAGES, STORIES } from '../../data/fulfilment';
import { LINKS } from '../../data/landing';

interface FeatureStoryMarkdown {
	title: string;
	copy: string;
	path?: string;
	alt?: string;
}

const stories: Record<keyof typeof FEATURES, FeatureStoryMarkdown[]> = {
	fulfilment: Object.entries(STORIES).map(([name, story]) => ({ ...story, path: ORDER_IMAGES + name })),
	aiAgents: MARKDOWN_STORIES,
};

export function renderFeature(name: keyof typeof FEATURES, site: URL): string {
	const { label, headline, intro, faq, questions, more } = FEATURES[name];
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
		`[${more[0]}](${new URL(more[1], new URL(FEATURES[name].href, site))})`,
		`[Start your store](${LINKS.signup}) · [Book a setup call](${LINKS.onboarding})`,
	].join('\n\n') + '\n';
}

export const featureKeys = Object.keys(FEATURES) as (keyof typeof FEATURES)[];
