import { defineConfig } from '@playwright/test';

/**
 * Checks every screen of a running station (the demo, in CI) in a real browser: at a desktop and a
 * phone width, nothing runs off the side, nothing errors in the console, and axe finds no serious
 * accessibility problems. It uses a browser already on the machine (no download):
 * WRENNIE_BROWSER=msedge on Windows, chrome in CI.
 */
const BASE = process.env.WRENNIE_URL ?? 'http://127.0.0.1:8390';

export default defineConfig({
	testDir: 'tests',
	timeout: 60_000,
	fullyParallel: false,
	workers: 1,
	reporter: process.env.CI ? [['list'], ['github']] : 'list',
	use: {
		baseURL: BASE,
		// A bird new to the station is announced once on each device, by a card in a corner of the
		// window. The tests start as a device that has already been shown it, so the card isn't over
		// whatever a test is about to press; its own test (foundations) starts as a new device.
		storageState: { cookies: [], origins: [{ origin: new URL(BASE).origin, localStorage: [{ name: 'wrennie.newbird.shown', value: '9999999999999' }] }] },
		channel: process.env.WRENNIE_BROWSER ?? 'chrome',
		serviceWorkers: 'block', // test the app itself, not a kept copy of it
		trace: 'retain-on-failure'
	},
	projects: [
		{ name: 'desktop', use: { viewport: { width: 1440, height: 900 } } },
		{ name: 'dark', use: { viewport: { width: 1440, height: 900 }, colorScheme: 'dark' } },
		{ name: 'phone', use: { viewport: { width: 375, height: 812 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 } }
	]
});
