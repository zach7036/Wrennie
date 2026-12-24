import adapter from '@sveltejs/adapter-static';
import { vitePreprocess } from '@sveltejs/vite-plugin-svelte';

/** @type {import('@sveltejs/kit').Config} */
export default {
	preprocess: vitePreprocess(),
	kit: {
		// A single-page app: the station serves index.html for every route and the
		// browser renders it. The Pi only ever serves files and JSON.
		adapter: adapter({ pages: 'build', assets: 'build', fallback: 'index.html', strict: false }),
		alias: { $components: 'src/lib/components' }
	}
};
