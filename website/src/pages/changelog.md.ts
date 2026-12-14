import type { APIRoute } from 'astro';
import { LINKS } from '../data/landing';
import { renderChangelogMarkdown } from '../lib/markdown/changelog';

export const GET: APIRoute = async ({ site }) =>
	new Response(await renderChangelogMarkdown(site ?? new URL(LINKS.site)), {
		headers: { 'Content-Type': 'text/markdown; charset=utf-8' },
	});
