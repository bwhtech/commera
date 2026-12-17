import { FEATURES } from '../../data/features';
import { ORDER_IMAGES, STORIES } from '../../data/fulfilment';
import { LINKS } from '../../data/landing';

const stories = {
	fulfilment: Object.entries(STORIES).map(([name, story]) => ({ ...story, path: ORDER_IMAGES + name })),
};

export function renderFeature(name: keyof typeof FEATURES, site: URL): string {
	const { label, headline, intro, faq, questions, more } = FEATURES[name];
	return [
		`# ${label} with Commera`,
		headline[0] + ' ' + headline[1] + headline[2],
		intro,
		...stories[name].map(({ title, copy, path, alt }) =>
			`## ${title}\n\n${copy}\n\n![${alt}](${new URL(path + '.webp', site)})`
		),
		`## ${faq}`,
		...questions.map(([question, answer]) => `### ${question}\n\n${answer}`),
		`[${more[0]}](${new URL(more[1], site)})`,
		`[Start your store](${LINKS.signup}) · [Book a setup call](${LINKS.onboarding})`,
	].join('\n\n') + '\n';
}

export const featureKeys = Object.keys(FEATURES) as (keyof typeof FEATURES)[];
