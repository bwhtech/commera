import type { APIRoute } from 'astro';
import { LINKS } from '../data/landing';
import { renderComparisonMarkdown } from '../lib/markdown/comparison';

export const GET: APIRoute = ({ site }) =>
	new Response(renderComparisonMarkdown(site ?? new URL(LINKS.site)), {
		headers: { 'Content-Type': 'text/markdown; charset=utf-8' },
	});
