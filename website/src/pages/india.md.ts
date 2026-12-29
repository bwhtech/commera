import type { APIRoute } from 'astro';
import { LINKS } from '../data/landing';
import { renderFeature } from '../lib/markdown/features';

export const GET: APIRoute = ({ site }) =>
	new Response(renderFeature('india', site ?? new URL(LINKS.site)), {
		headers: { 'Content-Type': 'text/markdown; charset=utf-8' },
	});
