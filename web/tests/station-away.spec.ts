import http from 'node:http';
import type { AddressInfo } from 'node:net';
import { expect, test, type Page, type Route } from '@playwright/test';

// A station that stops answering part-way through a visit (switched off, restarting, out of reach):
// the app says so in plain words, on every page, and says when the station answers again. The
// station itself is never touched: this browser's requests to it are cut for a while.

const DEMO = { name: process.env.WRENNIE_USER ?? 'demo', password: process.env.WRENNIE_PASSWORD ?? 'maple-lane' };
const cut = (route: Route) => route.abort('connectionrefused');

test.beforeEach(async ({ page }) => {
	const answer = await page.request.post('/api/v2/auth/login', { data: DEMO });
	expect(answer.ok(), 'signing in to the demo station').toBeTruthy();
});

async function settled(page: Page) {
	await page.waitForLoadState('networkidle', { timeout: 20_000 }).catch(() => {});
	await page.waitForTimeout(300);
}

/** Go somewhere the way a person would: from the menu down the side, or on a phone from "More". */
async function open(page: Page, isMobile: boolean, place: 'Review' | 'Insights' | 'Station') {
	const menu = page.getByRole('navigation', { name: 'Main' });
	if (isMobile) {
		await menu.getByRole('link', { name: /^More/ }).click();
		await page.locator('main').getByRole('link', { name: new RegExp(`^${place}`) }).click();
	} else {
		// (The station's link is at the menu's foot: how it is doing, its name, then "Station".)
		await menu.getByRole('link', { name: place === 'Station' ? /Station$/ : new RegExp(`^${place}`) }).click();
	}
}

test('a station that stops answering is said so plainly, and so is its return', async ({ page, context, isMobile }) => {
	await page.goto('/');
	await settled(page);
	const away = page.getByRole('status').filter({ hasText: 'Can’t reach the station.' });
	const back = page.getByRole('status').filter({ hasText: 'The station is answering again.' });
	await expect(away).toHaveCount(0);

	await context.route('**/api/**', cut);
	// Pages that keep nothing on the device: each says what is wrong, in the app's words, not the browser's.
	for (const [place, path] of [
		['Review', '/review'],
		['Insights', '/insights']
	] as const) {
		await open(page, isMobile, place);
		await expect(page).toHaveURL(new RegExp(`${path}$`));
		await expect(away, `on ${path}`).toBeVisible();
		await expect(away).toContainText('switched on');
		await expect(page.locator('main'), `on ${path}`).toContainText('The station isn’t answering right now');
		await expect(page.locator('main'), `on ${path}`).not.toContainText(/Failed to fetch|NetworkError|Load failed/);
	}
	// The Station page says the same of itself, instead of "Checking…" for ever.
	await open(page, isMobile, 'Station');
	await expect(page).toHaveURL(/\/station$/);
	await expect(page.getByRole('heading', { name: 'The station isn’t answering' })).toBeVisible();
	await expect(page.locator('main')).not.toContainText('Checking…');

	// It answers again: the app says so within a few seconds, and offers the page afresh.
	await context.unroute('**/api/**', cut);
	await expect(back).toBeVisible({ timeout: 15_000 });
	await expect(away).toHaveCount(0);
	await back.getByRole('button', { name: 'Reload' }).click();
	await settled(page);
	await expect(page.getByRole('heading', { name: 'The station isn’t answering' })).toHaveCount(0);
	await expect(page.getByRole('status').filter({ hasText: /station is answering|reach the station/ })).toHaveCount(0);
});

test('a page opened while the station is away opens by itself when it is back', async ({ page, context }) => {
	await context.route('**/api/**', cut);
	await page.goto('/insights/explore');
	await expect(page.getByRole('heading', { name: 'The station isn’t answering' })).toBeVisible();
	await context.unroute('**/api/**', cut);
	await expect(page.getByRole('heading', { name: 'Explore the data' })).toBeVisible({ timeout: 20_000 });
	await expect(page.locator('.chart-panel h2')).not.toHaveText(/Loading/, { timeout: 15_000 });
});

test('a gateway that answers in the station’s place isn’t taken for the station', async ({ page, context }) => {
	// Over Tailscale's https address, or behind a proxy, a station that is restarting is a "502" with
	// nothing in it. It was taken for the station's own answer: Today stayed on its placeholder and
	// no page said why, and an app opened just then never opened by itself.
	const gateway = (route: Route) => route.fulfill({ status: 502, body: '' });
	await page.goto('/');
	await settled(page);
	const away = page.getByRole('status').filter({ hasText: 'Can’t reach the station.' });
	await context.route('**/api/**', gateway);
	await page.goto('/more');
	// (A page opened while it is away says so, and opens by itself when the station is back.)
	await expect(page.getByRole('heading', { name: 'The station isn’t answering' })).toBeVisible();
	await context.unroute('**/api/**', gateway);
	await expect(page.getByRole('heading', { name: 'More' })).toBeVisible({ timeout: 20_000 });

	// One that was open says so too.
	await context.route('**/api/**', gateway);
	await page.locator('main').getByRole('link', { name: /^Insights/ }).click();
	await expect(away).toBeVisible();
	await expect(page.locator('main')).toContainText('The station isn’t answering right now');
	await context.unroute('**/api/**', gateway);
	await expect(page.getByRole('status').filter({ hasText: 'The station is answering again.' })).toBeVisible({ timeout: 15_000 });

	// The station's own refusal of that kind has its reason with it, and is still the station answering.
	await context.route('**/api/v2/insights', (route) => route.fulfill({ status: 503, json: { detail: 'Busy just now.' } }));
	await page.reload();
	await expect(page.locator('main')).toContainText('Busy just now.');
	await expect(away).toHaveCount(0);
});

test.describe('installed', () => {
	// (Where a browser runs the service worker: on https, or on the computer itself, as here.)
	test.use({ serviceWorkers: 'allow' });
	test.skip(({ isMobile, colorScheme }) => isMobile || colorScheme === 'dark', 'the same everywhere');

	test('the app opens with what it kept while a gateway answers for the station, and a full device isn’t taken for a station that is away', async ({ browser }) => {
		const station = new URL(process.env.WRENNIE_URL ?? 'http://127.0.0.1:8390');
		let away = false;
		const gateway = http.createServer((ask, answer) => {
			if (away) return void answer.writeHead(502).end();
			const on = http.request({ host: station.hostname, port: station.port, path: ask.url, method: ask.method, headers: ask.headers }, (got) => {
				answer.writeHead(got.statusCode ?? 500, got.headers);
				got.pipe(answer);
			});
			on.on('error', () => answer.destroy());
			answer.on('close', () => on.destroy());
			ask.pipe(on);
		});
		await new Promise<void>((ready) => gateway.listen(0, '127.0.0.1', ready));
		const baseURL = `http://localhost:${(gateway.address() as AddressInfo).port}`;
		const context = await browser.newContext({ baseURL, serviceWorkers: 'allow' });
		try {
			await context.request.post('/api/v2/auth/login', { data: DEMO });
			const page = await context.newPage();
			await page.goto('/');
			await page.evaluate(() => navigator.serviceWorker.ready);
			await expect.poll(() => page.evaluate(() => !!navigator.serviceWorker.controller)).toBe(true);
			await page.reload();
			await settled(page);
			const banner = page.getByRole('status').filter({ hasText: /reach the station|answering again/ });
			await expect(page.locator('h1.headline')).toBeVisible();
			await expect(banner).toHaveCount(0);

			// No more room on this device: today is shown as the station says it is, and nothing says it is away.
			const devtools = await context.newCDPSession(page);
			const { usage } = await devtools.send('Storage.getUsageAndQuota', { origin: baseURL });
			await devtools.send('Storage.overrideQuotaForOrigin', { origin: baseURL, quotaSize: Math.max(1, usage) });
			let kept = 0;
			page.on('response', (r) => r.headers()['x-wrennie-offline'] && (kept += 1));
			await page.reload();
			await settled(page);
			await expect(page.locator('h1.headline')).toBeVisible();
			expect(kept, 'answers from before, while the station answers').toBe(0);
			await expect(banner).toHaveCount(0);

			away = true;
			await page.goto('/');
			await expect(page.getByRole('heading', { name: 'The station isn’t answering' })).toBeVisible();
			away = false;
			await expect(page.locator('h1.headline')).toBeVisible({ timeout: 20_000 });
		} finally {
			await context.close();
			gateway.close();
			gateway.closeAllConnections();
		}
	});
});
