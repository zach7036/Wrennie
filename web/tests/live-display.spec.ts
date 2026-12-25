import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';
import { clearOfBars } from './bars';

// Listening aids on the Live page, the microphone's address for other apps, and the wall display.
// The demo station has no microphone of its own, so nothing here plays sound: the address is made,
// checked and taken away again, a share link is made and turned off, and what a test chose for
// itself (the pitch) is put back.

const DEMO = { name: process.env.WRENNIE_USER ?? 'demo', password: process.env.WRENNIE_PASSWORD ?? 'maple-lane' };

let csrf = '';
let prefsBefore: Record<string, unknown> = {};

const get = async (page: Page, path: string) => (await page.request.get(path)).json();

test.beforeEach(async ({ page }) => {
	const answer = await page.request.post('/api/v2/auth/login', { data: DEMO });
	expect(answer.ok(), 'signing in to the demo station').toBeTruthy();
	csrf = (await answer.json()).csrf;
	prefsBefore = (await get(page, '/api/v2/me/prefs')).prefs;
});

test.afterEach(async ({ page }) => {
	const headers = { 'X-CSRF-Token': csrf };
	// As it was: this person's own choices, no listening address, and no share link of a test's.
	await page.request.put('/api/v2/me/prefs', { data: { prefs: prefsBefore }, headers });
	await page.request.delete('/api/v2/live/address', { headers });
	const links = (await get(page, '/api/v2/share-links')).items as { id: number; label: string }[];
	for (const link of links.filter((l) => l.label === 'A test’s wall display')) await page.request.delete(`/api/v2/share-links/${link.id}`, { headers });
});

async function settled(page: Page) {
	await page.waitForLoadState('networkidle', { timeout: 20_000 }).catch(() => {});
	await page.waitForTimeout(300);
}

async function fitsAndReads(page: Page, what: string) {
	const wide = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
	expect(wide, `nothing runs off the side ${what}`).toBeLessThanOrEqual(1);
	await clearOfBars(page); // (no button judged by the sliver of it showing beside a bar's)
	const axe = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']).analyze();
	expect(
		axe.violations.filter((v) => v.impact === 'serious' || v.impact === 'critical').map((v) => `${v.id}: ${v.nodes[0]?.target.join(' ')}`),
		`accessibility ${what}`
	).toEqual([]);
}

test('Live: listening aids are yours, and the microphone has an address for other apps', async ({ page, browser }) => {
	await page.goto('/live');
	await settled(page);
	// The dark panel holds the sound: it says in words how things stand, and its one gold button
	// starts the sound. Opening the page never does.
	const panel = page.getByRole('region', { name: 'Live sound' });
	await expect(panel.getByRole('status')).not.toBeEmpty();
	await expect(panel.getByRole('button', { name: 'Listen', exact: true })).toBeVisible();
	await expect(panel.getByRole('button', { name: 'Stop listening' })).toHaveCount(0);
	await page.evaluate(() => window.scrollTo(0, 0)); // (nothing half under the bars at the screen's edges)
	await fitsAndReads(page, 'on Live');

	// Everything that changes what is heard opens from one button on the panel, "Sound".
	const soundButton = panel.getByRole('button', { name: 'Sound', exact: true });
	await soundButton.click();
	const sound = page.getByRole('group', { name: 'Sound' });
	await expect(sound.getByRole('slider', { name: 'Volume' })).toBeVisible();
	await expect(sound.getByRole('checkbox', { name: /Birdsong focus/ })).toBeVisible();
	// It opens whole inside the window. (Measured where the page put it, once it has finished
	// appearing and before anything in it is pressed: pressing a control that is still moving makes
	// the test's own browser scroll the page to reach it, which no visitor's does.)
	const fits = await sound.evaluate(async (el) => {
		await Promise.all(el.getAnimations({ subtree: true }).map((a) => a.finished.catch(() => null)));
		const box = el.getBoundingClientRect();
		return box.top >= 0 && box.left >= 0 && box.right <= window.innerWidth && box.bottom <= window.innerHeight;
	});
	expect(fits, 'the Sound controls open whole inside the window').toBe(true);
	// The pitch is one of this person's listening aids: chosen here, kept with their account.
	await sound.getByLabel(/Lower the pitch/).selectOption('-12');
	await expect.poll(async () => (await get(page, '/api/v2/me/prefs')).prefs.listening?.pitch).toBe(-12);
	await sound.getByRole('checkbox', { name: /Even out loud and quiet/ }).check();
	await expect(sound.getByRole('checkbox', { name: /Even out loud and quiet/ })).toBeChecked();
	await fitsAndReads(page, 'on Live with Sound open');
	await page.keyboard.press('Escape');
	await expect(sound).toBeHidden();
	await expect(soundButton).toHaveAttribute('aria-expanded', 'false');

	// An address for VLC, a speaker or Home Assistant: shown once, with a key in it.
	const otherApps = page.getByRole('button', { name: 'Play in other apps' });
	await otherApps.click();
	const dialog = page.getByRole('dialog', { name: 'Play in other apps' });
	await expect(dialog).toContainText('There is no address yet.');
	await fitsAndReads(page, 'on Live with the other-apps dialog open');
	await dialog.getByRole('button', { name: 'Make an address' }).click();
	const shown = (await dialog.locator('code').textContent()) ?? '';
	expect(shown).toMatch(/^https?:\/\/.+\/api\/v2\/live\/listen\.mp3\?key=[\w-]{30,}$/);
	const first = new URL(shown);
	await dialog.getByRole('button', { name: 'Done' }).click();
	await expect(dialog).toBeHidden();

	// The key opens that stream for someone who isn't signed in, and nothing else. (The demo has no
	// microphone, so past the door there is nothing to play: 404. Without the key the door is shut.)
	const stranger = await browser.newContext({ baseURL: new URL(page.url()).origin });
	const door = `${first.pathname}${first.search}`;
	expect((await stranger.request.get(door)).status()).toBe(404);
	expect((await stranger.request.get(first.pathname)).status()).toBe(401);
	expect((await stranger.request.get(`/api/v2/now${first.search}`)).status()).toBe(401);

	// It isn't shown again; a new one stops the old one working; and it can be turned off.
	await otherApps.click();
	await expect(dialog).toContainText('There is an address');
	await expect(dialog.locator('code')).toHaveCount(0);
	await dialog.getByRole('button', { name: 'Make a new address' }).click();
	await expect(dialog).toContainText('will stop working');
	await dialog.getByRole('button', { name: 'Make a new address' }).click();
	const second = new URL((await dialog.locator('code').textContent()) ?? '');
	expect(second.search).not.toBe(first.search);
	expect((await stranger.request.get(door)).status()).toBe(401);
	expect((await stranger.request.get(`${second.pathname}${second.search}`)).status()).toBe(404);
	await dialog.getByRole('button', { name: 'Done' }).click();
	await otherApps.click();
	await dialog.getByRole('button', { name: 'Turn it off' }).click();
	await dialog.getByRole('button', { name: 'Turn it off' }).click();
	await expect(dialog).toContainText('There is no address yet.');
	expect((await stranger.request.get(`${second.pathname}${second.search}`)).status()).toBe(401);
	await stranger.close();
});

// The detection log: everything the model heard, counted or not, a link away from the foot of Live.
test('Live: the detection log lists what was heard, its score, and whether it counted and why', async ({ page, isMobile }) => {
	type Heard = { id: number; common_name: string; status: string; max_conf: number; hits: number };
	const [everything, counted, held] = await Promise.all([
		get(page, '/api/v2/events?limit=60'),
		get(page, '/api/v2/events?limit=60&counted=true'),
		get(page, '/api/v2/events?limit=60&held=true')
	]);
	test.skip(!everything.items.length, 'the station has heard nothing yet');
	// (A station that is listening hears more as the test goes: the log is held to what it had.)
	await page.route('**/api/v2/events?*', (route) => {
		const asked = new URL(route.request().url()).searchParams;
		if (asked.has('before_id')) return route.fallback();
		return route.fulfill({ json: asked.get('held') ? held : asked.get('counted') ? counted : everything });
	});
	await page.goto('/live');
	await settled(page);
	// Low on Live, a way to it that says what it is.
	const way = page.getByRole('link', { name: /Detection log/ });
	await expect(way).toContainText('what counted, and why the rest didn’t');
	await way.click();
	await expect(page).toHaveURL(/\/live\/log$/);
	await settled(page);
	await expect(page.getByRole('heading', { level: 1, name: 'Detection log' })).toBeVisible();
	// It says what it takes to count, in the station's own numbers.
	await expect(page.locator('.page-top .lede')).toContainText(/As the station is set now, a bird counts when it scores 0\.\d\d or more\. One it doesn’t know yet needs that in .* three-second windows?, or 0\.\d\d once\. Nothing\s+scoring under 0\.\d\d is kept\./);
	// A line for each detection, newest first: its time, the bird, the score itself, and the verdict.
	const rows = page.locator('.row:not(.head)');
	await expect(rows).toHaveCount(everything.items.length);
	const newest: Heard = everything.items[0];
	await expect(rows.first()).toContainText(newest.common_name);
	await expect(rows.first().locator('.score b')).toHaveText(newest.max_conf.toFixed(2));
	await expect(rows.first().locator('.chip')).toHaveText(['confirmed', 'verified'].includes(newest.status) ? 'Counted' : 'Not counted');
	await expect(rows.first().locator('.why')).not.toHaveText('');
	await expect(rows.first().locator('a.when')).toHaveAttribute('href', `/detections/${newest.id}`);
	await fitsAndReads(page, 'on the detection log');

	// Narrowed to what didn't count: each says why. And to what did.
	const which = page.getByRole('group', { name: 'Which detections' });
	await which.getByRole('button', { name: 'Not counted' }).click();
	await expect(page).toHaveURL(/show=held$/);
	if (held.items.length) {
		await expect(rows).toHaveCount(held.items.length);
		await expect(page.locator('.row:not(.head) .chip').first()).toHaveText('Not counted');
		await expect(page.locator('.row:not(.head) .chip', { hasText: /^Counted$/ })).toHaveCount(0);
		await expect(rows.first().locator('.why')).toHaveText(/only \d+ windows?|Set aside|left out here|waits for your yes|said no|Too faint/);
	} else {
		await expect(page.getByText('Nothing has been left uncounted.')).toBeVisible();
	}
	await which.getByRole('button', { name: 'Counted', exact: true }).click();
	await expect(page).toHaveURL(/show=counted$/);
	await expect(rows).toHaveCount(counted.items.length);
	await expect(page.locator('.row:not(.head) .chip', { hasText: 'Not counted' })).toHaveCount(0);
	if (isMobile) await fitsAndReads(page, 'on the detection log, on a phone, with what counted');
});

test('Display: the station on a wall, opened from the app or straight from a share link', async ({ page, browser }) => {
	const now = await get(page, '/api/v2/now');
	const station = await get(page, '/api/v2/station');

	// From the Live page: nothing of the app around it, the station's name and the time.
	await page.goto('/live');
	await settled(page);
	// (Its way in is with the page's quiet buttons, beside its name; Freeze, which holds the picture
	// still, is on the picture itself, where there is one.)
	const actions = page.locator('.page-tools');
	await expect(actions.getByRole('button', { name: /^Freeze/ })).toHaveCount(0);
	const freeze = page.getByRole('region', { name: 'Live sound' }).getByRole('button', { name: /^(Freeze|Frozen)/ });
	if (await freeze.count()) {
		await expect(freeze).toHaveAttribute('aria-pressed', 'false');
		await freeze.click();
		await expect(freeze).toHaveAttribute('aria-pressed', 'true');
		await expect(freeze).toHaveText(/Frozen · Resume/i);
		await fitsAndReads(page, 'on Live with the picture held still');
		await freeze.click();
		await expect(freeze).toHaveAttribute('aria-pressed', 'false');
	}
	await actions.getByRole('link', { name: 'Display mode' }).click();
	await expect(page).toHaveURL(/\/display$/);
	await settled(page);
	await expect(page.locator('.display .where')).toHaveText(station.name);
	await expect(page.getByRole('navigation')).toHaveCount(0);
	await expect(page.locator('.display .clock')).toHaveText(/\d{1,2}:\d{2}/);
	await expect(page.locator('.display').getByRole('img', { name: 'Wrennie' })).toBeVisible();
	if (now.hero) {
		await expect(page.getByRole('heading', { level: 1 })).toHaveText(now.hero.common_name);
		// The little bars of how sure BirdNET was sit in their line, beside the word for it: never on
		// the bird's photo (where a chart's style of the same name once put them).
		const [bars, line, art] = await Promise.all(
			['.heard .sure > .bars', '.heard .sure', '.heard .art'].map((s) => page.locator(s).boundingBox())
		);
		expect(bars && line && art, 'the bird last heard shows its photo, and how sure BirdNET was').toBeTruthy();
		expect(bars!.y >= line!.y - 1 && bars!.y + bars!.height <= line!.y + line!.height + 1, 'the bars are in their line').toBe(true);
		const apart =
			bars!.x >= art!.x + art!.width || bars!.x + bars!.width <= art!.x || bars!.y >= art!.y + art!.height || bars!.y + bars!.height <= art!.y;
		expect(apart, 'the bars are not on the photo').toBe(true);
	}
	// The day so far runs along the foot, whatever has the screen above it.
	if (now.today.species) await expect(page.locator('.display .band')).toContainText('so far today');
	await fitsAndReads(page, 'on the display');

	// The scenes take turns by themselves; an arrow key (a remote's) or a dot turns to the next.
	const dots = page.getByRole('group', { name: 'What is shown' }).getByRole('button');
	if (now.species.length) {
		await expect(dots.first()).toHaveAttribute('aria-pressed', 'true');
		await page.keyboard.press('ArrowRight');
		await expect(dots.nth(1)).toHaveAttribute('aria-pressed', 'true');
		// Each scene says what the others don't. (There were two more that showed the day's birds
		// again, as a list and as pictures: the same screen three times over.) The second is the day
		// so far: when the birds were heard, midnight to midnight, and the birds heard most.
		const named = ['The bird last heard', 'The day so far', 'Worth knowing'];
		for (let i = 0; i < (await dots.count()); i++) await expect(dots.nth(i)).toHaveAccessibleName(named[i]);
		const day = page.getByRole('region', { name: 'The day so far' });
		await expect(day.getByRole('heading', { level: 2 })).toHaveText(/^The day so far\s*· [\d,]+ detections?$/);
		await expect(day.locator('.day-bars .bar')).toHaveCount(48); // a half hour to a bar
		await expect(day.locator('.axis span')).toHaveText(['12 AM', '6 AM', 'Noon', '6 PM', '12 AM']);
		// (Every bar with something in it answers when pointed at: how many, and when.)
		await expect(day.locator('.day-bars .bar[data-tip]').first()).toHaveAttribute('data-tip', /^[\d,]+ detections?\n\d{1,2}:\d{2} [AP]M to \d{1,2}:\d{2} [AP]M$/);
		const most = [...now.species].sort((a: { events: number }, b: { events: number }) => b.events - a.events)[0];
		await expect(day.getByRole('heading', { level: 3 })).toHaveText('Heard most today');
		await expect(day.locator('.leaders li').first().locator('.count b')).toHaveText(new Intl.NumberFormat('en-US').format(most.events));
		await expect(page.getByRole('region', { name: /Today’s birds|Today in pictures/ })).toHaveCount(0);
		await page.waitForTimeout(800); // (a scene fades in: read it once it has)
		await fitsAndReads(page, 'on the display’s day so far');
		await page.keyboard.press('ArrowLeft');
		await expect(dots.first()).toHaveAttribute('aria-pressed', 'true');
		// The third: a few things worth knowing about the day, a card each, with what it is in a
		// word above it.
		if ((await dots.count()) > 2) {
			await dots.nth(2).click();
			const notes = page.getByRole('region', { name: 'Worth knowing' });
			await expect(notes.getByRole('heading', { level: 2 })).toContainText('Worth knowing');
			const cards = notes.getByRole('listitem');
			expect(await cards.count(), 'one to three things worth knowing').toBeGreaterThan(0);
			expect(await cards.count()).toBeLessThanOrEqual(3);
			for (const card of await cards.all()) {
				await expect(card.locator('.kicker')).not.toBeEmpty();
				await expect(card.getByRole('heading', { level: 3 })).not.toBeEmpty();
			}
			await page.waitForTimeout(800);
			await fitsAndReads(page, 'on the display’s things worth knowing');
		}
	}

	// Its buttons come when the screen is touched, and lead back into the app.
	await page.mouse.move(120, 140);
	await page.getByRole('link', { name: 'Leave the display' }).click();
	await expect(page).toHaveURL(/\/$/);
	await expect(page.getByRole('navigation').first()).toBeVisible();

	// A share link made for a wall display opens straight onto it, with no signing in.
	const made = await (
		await page.request.post('/api/v2/share-links', { data: { label: 'A test’s wall display', can_listen: false }, headers: { 'X-CSRF-Token': csrf } })
	).json();
	const wall = await browser.newContext({ baseURL: new URL(page.url()).origin, viewport: page.viewportSize() ?? undefined });
	const tv = await wall.newPage();
	await tv.goto(`${made.path}?to=display`);
	await expect(tv).toHaveURL(/\/display$/);
	await expect(tv.locator('.display .where')).toHaveText(station.name);
	await wall.close();
});

test('People & sharing: a new share link can be copied for a wall display', async ({ page }) => {
	await page.goto('/station/settings/people');
	await settled(page);
	const links = page.getByRole('region', { name: 'Share links' });
	await links.getByLabel('What it’s for').fill('A test’s wall display');
	await links.getByRole('button', { name: 'Make a link' }).click();
	await expect(links.getByRole('button', { name: 'Copy it for a wall display' })).toBeVisible();
	await expect(links.locator('.made code')).toHaveText(/\/share\//);
});

// A bird's name stands over the sound it was given for. A microphone is made up for the page: twenty
// seconds of silence with one second of whistling in it, and a detection whose three seconds hold
// that second. The picture is then read, pixel by pixel, for where the whistle was drawn. (The
// made-up microphone says its twenty seconds and then no more, so the picture stands still to be
// read: while sound arrives the tape moves as it comes and a mark follows at the next frame, and a
// reading taken between the two found the mark a quarter of a second behind its sound.)
test.describe('on a screen set to 125%', () => {
	// (The setting most Windows laptops come with. The tape once ran a fifth slow on it: a column
	// of the picture is a whole pixel of the screen, and the time in it was worked out from the
	// page's pixels, so a call was drawn seconds to the right of the name given for it.)
	test.use({ deviceScaleFactor: 1.25 });

	test('Live: a bird’s mark is drawn over the sound it was named for, and lays nothing over it', async ({ page }) => {
		const template = (await get(page, '/api/v2/events?limit=1&counted=true')).items[0];
		test.skip(!template, 'this station has heard nothing to borrow a detection from');
		await page.route('**/api/v2/live', (route) =>
			route.fulfill({ json: { available: true, reason: null, sources: [{ index: 0, name: 'A made-up microphone', rate: 48_000 }] } })
		);
		await page.addInitScript((event) => {
			const RATE = 48_000;
			const T0 = Date.now() - 20_000; // the sound begins twenty seconds ago
			const heard = { ...event, id: 987_654_321, start_utc_ms: T0 + 8000, end_utc_ms: T0 + 11_000 };
			const real = window.fetch.bind(window);
			window.fetch = (input: RequestInfo | URL, init?: RequestInit) => {
				const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
				if (url.includes('/api/v2/events?')) return Promise.resolve(Response.json({ items: [heard], next: null }));
				if (!url.includes('/api/v2/live/audio')) return real(input, init);
				// The whistle: three pitches at once, from nine seconds in to ten.
				const past = new Int16Array(20 * RATE);
				for (let i = 9 * RATE; i < 10 * RATE; i++) {
					const t = i / RATE;
					past[i] = 6000 * (Math.sin(2 * Math.PI * 3000 * t) + Math.sin(2 * Math.PI * 4200 * t) + Math.sin(2 * Math.PI * 5500 * t));
				}
				const body = new ReadableStream<Uint8Array>({
					start(controller) {
						controller.enqueue(new Uint8Array(past.buffer));
						init?.signal?.addEventListener('abort', () => controller.error(new DOMException('The page stopped listening', 'AbortError')));
					}
				});
				return Promise.resolve(
					new Response(body, { headers: { 'X-Sample-Rate': String(RATE), 'X-Start-Utc-Ms': String(T0), 'X-Preroll-Samples': String(past.length) } })
				);
			};
		}, template);
		await page.goto('/live');
		const zone = page.locator('.scope .zone');
		await expect(zone).toHaveCount(1, { timeout: 15_000 });
		await expect(page.locator('.scope .tag')).toHaveText(template.common_name);
		await page.waitForTimeout(700);
		// Where the whistle is in the picture, and where its mark is: read in the same moment.
		const seen = await page.evaluate(() => {
			const canvas = document.querySelector<HTMLCanvasElement>('.scope canvas')!;
			const box = canvas.getBoundingClientRect();
			const { data, width, height } = canvas.getContext('2d')!.getImageData(0, 0, canvas.width, canvas.height);
			const ground = [data[0], data[1], data[2]];
			let first = -1;
			let last = -1;
			for (let x = 0; x < width; x++) {
				let bright = 0;
				for (let y = 0; y < height; y++) {
					const o = (y * width + x) * 4;
					if (Math.abs(data[o] - ground[0]) + Math.abs(data[o + 1] - ground[1]) + Math.abs(data[o + 2] - ground[2]) > 150) bright++;
				}
				if (bright >= 3) {
					if (first < 0) first = x;
					last = x;
				}
			}
			const each = box.width / width;
			const mark = document.querySelector('.scope .zone')!;
			const at = mark.getBoundingClientRect();
			const axis = [...document.querySelectorAll('.axis span')].map((s) => s.textContent ?? '');
			return {
				sound: [box.left + first * each, box.left + (last + 1) * each],
				mark: [at.left, at.right],
				wide: box.width,
				seconds: Number(/^(\d+) seconds ago$/.exec(axis[0] ?? '')?.[1]),
				fill: getComputedStyle(mark).backgroundColor
			};
		});
		expect(seen.seconds, 'the picture says how many seconds it holds').toBeGreaterThanOrEqual(20);
		const second = seen.wide / seen.seconds; // one second of the picture, in the page's pixels
		// A second of whistling is a second long in the picture: the tape keeps the time its foot says.
		expect((seen.sound[1] - seen.sound[0]) / second, 'how long the whistle is drawn').toBeGreaterThan(0.9);
		expect((seen.sound[1] - seen.sound[0]) / second, 'how long the whistle is drawn').toBeLessThan(1.15);
		// The mark is over the whistle, a little wider than it, and far narrower than the three
		// seconds BirdNET heard it in: it shows where the call is.
		expect(seen.mark[0], 'the mark begins before the whistle').toBeLessThanOrEqual(seen.sound[0] + 1);
		expect(seen.mark[1], 'the mark ends after the whistle').toBeGreaterThanOrEqual(seen.sound[1] - 1);
		expect((seen.mark[1] - seen.mark[0]) / second, 'how wide the mark is, in seconds').toBeLessThan(1.7);
		// Nothing is laid over the sound: the mark is a rule along its top and a hairline down each side.
		expect(seen.fill, 'the mark has no tint').toBe('rgba(0, 0, 0, 0)');
	});

	// The picture used to move along by copying the whole of itself, once for every column of sound:
	// some four thousand times at once on going to full screen, where it is drawn again from the
	// half-minute that is kept. A laptop short of memory had its whole screen flash. It is laid out
	// from a tape kept off the page instead, once a frame at most.
	test('Live: the picture never copies itself to move along, and going to full screen lays it out a few times, not thousands', async ({ page }) => {
		await page.route('**/api/v2/live', (route) =>
			route.fulfill({ json: { available: true, reason: null, sources: [{ index: 0, name: 'A made-up microphone', rate: 48_000 }] } })
		);
		await page.addInitScript(() => {
			const RATE = 48_000;
			const T0 = Date.now() - 20_000;
			const real = window.fetch.bind(window);
			window.fetch = (input: RequestInfo | URL, init?: RequestInit) => {
				const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
				if (!url.includes('/api/v2/live/audio')) return real(input, init);
				// Twenty seconds: a whistle in every other one.
				const past = new Int16Array(20 * RATE);
				for (let i = 0; i < past.length; i++) if (Math.floor(i / RATE) % 2) past[i] = 6000 * Math.sin((2 * Math.PI * 3000 * i) / RATE);
				const body = new ReadableStream<Uint8Array>({
					start(controller) {
						controller.enqueue(new Uint8Array(past.buffer));
						init?.signal?.addEventListener('abort', () => controller.error(new DOMException('The page stopped listening', 'AbortError')));
					}
				});
				return Promise.resolve(
					new Response(body, { headers: { 'X-Sample-Rate': String(RATE), 'X-Start-Utc-Ms': String(T0), 'X-Preroll-Samples': String(past.length) } })
				);
			};
			// Every time one canvas is drawn onto another, counted: onto itself, or onto one on the page.
			const drawn = { self: 0, laid: 0 };
			(window as unknown as { drawn: typeof drawn }).drawn = drawn;
			const draw = CanvasRenderingContext2D.prototype.drawImage as (...args: unknown[]) => void;
			CanvasRenderingContext2D.prototype.drawImage = function (this: CanvasRenderingContext2D, ...args: unknown[]) {
				if (args[0] === this.canvas) drawn.self++;
				else if (args[0] instanceof HTMLCanvasElement && this.canvas.isConnected) drawn.laid++;
				return draw.apply(this, args);
			} as typeof CanvasRenderingContext2D.prototype.drawImage;
		});
		await page.goto('/live');
		const full = page.getByRole('button', { name: 'Full screen', exact: true });
		await expect(full).toBeVisible({ timeout: 15_000 });
		await page.waitForTimeout(700);
		const read = () =>
			page.evaluate(() => {
				const canvas = document.querySelector<HTMLCanvasElement>('.scope canvas')!;
				const { data } = canvas.getContext('2d')!.getImageData(0, 0, canvas.width, canvas.height);
				let bright = 0;
				for (let o = 0; o < data.length; o += 4) if (Math.abs(data[o] - data[0]) + Math.abs(data[o + 1] - data[1]) + Math.abs(data[o + 2] - data[2]) > 150) bright++;
				const drawn = (window as unknown as { drawn: { self: number; laid: number } }).drawn;
				const seen = { ...drawn, pixels: canvas.width * canvas.height, bright };
				drawn.self = drawn.laid = 0;
				return seen;
			});
		const small = await read();
		expect(small.self, 'the picture is never drawn onto itself').toBe(0);
		expect(small.bright, 'the whistles are in the picture').toBeGreaterThan(200);
		await full.click();
		await expect(page.getByRole('button', { name: 'Leave full screen' })).toBeVisible();
		await page.waitForTimeout(1200); // (it is drawn again from what is kept, at its new size)
		const big = await read();
		expect(big.self, 'nor on going to full screen').toBe(0);
		expect(big.laid, 'how many times the picture was laid out on going to full screen').toBeLessThan(20);
		expect(big.pixels, 'the picture is made of no more pixels than there is sound for').toBeLessThanOrEqual(2_300_000);
		expect(big.bright, 'the whistles are in the bigger picture').toBeGreaterThan(small.bright);
		await page.getByRole('button', { name: 'Leave full screen' }).click();
		await expect(full).toBeVisible();
	});
});

test('A share link opens again in a browser that has opened it before, and leaves someone with an account signed in', async ({ page, browser }) => {
	// A television switched on again, or the same message tapped twice: the browser was still signed in
	// by the link, and the station's answer read as though the link had stopped working.
	const made = await (
		await page.request.post('/api/v2/share-links', { data: { label: 'A test’s wall display', can_listen: false }, headers: { 'X-CSRF-Token': csrf } })
	).json();
	await page.goto('/more');
	const wall = await browser.newContext({ baseURL: new URL(page.url()).origin, viewport: page.viewportSize() ?? undefined });
	const tv = await wall.newPage();
	for (const time of ['first', 'second', 'third']) {
		await tv.goto(`${made.path}?to=display`);
		await expect(tv, `the ${time} time`).toHaveURL(/\/display$/);
		await expect(tv.locator('.display .clock')).toBeVisible();
	}
	await wall.close();

	// Whoever made it tries it in their own browser: they see the display, and are still themselves.
	await page.goto(`${made.path}?to=display`);
	await expect(page).toHaveURL(/\/display$/);
	expect((await get(page, '/api/v2/auth/me')).kind).toBe('user');
});

test('Live: the detection log, left open, misses nothing heard while the device slept, and doesn’t grow for ever', async ({ page }) => {
	const template = (await get(page, '/api/v2/events?limit=1')).items[0];
	test.skip(!template, 'this station has heard nothing to borrow a detection from');
	// A station that has heard `heard` detections, a second apart, asked for them a page at a time.
	let heard = 100;
	const start = template.start_utc_ms - 10_000_000;
	await page.route('**/api/v2/events?*', (route) => {
		const asked = new URL(route.request().url()).searchParams;
		const from = asked.has('before_id') ? Number(asked.get('before_id')) - 1 : heard;
		const limit = Number(asked.get('limit'));
		const items = Array.from({ length: Math.min(limit, from) }, (_, i) => ({ ...template, id: from - i, start_utc_ms: start + (from - i) * 1000 }));
		const more = from > limit;
		return route.fulfill({ json: { items, next_before_id: more ? from - limit + 1 : null, next_before_ms: more ? start + (from - limit + 1) * 1000 : null } });
	});
	await page.route('**/api/v2/stream', (route) => route.abort());
	await page.clock.install();
	const rows = page.locator('.row:not(.head) a.when');
	/** The detections on the page, the newest first. */
	const ids = () => rows.evaluateAll((all) => all.map((a) => Number(a.getAttribute('href')!.split('/').pop())));
	const upTo = (newest: number, n: number) => Array.from({ length: n }, (_, i) => newest - i);

	await page.goto('/live/log');
	await expect(rows).toHaveCount(60);
	// A few more are laid over what is there.
	heard = 130;
	await page.clock.fastForward(30_000);
	await expect.poll(ids).toEqual(upTo(130, 90));
	// A night asleep: more came than one page holds. What is shown has no hole in it, and the rest is a press away.
	heard = 400;
	await page.clock.fastForward(30_000);
	await expect.poll(async () => (await ids())[0]).toBe(400);
	const after = await ids();
	expect(after, 'nothing is missing between the newest and the oldest shown').toEqual(upTo(400, after.length));
	await page.getByRole('button', { name: 'Show earlier detections' }).click();
	await expect.poll(ids).toEqual(upTo(400, after.length + 60));

	// Days on end: the oldest lines go, and can still be asked for.
	for (let n = 0; n < 14; n++) {
		heard += 50;
		await page.clock.fastForward(30_000);
		await expect.poll(async () => (await ids())[0]).toBe(heard);
	}
	const kept = await ids();
	expect(kept.length, 'lines on the page').toBeLessThanOrEqual(600);
	expect(kept).toEqual(upTo(heard, kept.length));
	await page.getByRole('button', { name: 'Show earlier detections' }).click();
	await expect.poll(ids).toEqual(upTo(heard, kept.length + 60));
});

test('Display: the time is the station’s, on a television whose own clock is wrong', async ({ page }) => {
	const now = await get(page, '/api/v2/now');
	test.skip(!now.hero, 'nothing has been heard yet');
	const station = await get(page, '/api/v2/station');
	const at = now.generated_utc_ms - 15 * 60_000; // the bird last heard: a quarter of an hour ago
	await page.route('**/api/v2/now', (route) => route.fulfill({ json: { ...now, hero: { ...now.hero, start_utc_ms: at, end_utc_ms: at } } }));
	await page.clock.setFixedTime(now.generated_utc_ms - 20 * 60_000);
	await page.goto('/display');
	const shown = new Intl.DateTimeFormat('en-US', { timeZone: station.timezone, hour: 'numeric', minute: '2-digit' }).format(now.generated_utc_ms);
	await expect(page.locator('.display .clock')).toHaveText(shown);
	await expect(page.locator('.heard .when')).not.toHaveText('Singing now');
});
