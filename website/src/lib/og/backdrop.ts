export const OG_WIDTH = 1200;
export const OG_HEIGHT = 630;

/** Shared warm cream-to-peach canvas with a hollow-ring dot grid on the right. */
export function renderBackdropSvg(hasArt: boolean): string {
	const dotFade = hasArt
		? `<stop offset="43%" stop-color="#000" />
			<stop offset="60%" stop-color="#fff" />`
		: `<stop offset="52%" stop-color="#000" />
			<stop offset="78%" stop-color="#fff" />`;

	return `<svg xmlns="http://www.w3.org/2000/svg" width="${OG_WIDTH}" height="${OG_HEIGHT}" viewBox="0 0 ${OG_WIDTH} ${OG_HEIGHT}">
	<defs>
		<linearGradient id="canvas" x1="0%" y1="0%" x2="100%" y2="88%">
			<stop offset="0%" stop-color="#fffcf8" />
			<stop offset="42%" stop-color="#fffaf2" />
			<stop offset="74%" stop-color="#fff2e4" />
			<stop offset="100%" stop-color="#ffe7cf" />
		</linearGradient>
		<radialGradient id="glow" cx="87%" cy="54%" r="44%">
			<stop offset="0%" stop-color="#fac898" stop-opacity="0.34" />
			<stop offset="55%" stop-color="#ffe0c0" stop-opacity="0.13" />
			<stop offset="100%" stop-color="#ffe0c0" stop-opacity="0" />
		</radialGradient>
		<pattern id="dots" x="20" y="15" width="23" height="23" patternUnits="userSpaceOnUse">
			<circle cx="1.5" cy="1.5" r="1.25" fill="#ce915c" fill-opacity="0.28" />
		</pattern>
		<linearGradient id="fade-x" x1="0%" y1="0%" x2="100%" y2="0%">
			${dotFade}
		</linearGradient>
		<radialGradient id="hollow" cx="76%" cy="52%" r="26%">
			<stop offset="0%" stop-color="#242424" />
			<stop offset="70%" stop-color="#ebebeb" />
			<stop offset="100%" stop-color="#ffffff" />
		</radialGradient>
		<mask id="dot-mask-x">
			<rect width="${OG_WIDTH}" height="${OG_HEIGHT}" fill="url(#fade-x)" />
		</mask>
		<mask id="dot-mask-hollow">
			<rect width="${OG_WIDTH}" height="${OG_HEIGHT}" fill="url(#hollow)" />
		</mask>
	</defs>
	<rect width="${OG_WIDTH}" height="${OG_HEIGHT}" fill="url(#canvas)" />
	<rect width="${OG_WIDTH}" height="${OG_HEIGHT}" fill="url(#glow)" />
	<g mask="url(#dot-mask-x)">
		<rect width="${OG_WIDTH}" height="${OG_HEIGHT}" fill="url(#dots)" mask="url(#dot-mask-hollow)" />
	</g>
</svg>`;
}
