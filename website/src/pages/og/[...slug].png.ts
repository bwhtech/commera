import type { APIRoute } from 'astro';
import { OG_CARDS, type OgCardSpec } from '../../data/og';
import { renderOgCard } from '../../lib/og/render';

export function getStaticPaths() {
	return OG_CARDS.map((card) => ({
		params: { slug: card.slug },
		props: { card },
	}));
}

export const GET: APIRoute<{ card: OgCardSpec }> = async ({ props }) => {
	const png = await renderOgCard(props.card);
	return new Response(new Uint8Array(png), {
		headers: { 'Content-Type': 'image/png' },
	});
};
