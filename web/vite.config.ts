import { sveltekit } from '@sveltejs/kit/vite';
import { defineConfig } from 'vite';

declare const process: { env: Record<string, string | undefined> };

// During development the app runs on :5173 and forwards API calls to the engine
// (`wrennie serve`, default :8390). In production the engine serves the built app itself.
export default defineConfig({
	plugins: [sveltekit()],
	server: {
		port: 5173,
		proxy: { '/api': { target: process.env.WRENNIE_API ?? 'http://127.0.0.1:8390', changeOrigin: false } }
	},
	build: { target: 'es2022', chunkSizeWarningLimit: 400 }
});
