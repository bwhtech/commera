import type { APIRoute } from 'astro';
import { LINKS } from '../data/landing';
import { renderHomepageMarkdown } from '../lib/markdown/homepage';

export const GET: APIRoute = ({ site }) =>
	new Response(renderHomepageMarkdown(site ?? new URL(LINKS.site)), {
		headers: { 'Content-Type': 'text/markdown; charset=utf-8' },
	});
