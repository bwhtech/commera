import { defineConfig } from 'astro/config';
import { Features } from 'lightningcss';

export default defineConfig({
	site: 'https://commera.app',
	output: 'static',
	vite: {
		css: {
			// Compile every light-dark() pair into custom properties driven by color-scheme, in dev and build,
			// so the themes also work in browsers without light-dark(). Production minifying reuses these options.
			transformer: 'lightningcss',
			lightningcss: { include: Features.LightDark },
		},
	},
});
