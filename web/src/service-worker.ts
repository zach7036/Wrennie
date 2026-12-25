/// <reference types="@sveltejs/kit" />
/// <reference no-default-lib="true"/>
/// <reference lib="esnext" />
/// <reference lib="webworker" />

/**
 * Wrennie as an installed app: the app itself (its code, styles, fonts and icons) is kept so it
 * opens without a connection, and the last Today, Insights, Birds and Station answers are kept so
 * there's something to show, marked with when they were fetched. Signing in, the live stream,
 * live audio and recordings always go to the station and are never kept. A new version waits
 * while a page of the version before is open (which says so, lib/connectivity.svelte.ts).
 */

import { build, files, version } from '$service-worker';
import { isGateway } from '$lib/gateway';

const sw = self as unknown as ServiceWorkerGlobalScope;
const SHELL = `wrennie-shell-${version}`;
const DATA = 'wrennie-data-v1';
const ASSETS = new Set([...build, ...files]);

// Answers worth having when the station can't be reached.
const KEEP = [/^\/api\/v2\/(now|station|species|insights|movement)$/, /^\/api\/v2\/insights\/[a-z-]+$/, /^\/api\/v2\/photos$/];
// Never from a cache: who's signed in, anything live, recordings, the settings and the admin pages.
const NEVER = [
	/^\/api\/v2\/(auth|stream|live|clips|settings|people|share-links|tokens|audit|notify|backups|update|models|import|setup)/,
	/^\/api\/docs/
];

sw.addEventListener('install', (event) => {
	event.waitUntil(caches.open(SHELL).then((cache) => cache.addAll(['/', ...ASSETS])));
});

sw.addEventListener('activate', (event) => {
	event.waitUntil(
		caches
			.keys()
			.then((keys) => Promise.all(keys.filter((k) => k !== SHELL && k !== DATA).map((k) => caches.delete(k))))
			.then(() => sw.clients.claim())
	);
});

sw.addEventListener('message', (event) => {
	if (event.data === 'skip-waiting') sw.skipWaiting(); // the person chose to reload into the new version
	if (event.data === 'forget') event.waitUntil(caches.delete(DATA)); // signed out: keep nothing of theirs
});

sw.addEventListener('fetch', (event) => {
	const request = event.request;
	if (request.method !== 'GET') return;
	const url = new URL(request.url);
	if (url.origin !== sw.location.origin || NEVER.some((r) => r.test(url.pathname))) return;

	if (ASSETS.has(url.pathname)) {
		event.respondWith(caches.match(request).then((hit) => hit ?? fetch(request)));
	} else if (request.mode === 'navigate') {
		// Any page of the app: the station's own index.html, or the kept one when it can't be reached.
		// (So too when a gateway answers in its place: an installed app opened on a browser's bare "HTTP ERROR 502".)
		event.respondWith(
			fetch(request).then(
				async (response) => (isGateway(response) ? ((await caches.match('/')) ?? response) : response),
				async () => (await caches.match('/')) ?? Response.error()
			)
		);
	} else if (/^\/api\/v2\/species\/\d+\/photo$/.test(url.pathname)) {
		// Photos are addressed by version, so a kept one is always right.
		event.respondWith(
			caches.open(DATA).then(async (cache) => {
				const hit = await cache.match(request);
				if (hit) return hit;
				const response = await fetch(request);
				if (response.ok) cache.put(request, response.clone()).catch(() => {}); // (no room for it: it is shown all the same)
				return response;
			})
		);
	} else if (KEEP.some((r) => r.test(url.pathname))) {
		event.respondWith(networkFirst(request));
	}
});

/** Keep an answer, marked with when it was fetched. */
async function keep(cache: Cache, request: Request, response: Response) {
	const headers = new Headers(response.headers);
	headers.set('X-Wrennie-Kept-At', String(Date.now()));
	await cache.put(request, new Response(await response.blob(), { status: response.status, headers }));
}

/** The station's answer when it can be reached (kept for later); otherwise the last one kept,
 * marked with when it was fetched. */
async function networkFirst(request: Request): Promise<Response> {
	const cache = await caches.open(DATA);
	try {
		const response = await fetch(request);
		if (isGateway(response)) throw new Error('Nothing behind the gateway');
		if (response.ok) await keep(cache, request, response.clone()).catch(() => {}); // (this device has no room for it: the station answered all the same)
		return response;
	} catch (err) {
		const kept = await cache.match(request);
		if (kept) {
			const headers = new Headers(kept.headers);
			headers.set('X-Wrennie-Offline', '1');
			return new Response(await kept.blob(), { status: kept.status, headers });
		}
		throw err;
	}
}

// Alerts sent to this browser (Web Push).
sw.addEventListener('push', (event) => {
	let message: { title?: string; body?: string; path?: string; image?: string } = {};
	try {
		message = event.data?.json() ?? {};
	} catch {
		message = { title: 'Wrennie', body: event.data?.text() };
	}
	event.waitUntil(
		sw.registration.showNotification(message.title ?? 'Wrennie', {
			body: message.body ?? '',
			icon: '/icons/icon-192.png',
			badge: '/icons/icon-192.png',
			// The bird's photo, when the station sends one along (fetched from the station itself).
			...(message.image ? { image: message.image } : {}),
			data: { path: message.path ?? '/' }
		})
	);
});

sw.addEventListener('notificationclick', (event) => {
	event.notification.close();
	const path: string = event.notification.data?.path ?? '/';
	event.waitUntil(
		sw.clients.matchAll({ type: 'window', includeUncontrolled: true }).then((windows) => {
			const open = windows.find((w) => new URL(w.url).origin === sw.location.origin);
			if (open) return open.navigate(path).then((w) => w?.focus());
			return sw.clients.openWindow(path);
		})
	);
});
