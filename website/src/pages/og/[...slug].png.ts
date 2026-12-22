import type { APIRoute } from 'astro';
import { OG_CARDS, VERSUS_CARD, type OgCardSpec, type OgVersusSpec } from '../../data/og';
import { renderOgCard, renderVersusCard } from '../../lib/og/render';

export function getStaticPaths() {
	return [...OG_CARDS, VERSUS_CARD].map((card) => ({
		params: { slug: card.slug },
		props: { card },
	}));
}

export const GET: APIRoute<{ card: OgCardSpec | OgVersusSpec }> = async ({ props: { card } }) => {
	const png = await ('rival' in card ? renderVersusCard(card) : renderOgCard(card));
	return new Response(new Uint8Array(png), {
		headers: { 'Content-Type': 'image/png' },
	});
};
