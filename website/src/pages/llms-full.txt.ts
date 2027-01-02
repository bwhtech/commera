import type { APIRoute } from 'astro';
import { LINKS } from '../data/landing';
import { renderChangelogMarkdown } from '../lib/markdown/changelog';
import { renderComparisonMarkdown } from '../lib/markdown/comparison';
import { featureKeys, renderFeature, renderFeatureIndex } from '../lib/markdown/features';
import { renderHomepageMarkdown } from '../lib/markdown/homepage';

export const GET: APIRoute = async ({ site }) => {
	const base = site ?? new URL(LINKS.site);
	const sections = [
		renderHomepageMarkdown(base).trim(),
		renderFeatureIndex(base).trim(),
		...featureKeys.map((name) => renderFeature(name, base).trim()),
		renderFeature('india', base).trim(),
		renderComparisonMarkdown(base).trim(),
		(await renderChangelogMarkdown(base)).trim(),
	];

	return new Response(`${sections.join('\n\n---\n\n')}\n`, {
		headers: { 'Content-Type': 'text/markdown; charset=utf-8' },
	});
};
