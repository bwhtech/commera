import type { APIRoute } from 'astro';
import { FEATURES } from '../../data/features';
import { LINKS } from '../../data/landing';
import { featureKeys, renderFeature } from '../../lib/markdown/features';

export function getStaticPaths() {
	return featureKeys.map((name) => ({
		params: { slug: FEATURES[name].href.slice('/features/'.length, -1) },
		props: { name },
	}));
}

export const GET: APIRoute = ({ site, props }) =>
	new Response(renderFeature(props.name, site ?? new URL(LINKS.site)), {
		headers: { 'Content-Type': 'text/markdown; charset=utf-8' },
	});
