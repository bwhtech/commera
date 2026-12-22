import { FEATURES } from './features';

export interface OgArtSpec {
	/** Asset paths relative to website/src/assets/, composited in order. */
	layers: readonly string[];
	width: number;
	left: number;
	top: number;
}

export interface OgCardSpec {
	/** Output slug under /og/, e.g. 'features/order-fulfilment' -> /og/features/order-fulfilment.png. */
	slug: string;
	kicker?: string;
	headline: readonly [string, string, string];
	subtitle: readonly string[];
	art?: OgArtSpec;
}

/** Converts a site route like '/features/ai-agents/' to its generated OG image path. */
export function ogImagePath(routePath: string): string {
	const slug = routePath.replace(/^\/|\/$/g, '');
	return `/og/${slug}.png`;
}

export const OG_CARDS: readonly OgCardSpec[] = [
	{
		slug: 'vs-shopify',
		kicker: 'Commera vs Shopify',
		headline: ['Commerce', 'without ', 'a landlord.'],
		subtitle: ['Everything you need to run your', 'store, and the freedom to change it.'],
		art: { layers: ['accounting/calculator-1280.webp'], width: 590, left: 604, top: 68 },
	},
	...Object.values(FEATURES).map((feature) => ({
		slug: feature.href.replace(/^\/|\/$/g, ''),
		headline: feature.headline,
		subtitle: feature.og.subtitle,
		art: feature.og.art,
	})),
];
