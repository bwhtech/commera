import { PRODUCT_PAGES, type FeaturePage } from './features';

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
	headline: readonly [string, string, string];
	subtitle: readonly string[];
	art?: OgArtSpec;
	largeHeadline?: boolean;
}

/** A card that sets Commera beside another product over a full 1200x630 scene. */
export interface OgVersusSpec {
	slug: string;
	rival: { name: string; logo: string; width: number; height: number };
	/** SVG path relative to website/src/assets/. */
	scene: string;
}

export const VERSUS_CARD: OgVersusSpec = {
	slug: 'commera-vs-shopify',
	rival: { name: 'Shopify', logo: 'landing/shopify.svg', width: 79, height: 89 },
	scene: 'comparison/shops.svg',
};

/** Converts a site route like '/features/ai-agents/' to its generated OG image path. */
export function ogImagePath(routePath: string): string {
	const slug = routePath.replace(/^\/|\/$/g, '');
	return `/og/${slug}.png`;
}

function illustration(file: string, left = 665): OgArtSpec {
	return { layers: [`og/${file}`], width: 500, left, top: 85 };
}

export const OG_CARDS: readonly OgCardSpec[] = [
	{
		slug: 'home',
		largeHeadline: true,
		headline: ['Ecommerce', 'that ', 'adds up.'],
		subtitle: ['Open-source commerce with', 'inventory and accounting built in.'],
		art: illustration('shop.svg'),
	},
	{
		slug: 'changelog',
		largeHeadline: true,
		headline: ['What’s new', 'in ', 'Commera'],
		subtitle: ['Changelog'],
		art: illustration('megaphone.svg'),
	},
	{
		slug: 'features',
		largeHeadline: true,
		headline: ['Explore', '', 'Commera'],
		subtitle: ['Storefront, inventory, fulfilment,', 'accounting, AI agents, and more.'],
		art: illustration('shop.svg'),
	},
	...Object.values(PRODUCT_PAGES).map((feature: FeaturePage) => ({
		slug: feature.href.replace(/^\/|\/$/g, ''),
		headline: feature.headline,
		subtitle: feature.og.subtitle,
		art: illustration(feature.og.illustration, feature.og.illustrationLeft),
	})),
];
