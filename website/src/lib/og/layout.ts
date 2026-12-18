import type { OgCardSpec } from '../../data/og';
import { OG_HEIGHT, OG_WIDTH } from './backdrop';

const BRUSH_SVG =
	'data:image/svg+xml,' +
	encodeURIComponent(
		'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 295 22" preserveAspectRatio="none">' +
			'<path fill="#ff771e" d="M2 17C48 2 179-4 275 7Q300 12 291 15C198 9 89 13 6 22Q-2 23 2 17"/>' +
			'</svg>',
	);

// Virtual DOM node shape accepted by satori.
export interface SatoriNode {
	type: string;
	props: Record<string, unknown>;
}

function el(type: string, style: Record<string, unknown>, children?: unknown, extra?: Record<string, unknown>): SatoriNode {
	return {
		type,
		props: {
			...extra,
			style,
			...(children !== undefined ? { children } : {}),
		},
	};
}

/** Builds the shared Commera OG typography layer (brand lockup, headline + brush, subtitle). */
export function buildCardTree(card: OgCardSpec, logoDataUrl: string): SatoriNode {
	const [line1, line2Prefix, line2Accent] = card.headline;
	const hasArt = Boolean(card.art);
	const headlineSize = hasArt ? 68 : 80;
	const hasDescender = /[gjpqy]/.test(line2Accent);
	const brushOffset = hasDescender ? 4 : -4;

	const children: SatoriNode[] = [
		el(
			'div',
			{
				position: 'absolute',
				left: 68,
				top: 76,
				display: 'flex',
				alignItems: 'center',
				gap: 16,
			},
			[
				el('img', { width: 58, height: 58, display: 'flex' }, undefined, {
					src: logoDataUrl,
					width: 58,
					height: 58,
				}),
				el(
					'span',
					{
						fontSize: 44,
						lineHeight: 1,
						fontWeight: 700,
						letterSpacing: '-0.055em',
						color: '#141413',
					},
					'Commera',
				),
			],
		),
		el(
			'div',
			{
				position: 'absolute',
				left: 68,
				top: card.kicker ? 196 : 212,
				display: 'flex',
				flexDirection: 'column',
				color: '#141413',
			},
			[
				...(card.kicker
					? [
							el(
								'div',
								{
									fontSize: 22,
									lineHeight: 1.2,
									fontWeight: 700,
									letterSpacing: '-0.02em',
									color: '#ba510e',
									marginBottom: 14,
								},
								card.kicker,
							),
						]
					: []),
				el(
					'div',
					{
						fontSize: headlineSize,
						lineHeight: 1.05,
						fontWeight: 700,
						letterSpacing: '-0.06em',
						whiteSpace: 'nowrap',
					},
					line1,
				),
				el(
					'div',
					{
						display: 'flex',
						alignItems: 'flex-start',
						fontSize: headlineSize,
						lineHeight: 1.05,
						fontWeight: 700,
						letterSpacing: '-0.06em',
						whiteSpace: 'nowrap',
						marginTop: 2,
					},
					[
						...(line2Prefix ? [el('span', { whiteSpace: 'pre' }, line2Prefix)] : []),
						el(
							'div',
							{
								display: 'flex',
								flexDirection: 'column',
								alignItems: 'stretch',
							},
							[
								el('span', {}, line2Accent),
								el(
									'img',
									{
										width: '100%',
										height: 14,
										marginTop: brushOffset,
									},
									undefined,
									{ src: BRUSH_SVG, height: 14 },
								),
							],
						),
					],
				),
			],
		),
		el(
			'div',
			{
				position: 'absolute',
				left: 68,
				top: 448,
				display: 'flex',
				flexDirection: 'column',
				fontSize: 32,
				lineHeight: 1.32,
				fontWeight: 400,
				letterSpacing: '-0.02em',
				color: '#38322d',
			},
			card.subtitle.map((line) => el('div', { display: 'flex' }, line)),
		),
	];

	return el(
		'div',
		{
			width: OG_WIDTH,
			height: OG_HEIGHT,
			display: 'flex',
			position: 'relative',
			fontFamily: 'DM Sans',
		},
		children,
	);
}
