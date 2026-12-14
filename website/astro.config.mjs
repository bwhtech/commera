import { defineConfig } from 'astro/config';
import sitemap from '@astrojs/sitemap';
import { Features } from 'lightningcss';

// Pages that are redirects, alternate views of a canonical page, or not real content.
const NON_CANONICAL_PREFIXES = ['/releases/', '/changelog/spotlight/', '/changelog/archive/', '/404/'];

export default defineConfig({
	site: 'https://commera.app',
	output: 'static',
	integrations: [
		sitemap({
			filter: (page) => {
				const { pathname } = new URL(page);
				if (/\.(md|txt)$/.test(pathname)) return false;
				return !NON_CANONICAL_PREFIXES.some((prefix) => pathname === prefix.slice(0, -1) || pathname.startsWith(prefix));
			},
		}),
	],
	vite: {
		css: {
			// Compile every light-dark() pair into custom properties driven by color-scheme, in dev and build,
			// so the themes also work in browsers without light-dark(). Production minifying reuses these options.
			transformer: 'lightningcss',
			lightningcss: { include: Features.LightDark },
		},
	},
});
