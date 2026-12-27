import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';
import { clearOfBars } from './bars';

// Pages that came apart when the station didn't answer for a
// moment, when a laptop woke, or when the live picture changed its size. Each is done here again.

const DEMO = { name: process.env.WRENNIE_USER ?? 'demo', password: process.env.WRENNIE_PASSWORD ?? 'maple-lane' };

const get = async (page: Page, path: string) => (await page.request.get(path)).json();

test.beforeEach(async ({ page }) => {
	const answer = await page.request.post('/api/v2/auth/login', { data: DEMO });
	expect(answer.ok(), 'signing in to the demo station').toBeTruthy();
});

async function fitsAndReads(page: Page, what: string) {
	const wide = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
	expect(wide, `nothing runs off the side ${what}`).toBeLessThanOrEqual(1);
	await clearOfBars(page);
	const axe = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']).analyze();
	expect(
		axe.violations.filter((v) => v.impact === 'serious' || v.impact === 'critical').map((v) => `${v.id}: ${v.nodes[0]?.target.join(' ')}`),
		`accessibility ${what}`
	).toEqual([]);
}

test('Settings that can’t be loaded are never shown as others, nor saved over', async ({ page }) => {
	// Someone opens one settings page, and then another while the station doesn't answer. It used to
	// show what a new station starts with as changes not saved yet, and Save wrote those over the
	// station's. (The answers are the station's own, with values no page starts out with.)
	const real = await get(page, '/api/v2/settings');
	const set = structuredClone(real);
	set.detection.min_conf = 0.61;
	set.detection.min_hits = 3;
	set.review.spot_checks = 5;
	const saved: unknown[] = [];
	let answers: boolean | 'with a fault' = true;
	await page.route('**/api/v2/settings', (route) => {
		if (route.request().method() !== 'GET') {
			saved.push(route.request().postDataJSON());
			return route.fulfill({ status: 500, json: { detail: 'The test stops every save.' } });
		}
		if (answers === 'with a fault') return route.fulfill({ status: 500, json: { detail: 'Something went wrong.' } });
		return answers ? route.fulfill({ json: set }) : route.abort();
	});
	const save = page.getByRole('button', { name: 'Save changes' });
	const waits = page.getByRole('alert').filter({ hasText: 'These settings couldn’t be loaded' });
	const TO = ['listening', 'detection', 'station', 'recordings', 'appearance', 'advanced'];
	for (const [i, name] of TO.entries()) {
		answers = true;
		await page.goto(`/station/settings/${TO[(i + 1) % TO.length]}`);
		await expect(page.locator('.setting').first()).toBeVisible({ timeout: 15_000 });
		answers = false;
		await page.evaluate((to) => {
			const link = document.querySelector<HTMLAnchorElement>(`a[href="/station/settings/${to}"]`) ?? document.body.appendChild(document.createElement('a'));
			link.href = `/station/settings/${to}`;
			link.click();
		}, name);
		await expect(waits, `${name}: that it couldn’t load`).toBeVisible();
		await expect(save, `${name}: nothing to save`).toBeHidden();
		await expect(page.locator('main .setting'), `${name}: no form`).toHaveCount(0);
	}
	await fitsAndReads(page, 'on a settings page that couldn’t load');
	// Only the settings don't come, and the station answers everything else: it is asked for them now
	// and then, not over and over as fast as they fail (some thirty times a second, it was).
	let more = 0;
	page.on('request', (r) => new URL(r.url()).pathname === '/api/v2/settings' && (more += 1));
	for (let i = 0; i < 6; i++) {
		await page.evaluate(() => fetch('/api/v2/health'));
		await page.waitForTimeout(500);
	}
	expect(more, 'asked again now and then').toBeLessThanOrEqual(2);
	// It asks again by itself once the station can be reached, or when it is told to; and then it
	// shows what is set, with nothing to save.
	answers = 'with a fault';
	await page.goto('/station/settings/detection');
	await expect(waits).toBeVisible();
	answers = true;
	await page.getByRole('button', { name: 'Try again' }).click();
	await expect(page.getByLabel(/Heard in at least/)).toHaveValue('3');
	await expect(page.getByRole('region', { name: 'Current settings' })).toContainText('0.61');
	await expect(save).toBeHidden();
	expect(saved, 'nothing was saved in all this').toEqual([]);
});

test('A page that wakes asks once for what it missed, not once for every bird', async ({ page }) => {
	const template = (await get(page, '/api/v2/events?limit=1&counted=true')).items[0];
	test.skip(!template, 'this station has heard nothing to borrow a detection from');
	const missed = Array.from({ length: 400 }, (_, i) => `id: ${900_000 + i}\nevent: detection\ndata: ${JSON.stringify({ ...template, id: 900_000 + i })}\n\n`).join('');
	let told = 0;
	await page.route('**/api/v2/stream', (route) => {
		told += 1;
		return told === 1 ? route.fulfill({ contentType: 'text/event-stream', body: `retry: 60000\n\n${missed}` }) : route.abort();
	});
	const asked = { queue: 0, now: 0 };
	page.on('request', (r) => {
		const path = new URL(r.url()).pathname;
		if (path === '/api/v2/review/queue') asked.queue += 1;
		if (path === '/api/v2/now') asked.now += 1;
	});
	for (const path of ['/birds', '/display']) {
		told = asked.queue = asked.now = 0;
		await page.goto(path);
		await expect.poll(() => told).toBeGreaterThan(0);
		await page.waitForTimeout(3500);
		expect(asked.queue, `${path}: how often Review was asked`).toBeLessThanOrEqual(4);
		expect(asked.now, `${path}: how often the day was asked for`).toBeLessThanOrEqual(5);
	}
});

/** A made-up microphone: twenty seconds with a whistle in every other one, and `then` after them. */
async function microphone(page: Page, then: 'ends' | 'silence' | 'sound') {
	await page.route('**/api/v2/live', (route) =>
		route.fulfill({ json: { available: true, reason: null, sources: [{ index: 0, name: 'A made-up microphone', rate: 48_000 }] } })
	);
	await page.addInitScript((how) => {
		const RATE = 48_000;
		const asked = { times: 0 };
		(window as unknown as { asked: typeof asked }).asked = asked;
		const real = window.fetch.bind(window);
		const whistle = (seconds: number, on: (i: number) => boolean) => {
			const out = new Int16Array(seconds * RATE);
			for (let i = 0; i < out.length; i++) if (on(i)) out[i] = 6000 * Math.sin((2 * Math.PI * 3000 * i) / RATE);
			return out;
		};
		window.fetch = (input: RequestInfo | URL, init?: RequestInit) => {
			const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
			if (!url.includes('/api/v2/live/audio')) return real(input, init);
			asked.times += 1;
			const first = asked.times === 1;
			const past = whistle(20, (i) => Math.floor(i / RATE) % 2 === 1);
			const body = new ReadableStream<Uint8Array>({
				start(controller) {
					controller.enqueue(new Uint8Array(past.buffer));
					// The first connection goes the way the test asks; the next one works.
					if (how === 'ends' && first) setTimeout(() => controller.close(), 1200);
					else if (how === 'sound' || !first) {
						const more = setInterval(() => controller.enqueue(new Uint8Array(whistle(0.5, () => false).buffer)), 500);
						init?.signal?.addEventListener('abort', () => clearInterval(more));
					}
					init?.signal?.addEventListener('abort', () => controller.error(new DOMException('The page stopped listening', 'AbortError')));
				}
			});
			return Promise.resolve(
				new Response(body, { headers: { 'X-Sample-Rate': String(RATE), 'X-Start-Utc-Ms': String(Date.now() - 20_000), 'X-Preroll-Samples': String(past.length) } })
			);
		};
	}, then);
}

const connections = (page: Page) => page.evaluate(() => (window as unknown as { asked: { times: number } }).asked.times);

/** How much of the live picture is brightly drawn, as a share of its columns. */
const drawn = (page: Page) =>
	page.evaluate(() => {
		const canvas = document.querySelector<HTMLCanvasElement>('.scope canvas')!;
		const { width, height } = canvas;
		const { data } = canvas.getContext('2d')!.getImageData(0, 0, width, height);
		let columns = 0;
		for (let x = 0; x < width; x++) {
			for (let y = 0; y < height; y++) {
				const o = (y * width + x) * 4;
				if (Math.abs(data[o] - data[0]) + Math.abs(data[o + 1] - data[1]) + Math.abs(data[o + 2] - data[2]) > 150) {
					columns++;
					break;
				}
			}
		}
		return columns / width;
	});

test('Live: the picture is drawn again whatever empties it, held still or not', async ({ page, isMobile }) => {
	await microphone(page, 'sound');
	await page.goto('/live');
	await expect(page.locator('.scope canvas')).toBeVisible({ timeout: 15_000 });
	await expect.poll(() => drawn(page), { message: 'the whistles are in the picture' }).toBeGreaterThan(0.25);
	const size = page.viewportSize()!;
	const shown = (why: string) => expect.poll(() => drawn(page), { message: `the picture ${why}` }).toBeGreaterThan(0.25);

	// The window a little narrower, and a little lower; the device turning dark, and light again.
	await page.setViewportSize({ width: size.width - 24, height: size.height });
	await shown('after the window was made narrower');
	await page.setViewportSize({ width: size.width - 24, height: isMobile ? 740 : 700 });
	await shown('after the window was made lower');
	await page.setViewportSize(size);
	const scheme = await page.evaluate(() => (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'));
	await page.emulateMedia({ colorScheme: scheme === 'dark' ? 'light' : 'dark' });
	await shown('after the device changed its colours');
	await page.emulateMedia({ colorScheme: scheme });
	await shown('after it changed them back');

	// Held still, and then given the whole screen: to look closely at a call is what both are for.
	await page.getByRole('button', { name: 'Freeze' }).click();
	await page.getByRole('button', { name: 'Full screen', exact: true }).click();
	await expect(page.getByRole('button', { name: 'Leave full screen' })).toBeVisible();
	await page.waitForTimeout(600);
	await shown('held still, on the full screen');
	const held = await drawn(page);
	await page.waitForTimeout(1500);
	expect(await drawn(page), 'and it stays still').toBeCloseTo(held, 2);
	await page.getByRole('button', { name: 'Leave full screen' }).click();
	await page.waitForTimeout(600);
	await shown('held still, back in its place');
	await page.getByRole('button', { name: /Resume/ }).click();
	await shown('let go');
});

for (const how of ['ends', 'silence'] as const) {
	test(`Live: sound that ${how === 'ends' ? 'the station ends' : 'stops without a word'} is connected again by itself`, async ({ page }) => {
		// Listening started again on the station gives the page another microphone to connect to. It
		// used to go on waiting at the old one for good, and say that it was listening.
		await microphone(page, how);
		await page.goto('/live');
		await expect.poll(() => connections(page), { timeout: 15_000 }).toBe(1);
		await expect.poll(() => connections(page), { timeout: 15_000, message: 'it connected again' }).toBe(2);
		await page.waitForTimeout(2500);
		expect(await connections(page), 'and stayed connected').toBe(2);
	});
}

test('Insights: charts mark the day another model began to name the birds', async ({ page }) => {
	const station = await get(page, '/api/v2/station');
	const back = (days: number) => new Date(Date.parse(`${station.local_date}T00:00:00Z`) - days * 86_400_000).toISOString().slice(0, 10);
	let on: string | null = back(20);
	await page.route('**/api/v2/station', (route) => route.fulfill({ json: { ...station, moved_on: on } }));
	const note = page.getByText('Moved to Wrennie on');
	for (const path of ['/insights/explore?period=90&by=day', '/insights/nights', '/insights/daily-song']) {
		await page.goto(path);
		await expect(note, `${path}: what the line is`).toHaveCount(1, { timeout: 15_000 });
		await expect(page.locator('.moved'), `${path}: the line`).toHaveCount(1); // (a line straight down has no width, so it can't be "visible")
	}
	await fitsAndReads(page, 'with the move marked on a chart');
	// By the hour of the day there is no day to mark; and a station that never moved has none at all.
	await page.goto('/insights/explore?period=90&by=hour');
	await expect(page.locator('.chart svg')).toBeVisible({ timeout: 15_000 });
	await expect(note).toHaveCount(0);
	on = null;
	await page.goto('/insights/nights');
	await expect(page.locator('.barchart')).toBeVisible({ timeout: 15_000 });
	await expect(note).toHaveCount(0);
});

test('Live updates come back after a restart, even where something else answers for the station meanwhile', async ({ page }) => {
	// Over Tailscale's https address, a restarting station is a "502" from Tailscale: an answer, which
	// ends a browser's feed for good. The page looked well, and no new bird ever reached it.
	const template = (await get(page, '/api/v2/events?limit=1&counted=true')).items[0];
	test.skip(!template, 'this station has heard nothing to borrow a detection from');
	let asked = 0;
	await page.route('**/api/v2/stream', (route) => {
		asked += 1;
		if (asked <= 2) return route.fulfill({ status: 502, contentType: 'text/html', body: '<h1>Bad gateway</h1>' });
		return route.fulfill({
			contentType: 'text/event-stream',
			body: `retry: 60000\n\nid: 900000\nevent: detection\ndata: ${JSON.stringify({ ...template, id: 900_000 })}\n\n`
		});
	});
	const now: number[] = [];
	page.on('request', (r) => new URL(r.url()).pathname === '/api/v2/now' && now.push(asked));
	await page.goto('/');
	await expect.poll(() => asked, { message: 'asked again, twice over', timeout: 20_000 }).toBe(3);
	await expect.poll(() => now.includes(3), { message: 'and Today heard of the bird it brought', timeout: 15_000 }).toBe(true);
});

test('A detection’s page is only ever the one its address names, however late another arrives', async ({ page }) => {
	const [first, second] = (await get(page, '/api/v2/events?limit=40&counted=true')).items.filter(
		(e: { common_name: string }, i: number, all: { common_name: string }[]) => all.findIndex((o) => o.common_name === e.common_name) === i
	);
	test.skip(!second, 'this station has heard fewer than two birds');
	let late: (() => void) | null = null;
	await page.route(`**/api/v2/detections/${first.id}`, async (route) => {
		await new Promise<void>((go) => (late = go));
		await route.continue();
	});
	await page.goto(`/detections/${first.id}`);
	await expect.poll(() => late !== null).toBe(true);
	await page.evaluate((to) => {
		const link = document.body.appendChild(document.createElement('a'));
		link.href = to;
		link.click();
	}, `/detections/${second.id}`);
	const name = page.getByRole('heading', { level: 1 });
	await expect(name).toContainText(second.common_name);
	const arrived = page.waitForResponse(`**/api/v2/detections/${first.id}`);
	late!();
	await arrived;
	await page.waitForTimeout(400);
	await expect(name).toContainText(second.common_name);
});

test('A recording that couldn’t be fetched is fetched again at the next press', async ({ page }) => {
	const heard = (await get(page, '/api/v2/events?limit=60&counted=true')).items.find((e: { clip: unknown }) => e.clip);
	test.skip(!heard, 'this station kept no recording');
	let asked = 0;
	await page.route(`**${new URL(heard.clip.url, 'http://station').pathname}**`, (route) => {
		asked += 1;
		return asked === 1 ? route.abort() : route.continue();
	});
	await page.goto(`/detections/${heard.id}`);
	// (On a phone it is further down the page, and is fetched once it is looked at.)
	await page.getByRole('region', { name: 'The recording', exact: true }).scrollIntoViewIfNeeded();
	const again = page.getByRole('button', { name: 'Try again' });
	await expect(page.getByText('This recording couldn’t be loaded')).toBeVisible();
	await fitsAndReads(page, 'with a recording that couldn’t be loaded');
	await again.click();
	await expect(page.getByRole('button', { name: /^(Play|Pause) / }).first()).toBeVisible({ timeout: 15_000 });
	expect(asked).toBe(2);
});
