import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';
import { parseNote, safeHref } from '../src/lib/note';
import { clearOfBars } from './bars';

// Today, the station's front page: what the station adds to it (a note, a picture, the weather
// now, what is left to set up) and what the day puts on it (its headline and stories, the latest
// bird, live activity, the day hour by hour, the birds heard). Whatever a test changes it puts back;
// the only camera here is an address on this machine that nothing answers at.

const DEMO = { name: process.env.WRENNIE_USER ?? 'demo', password: process.env.WRENNIE_PASSWORD ?? 'maple-lane' };
const NOWHERE = 'http://127.0.0.1:9';
// The smallest picture there is: one transparent pixel.
const PIXEL = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==', 'base64');

let csrf = '';
let settingsBefore: Record<string, unknown> = {};

const get = async (page: Page, path: string) => (await page.request.get(path)).json();

// The plain logic of a note: what it may hold, and what it may link to. Arithmetic, so it runs once.
test.describe('a note, in plain logic', () => {
	test.skip(({ isMobile, colorScheme }) => isMobile || colorScheme === 'dark', 'the same everywhere');

	test('links go to web pages and mail, and nowhere else', () => {
		expect(safeHref('https://example.org/list?x=1')).toBe('https://example.org/list?x=1');
		expect(safeHref(' http://wrennie.local:8390/birds ')).toBe('http://wrennie.local:8390/birds');
		expect(safeHref('mailto:keeper@example.org')).toBe('mailto:keeper@example.org');
		for (const bad of ['javascript:alert(1)', 'JaVaScRiPt:alert(1)', 'data:text/html,<script>', 'vbscript:x', '//example.org', '/birds', 'https://exa mple.org', 'https://example.org/"onmouseover="x'])
			expect(safeHref(bad), bad).toBeNull();
	});

	test('a note is paragraphs, lists, bold, italic and links: never markup', () => {
		const blocks = parseNote('Hello **there**, *you*.\nSecond line.\n\n- one\n- [two](https://example.org)\n\n<script>alert(1)</script> [x](javascript:run) see https://example.org/a.');
		expect(blocks.map((b) => b.type)).toEqual(['p', 'ul', 'p']);
		expect(blocks[0]).toEqual({
			type: 'p',
			lines: [
				[{ t: 'text', v: 'Hello ' }, { t: 'b', v: 'there' }, { t: 'text', v: ', ' }, { t: 'i', v: 'you' }, { t: 'text', v: '.' }],
				[{ t: 'text', v: 'Second line.' }]
			]
		});
		expect(blocks[1]).toEqual({ type: 'ul', items: [[{ t: 'text', v: 'one' }], [{ t: 'link', v: 'two', href: 'https://example.org' }]] });
		// What looks like markup stays text, a link to a script loses its link, and a bare address
		// becomes one (the full stop after it belongs to the sentence).
		expect(blocks[2]).toEqual({
			type: 'p',
			lines: [
				[
					{ t: 'text', v: '<script>alert(1)</script> x see ' },
					{ t: 'link', v: 'example.org/a', href: 'https://example.org/a' },
					{ t: 'text', v: '.' }
				]
			]
		});
		expect(parseNote('   \n\n  ')).toEqual([]);
	});
});

test.beforeEach(async ({ page }) => {
	const answer = await page.request.post('/api/v2/auth/login', { data: DEMO });
	expect(answer.ok(), 'signing in to the demo station').toBeTruthy();
	csrf = (await answer.json()).csrf;
	settingsBefore = await get(page, '/api/v2/settings');
});

test.afterEach(async ({ page }) => {
	await page.unrouteAll({ behavior: 'ignoreErrors' }); // (an answer still on its way as a test ends is no fault)
	// As it was: no picture of a test's, and the settings from before.
	const headers = { 'X-CSRF-Token': csrf };
	if ((settingsBefore.front_page as { picture: string }).picture !== 'upload') await page.request.delete('/api/v2/station/picture', { headers });
	const now = await get(page, '/api/v2/settings');
	if (now.revision !== settingsBefore.revision) {
		const { revision: _revision, applied_revision: _applied, ...settings } = settingsBefore;
		await page.request.put('/api/v2/settings', { data: { revision: now.revision, settings }, headers });
	}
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

test('a note and a photo: set in Settings, shown on Today', async ({ page }) => {
	await page.goto('/station/settings/station');
	await settled(page);

	// The note: as it will look, while it is typed; what isn't a link to a web page isn't a link.
	const note = page.getByRole('region', { name: 'A note on the Today page' });
	await note.locator('textarea').fill('The feeder is filled on **Sundays**.\n\n- Our list is on [the club’s page](https://example.org/list)\n- [Not this](javascript:run)');
	const preview = note.getByRole('group', { name: 'How the note will look' });
	await expect(preview.locator('strong')).toHaveText('Sundays');
	await expect(preview.getByRole('link')).toHaveCount(1);
	await expect(preview.getByRole('link', { name: 'the club’s page' })).toHaveAttribute('href', 'https://example.org/list');
	await expect(preview).toContainText('Not this');

	// A photo is kept as soon as it is chosen; its caption is saved with the rest.
	const picture = page.getByRole('region', { name: 'A picture on the Today page' });
	await picture.getByRole('group', { name: 'What picture to show' }).getByRole('button', { name: 'A photo' }).click();
	await picture.locator('input[type=file]').setInputFiles({ name: 'yard.png', mimeType: 'image/png', buffer: PIXEL });
	await expect(picture.getByRole('button', { name: 'Choose another photo' })).toBeVisible();
	expect((await get(page, '/api/v2/station')).picture.kind).toBe('upload');
	await picture.getByLabel(/Caption/).fill('The feeder by the maple');
	await fitsAndReads(page, 'on Settings → Station with a note and a photo');
	await page.getByRole('button', { name: 'Save changes' }).click();
	await expect.poll(async () => (await get(page, '/api/v2/station')).note).toContain('feeder is filled');

	// On Today the note stands under the headline, and the picture beside the day so far.
	await page.goto('/');
	await settled(page);
	const shown = page.getByRole('region', { name: 'A note from the station' });
	await expect(shown.locator('strong')).toHaveText('Sundays');
	const link = shown.getByRole('link', { name: 'the club’s page' });
	await expect(link).toHaveAttribute('target', '_blank');
	await expect(link).toHaveAttribute('rel', 'noopener noreferrer');
	await expect(shown.getByRole('link')).toHaveCount(1);
	const figure = page.locator('figure.picture');
	await expect(figure).toHaveCount(1);
	await expect(figure.locator('img')).toHaveAttribute('alt', 'The feeder by the maple');
	await expect(figure.locator('figcaption')).toHaveText('The feeder by the maple');
	const served = await page.request.get('/api/v2/station/picture');
	expect(served.headers()['content-type']).toBe('image/png');
	await fitsAndReads(page, 'on Today with a note and a picture');

	// Something that isn't a picture is refused, in plain words.
	await page.goto('/station/settings/station');
	await settled(page);
	await picture.locator('input[type=file]').setInputFiles({ name: 'page.png', mimeType: 'image/png', buffer: Buffer.from('<html><script>alert(1)</script>') });
	await expect(picture.locator('.probe')).toContainText('Wrennie can’t show that type of file');
	// Taken away again: Today has no picture.
	await picture.getByRole('button', { name: 'Remove it' }).click();
	await expect(picture.getByRole('button', { name: 'No picture' })).toHaveAttribute('aria-pressed', 'true');
	expect((await get(page, '/api/v2/station')).picture).toBeNull();
});

test('a camera: tried before it is saved, and its password never comes back', async ({ page }) => {
	await page.goto('/station/settings/station');
	await settled(page);
	const picture = page.getByRole('region', { name: 'A picture on the Today page' });
	await picture.getByRole('group', { name: 'What picture to show' }).getByRole('button', { name: 'A camera' }).click();
	await picture.getByLabel('The address of the camera’s still picture').fill(`${NOWHERE}/snapshot.jpg`);
	await picture.getByLabel(/User name/).fill('bird');
	await picture.getByLabel('Password').fill('seed-for-the-test');
	// Nothing answers at that address, and the station says so plainly.
	await picture.getByRole('button', { name: 'Try it' }).click();
	await expect(picture.locator('.probe')).toContainText(/Nothing answered at that address|couldn’t reach the camera/);

	await page.getByRole('button', { name: 'Save changes' }).click();
	await expect.poll(async () => (await get(page, '/api/v2/settings')).front_page.camera_password_set).toBe(true);
	const saved = await get(page, '/api/v2/settings');
	expect(saved.front_page.camera_username).toBe('bird');
	expect(JSON.stringify(saved)).not.toContain('seed-for-the-test');
	await expect(picture.getByLabel('Password')).toHaveAttribute('placeholder', 'Saved (type to change)');

	// On Today, a camera that isn't answering leaves a line, not a hole.
	await page.goto('/');
	await settled(page);
	await expect(page.getByText('The station’s camera isn’t responding right now.')).toBeVisible();
	await expect(page.locator('figure.picture')).toHaveCount(0);
	await fitsAndReads(page, 'on Today with a camera that isn’t answering');
});

test('Today: what is left to set up, the stories of the day, and the weather', async ({ page }) => {
	const [list, now, station] = await Promise.all([get(page, '/api/v2/setup/checklist'), get(page, '/api/v2/now'), get(page, '/api/v2/station')]);
	await page.goto('/');
	await settled(page);

	// The demo has a place and has heard birds: only the extras are left, said in one quiet line.
	expect(list.needed_left).toBe(0);
	// (A station with no alerts is shown one in the list's place: the test after this one.)
	if (list.phone_alerts) {
		await page.route('**/api/v2/setup/checklist', (route) => route.fulfill({ json: { ...list, phone_alerts: false } }));
		await page.reload();
		await settled(page);
	}
	if (list.show) {
		const card = page.getByRole('region', { name: 'Make the most of your station' });
		await expect(card).toContainText('Everything it needs is set up.');
		await expect(card.getByRole('listitem')).toHaveCount(0);
		await card.getByRole('button', { name: 'Show them' }).click();
		await expect(card.getByRole('listitem')).toHaveCount(list.items.length);
		const undone = list.items.find((i: { done: boolean }) => !i.done);
		await expect(card.getByRole('link', { name: undone.title })).toHaveAttribute('href', undone.href);
		await fitsAndReads(page, 'on Today with the checklist open');
		await card.getByRole('button', { name: 'Show less' }).click();
	}

	// The day's stories are in the bell, a click away from any page: Today has no "Worth a look"
	// of its own (it said the same things twice; its owner's word). What the headline
	// leads with is still said under it, once.
	await expect(page.getByRole('region', { name: 'Worth a look' })).toHaveCount(0);
	await expect(page.locator('li.look')).toHaveCount(0);
	await expect(page.locator('a.story.chip')).toHaveCount(0);
	await expect(page.getByRole('button', { name: 'What’s new' })).toBeVisible();

	// The weather this hour, after the date and the time.
	if (station.weather?.temp_c != null) await expect(page.locator('.today-top .when')).toContainText(/\d+°[CF]/);
});

// A station with no alerts set up is shown what one looks like on a phone, and the way to its steps.
// (The station's answer is made up here, so the test leaves nothing closed on the demo.)
test('Today: an alert as it looks on a phone, where none are set up yet', async ({ page, isMobile }) => {
	const [list, station] = await Promise.all([get(page, '/api/v2/setup/checklist'), get(page, '/api/v2/station')]);
	let asked = true;
	let closed = 0;
	await page.route('**/api/v2/setup/checklist', (route) => route.fulfill({ json: { ...list, needed_left: 0, show: true, put_away: false, phone_alerts: asked } }));
	await page.route('**/api/v2/setup/alerts/put-away', (route) => {
		closed++;
		asked = false;
		return route.fulfill({ json: { put_away: true } });
	});
	await page.route('**/api/v2/station', (route) => route.fulfill({ json: { ...station, note: null, picture: null } }));
	const card = page.getByRole('region', { name: 'Get an alert on your phone when a new bird visits' });
	const rest = page.getByRole('region', { name: 'Make the most of your station' });

	await page.goto('/');
	await settled(page);
	await expect(card).toBeVisible();
	await expect(rest).toHaveCount(0); // one card at a time
	await expect(card.getByRole('img')).toHaveAccessibleName('An example of an alert: Fox Sparrow is new here');
	await expect(card).toContainText(`Heard at ${station.name} at`);
	await fitsAndReads(page, 'on Today with the card about alerts');
	if (!isMobile) {
		// One line, so the latest bird keeps its place in the first screenful.
		await page.setViewportSize({ width: 1532, height: 734 });
		expect((await card.boundingBox())!.height, 'the card is one line').toBeLessThan(110);
	}

	// A name as long as a station's can be is cut short in the alert, as a phone does it.
	const long = 'The old orchard behind the red barn on Maple Lane, north side';
	await page.route('**/api/v2/station', (route) => route.fulfill({ json: { ...station, name: long, note: null, picture: null } }));
	await page.reload();
	await settled(page);
	await expect(card).toContainText(long);
	await fitsAndReads(page, 'on Today with a long name in the alert');

	// "Not now": gone at once, with nothing else asking in its place, and gone the next time too.
	await card.getByRole('button', { name: 'Not now' }).click();
	await expect(card).toHaveCount(0);
	await expect(rest).toHaveCount(0);
	expect(closed).toBe(1);
	await page.reload();
	await settled(page);
	await expect(rest).toBeVisible();
	await expect(card).toHaveCount(0);

	// "Set it up" opens the phone's own steps, once: a reload opens the page as it is.
	asked = true;
	const codes: string[] = [];
	await page.route('**/api/v2/notify/targets', async (route) => {
		const real = await (await route.fetch()).json();
		return route.fulfill({ json: { ...real, items: [], devices: 0, available: { ...real.available, phone: true } } });
	});
	await page.route('**/api/v2/notify/phone', (route) => {
		codes.push(`abcdefghijkmnpq${codes.length + 2}`);
		return route.fulfill({ json: { code: codes.at(-1), key: 'B'.repeat(87), home: 'http://192.168.1.20:8390' } });
	});
	await page.route('**/api/v2/notify/phone/*', (route) => route.fulfill({ json: { state: 'waiting', message: null, target_id: null } }));
	await page.goto('/');
	await settled(page);
	await card.getByRole('link', { name: 'Set it up' }).click();
	await expect(page.getByRole('heading', { level: 2, name: 'Alerts on your phone' })).toBeInViewport();
	await expect(page).toHaveURL(/\/station\/settings\/notifications$/);
	expect(codes).toHaveLength(1);
	await page.reload();
	await expect(page.getByRole('heading', { level: 2, name: 'Where should alerts go?' })).toBeVisible();
	expect(codes).toHaveLength(1);
	// The address works by itself too, as a link someone was given would.
	await page.goto('/station/settings/notifications?add=phone');
	await expect(page.getByRole('heading', { level: 2, name: 'Alerts on your phone' })).toBeInViewport();
	await expect(page).toHaveURL(/\/station\/settings\/notifications$/);
	expect(codes).toHaveLength(2);
	// Back from the steps leads to the choices, not to the steps again.
	await page.getByRole('button', { name: 'All choices' }).click();
	await expect(page.getByRole('heading', { level: 2, name: 'Where should alerts go?' })).toBeVisible();
	expect(codes).toHaveLength(2);
});

// What the page opens with is whole in the first screenful: the headline, the latest bird and live
// activity beside it. (The side panel this test used to measure is gone: its parts are in the page.)
test('Today: the headline, the latest bird and live activity are in view on opening, whatever the window’s height', async ({ page, isMobile }) => {
	test.skip(isMobile, 'on a phone the page is one column, read by scrolling');
	const [list, station] = await Promise.all([get(page, '/api/v2/setup/checklist'), get(page, '/api/v2/station')]);
	// (A station with nothing left to set up and no note of its own: the page as it is on most days.)
	await page.route('**/api/v2/setup/checklist', (route) => route.fulfill({ json: { ...list, show: false, phone_alerts: false } }));
	await page.route('**/api/v2/station', (route) => route.fulfill({ json: { ...station, note: null, picture: null } }));
	for (const [width, height] of [
		[1532, 736],
		[1440, 900],
		[1366, 657],
		[1280, 650]
	]) {
		await page.setViewportSize({ width, height });
		await page.goto('/');
		await settled(page);
		await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
		const seen = await page.evaluate(() => {
			const row = document.querySelector('.first-row')!.getBoundingClientRect();
			return { top: document.querySelector('h1')!.getBoundingClientRect().top, bottom: row.bottom, window: innerHeight };
		});
		expect(seen.top, `the headline in a window of ${width} by ${height}`).toBeGreaterThanOrEqual(0);
		expect(seen.bottom, `the latest bird and live activity in a window of ${width} by ${height}`).toBeLessThanOrEqual(seen.window);
	}
});

// Live activity: the day's latest visits beside the latest bird, a line each however often the bird
// called, the one still under way marked "now". The visits are made up here (from the station's own
// birds), and the station is said to be listening, so the feed is checked whatever the demo is doing.
test('Today: live activity, the day’s latest visits a line each, and the way to the live view', async ({ page, isMobile }) => {
	const now = await get(page, '/api/v2/now');
	const known: { species_id: number; sci_name: string; common_name: string }[] = (await get(page, '/api/v2/species')).items.slice(0, 9);
	test.skip(known.length < 4, 'the station has hardly heard a bird at all');
	const at: number = now.generated_utc_ms;
	const visits = known.map((bird, i) => ({
		species_id: bird.species_id,
		sci_name: bird.sci_name,
		common_name: bird.common_name,
		start_utc_ms: at - (i * 17 + 3) * 60_000,
		end_utc_ms: at - (i * 17 + 1) * 60_000, // the newest was heard a minute ago: still under way
		events: i + 1,
		max_conf: 0.95,
		confidence_word: 'Almost certain',
		best_event_id: 0
	}));
	await page.route('**/api/v2/now', (route) => route.fulfill({ json: { ...now, activity: { gap_ms: 5 * 60_000, visits } } }));
	await page.route('**/api/v2/health', async (route) => {
		const real = await route.fetch();
		await route.fulfill({ response: real, json: { ...(await real.json()), status: 'ok' } });
	});
	await page.goto('/');
	await settled(page);

	const feed = page.getByRole('region', { name: 'Live activity' });
	const lines = feed.getByRole('listitem');
	// Five lines beside the latest bird; three on a phone, where the page goes on below.
	await expect(lines).toHaveCount(Math.min(isMobile ? 3 : 5, visits.length));
	await expect(lines.first().getByRole('link')).toHaveAttribute('href', `/birds/${visits[0].species_id}`);
	await expect(lines.first()).toContainText(visits[0].common_name);
	await expect(lines.first().locator('.feed-when')).toHaveText('now');
	await expect(lines.first()).not.toContainText('×'); // heard once: nothing to count
	await expect(lines.nth(1)).toContainText(visits[1].common_name);
	await expect(lines.nth(1).locator('.feed-when')).toHaveText(/^\d{1,2}:\d{2}/);
	await expect(lines.nth(1)).toContainText('×2');
	await expect(lines.nth(1)).toContainText('2 detections'); // said in full to a screen reader
	// The page has one way to Live, a quiet link where the feed is. ("Listen live" belongs to the
	// bar along the top, on every page.)
	await expect(feed.getByRole('link', { name: 'Open the live view' })).toHaveAttribute('href', '/live');
	await expect(page.getByRole('main').getByText('Listen live')).toHaveCount(0);
	await fitsAndReads(page, 'on Today with its feed of live activity');

	if (!isMobile) {
		// A shorter window: a line fewer, so that the card still ends where the latest bird's does.
		await page.setViewportSize({ width: 1366, height: 657 });
		await expect(lines).toHaveCount(Math.min(4, visits.length));
		// On every other page it stands in the menu down the side, and Live is one of them (it was
		// left off there, and its owner looked for it: Live's own list is only what has just counted).
		await page.setViewportSize({ width: 1366, height: 800 });
		await page.goto('/live');
		await settled(page);
		const beside = page.getByRole('region', { name: 'Live activity' });
		await expect(beside).toHaveCount(1);
		await expect(beside.getByRole('listitem').first()).toContainText(visits[0].common_name);
		await expect(beside.getByRole('listitem').first().getByRole('link')).toHaveAttribute('href', `/birds/${visits[0].species_id}`);
		// Heard more than once in its visit, a bird's line says how often, after "Now" or the time
		// ("Now ×3", "2:12 PM ×5"); heard once, it says nothing more.
		const inMenu = beside.getByRole('listitem');
		for (let i = 0; i < Math.min(await inMenu.count(), visits.length); i++) {
			const often = inMenu.nth(i).locator('.heard-line .heard-count');
			if (visits[i].events > 1) await expect(often).toHaveText(`×${visits[i].events}, ${visits[i].events} detections`);
			else await expect(often).toHaveCount(0);
		}
	}
});

// The day as one chart, from one midnight to the next. What was heard is made up here, and so is
// the time of day, so its figures are known; when the day began and the sun's times are the
// station's own.
test('Today: the day hour by hour, midnight to midnight, read by pointing at it or with the arrow keys', async ({ page, isMobile }) => {
	const now = await get(page, '/api/v2/now');
	test.skip(!now.day, 'this station’s engine is older than the chart');
	// Mid-afternoon, with three stretches that have something in them, far enough apart to stay
	// three where a phone draws half hours: the quarter hour it is now, and two earlier ones.
	const NOW = 62;
	const counts = Array.from({ length: now.day.counts.length }, (_, i) => (i === NOW ? 3 : i === 40 ? 7 : i === 10 ? 1 : 0));
	const generated_utc_ms = now.day.start_utc_ms + (NOW + 0.5) * now.day.bin_ms;
	await page.route('**/api/v2/now', (route) => route.fulfill({ json: { ...now, generated_utc_ms, day: { ...now.day, counts } } }));
	await page.goto('/');
	await settled(page);

	// The day's totals stand over the chart, once: today's, or yesterday's before today's first bird.
	const ofYesterday = now.today.species === 0 && now.yesterday.species > 0;
	const sofar = page.getByRole('region', { name: ofYesterday ? 'Yesterday' : 'The day so far', exact: true });
	await expect(sofar.getByRole('heading', { name: 'Hour by hour' })).toBeVisible();
	await expect(sofar.getByText('The last 24 hours')).toHaveCount(0);
	const day = ofYesterday ? now.yesterday : now.today;
	if (day.species > 0) {
		await expect(sofar.locator('.figures')).toContainText('Species');
		await expect(sofar.locator('.figures')).toContainText(`in ${new Intl.NumberFormat('en-US').format(day.visits)} visit`);
	}

	const chart = sofar.locator('figure.day-chart');
	await expect(chart.locator('figcaption')).toContainText(isMobile ? 'Detections each half hour, midnight to midnight' : 'Detections each quarter hour, midnight to midnight');
	// The whole day is there, the hours still to come as well: it runs from midnight to midnight,
	// with a line where now is.
	await expect(chart.locator('.axis span')).toHaveText(['Midnight', '6 AM', 'Noon', '6 PM', 'Midnight']);
	await expect(chart.locator('.bars > span')).toHaveCount(isMobile ? counts.length / 2 : counts.length);
	await expect(chart.locator('.now')).toHaveText('Now');
	// (The nights are shaded where the station knows the sun's times.)
	if (now.day.sun && now.day.sun.sunrise_utc_ms !== null && now.day.sun.sunset_utc_ms !== null) await expect(chart.locator('figcaption')).toContainText('Night');
	// The same figures as a table, for a screen reader: a line for each stretch with something in it.
	const lines = chart.locator('table tbody tr');
	await expect(lines).toHaveCount(3);
	await expect(lines.last().locator('td')).toHaveText('3');
	await expect(lines.nth(1).locator('td')).toHaveText('7');

	// Stepped along with the arrow keys, each stretch says its time and its count; it starts from
	// now, and what is still to come says so.
	const plot = chart.getByRole('slider', { name: 'Choose a time of day' });
	await plot.focus();
	await expect(plot).toHaveAttribute('aria-valuetext', /: 3 detections$/);
	await expect(chart.locator('.tip')).toContainText('3 detections');
	await page.keyboard.press('ArrowLeft');
	await expect(plot).toHaveAttribute('aria-valuetext', /: Nothing heard$/);
	await page.keyboard.press('End');
	await expect(plot).toHaveAttribute('aria-valuetext', /to midnight: Still to come$/);
	await page.keyboard.press('Home');
	await expect(plot).toHaveAttribute('aria-valuetext', /^12:00 AM to .*: Nothing heard$/);
	if (!isMobile) {
		// Pointing at it says the same, and stops saying it when the pointer leaves.
		await plot.evaluate((el: HTMLElement) => el.blur());
		await expect(chart.locator('.tip')).toHaveCount(0);
		await plot.scrollIntoViewIfNeeded();
		const box = (await plot.boundingBox())!;
		await page.mouse.move(box.x + (box.width * (NOW + 0.5)) / counts.length, box.y + box.height / 2);
		await expect(chart.locator('.tip')).toContainText('3 detections');
		await page.mouse.move(0, 0);
		await expect(chart.locator('.tip')).toHaveCount(0);
	}
	await fitsAndReads(page, 'on Today with the chart of the day');
});

test('Today: today’s birds as a list or as a heatmap, and one of them found by name', async ({ page, isMobile }) => {
	type Heard = { species_id: number; common_name: string; sci_name: string; events: number; hours: number[]; clip_event_id?: number | null };
	const now = await get(page, '/api/v2/now');
	let birds: Heard[] = now.species;
	if (birds.length < 2) {
		// In the small hours the day has hardly begun. The page is then shown a day made up from the
		// station's own birds, so that what it does with a day is checked whatever the clock says.
		const known: Heard[] = (await get(page, '/api/v2/species')).items.slice(0, 5);
		test.skip(known.length < 2, 'the station has hardly heard a bird at all');
		const made = known.map((bird, i) => {
			const hours = Array.from({ length: 24 }, (_, h) => (h >= 5 && h <= 9 ? ((i + 2) * (h - 3)) % 11 : h === 13 + i ? 1 : 0));
			return {
				species_id: bird.species_id,
				sci_name: bird.sci_name,
				common_name: bird.common_name,
				events: hours.reduce((a, n) => a + n, 0),
				visits: hours.filter(Boolean).length,
				first_utc_ms: now.generated_utc_ms - 6 * 3_600_000,
				last_utc_ms: now.generated_utc_ms - (i + 1) * 600_000,
				last_event_id: 0,
				max_conf: 0.9,
				confidence_word: 'Very likely',
				hours,
				badge: null
			};
		});
		birds = made;
		const today = { ...now.today, species: made.length, events: made.reduce((a, m) => a + m.events, 0), visits: made.reduce((a, m) => a + m.visits, 0) };
		await page.route('**/api/v2/now', (route) => route.fulfill({ json: { ...now, species: made, today } }));
	}
	const count = (n: number) => new Intl.NumberFormat('en-US').format(n);
	await page.goto('/');
	await settled(page);
	const heard = page.getByRole('region', { name: 'Heard today' });
	const views = heard.getByRole('group', { name: 'Show the birds as' });
	await expect(views.getByRole('button', { name: 'List' })).toHaveAttribute('aria-pressed', 'true');

	// The list: a bird whose latest recording of the day was kept has a button to play it. Nothing
	// plays until it is pressed, and pressing it plays the recording where you are (the line itself
	// is the way to the bird).
	const play = heard.getByRole('button', { name: /^Play .+ from \d/ });
	if (birds.some((b) => b.clip_event_id) && (await play.count())) {
		const player = page.getByRole('region', { name: 'Player' });
		await expect(player).toHaveCount(0);
		await play.first().click();
		await expect(player).toBeVisible();
		await expect(page).toHaveURL(/\/$/);
		await page.reload(); // (the player is put away with the page)
		await settled(page);
	}

	// The heatmap: a row for each bird, a column for each hour of the day, the day's count at the end.
	await views.getByRole('button', { name: 'Heatmap' }).click();
	const grid = heard.getByRole('table');
	await expect(grid.locator('tbody tr')).toHaveCount(Math.min(birds.length, 24));
	await expect(grid.locator('thead th')).toHaveCount(26);
	const bird = birds.reduce((a, b) => (b.events > a.events ? b : a));
	const row = grid.locator('tbody tr', { has: page.locator(`a[href="/birds/${bird.species_id}"]`) });
	// Every square says its number (to a screen reader too, where a narrow screen has no room to write it).
	expect(await row.locator('td:not(.total-col)').evaluateAll((cells) => cells.map((c) => Number(c.textContent?.trim() || 0)))).toEqual(bird.hours);
	await expect(row.locator('td.total-col')).toHaveText(count(bird.events));
	if (!isMobile) {
		// Pointing at a square says it in words.
		const busiest = bird.hours.indexOf(Math.max(...bird.hours));
		await row.locator('td').nth(busiest).hover();
		await expect(heard.locator('.tip')).toContainText(`${count(bird.hours[busiest])} detection`);
		await expect(heard.locator('.tip')).toContainText(bird.common_name);
		await page.mouse.move(0, 0);
	}
	await fitsAndReads(page, 'on Today with the heatmap');

	// Find a bird: only the rows whose name holds what was typed, in either view.
	const word = bird.common_name.split(' ').pop()!.toLowerCase();
	const matching = birds.filter((b) => `${b.common_name} ${b.sci_name}`.toLowerCase().includes(word)).length;
	const find = heard.getByLabel('Find a bird in this day');
	await find.fill(word);
	await expect(grid.locator('tbody tr')).toHaveCount(matching);
	await expect(heard.locator('.find-count')).toHaveText(`${matching} of ${birds.length} birds`);
	await find.fill('no such bird anywhere');
	await expect(heard.getByText('No bird heard today matches')).toBeVisible();
	await heard.getByRole('button', { name: 'Show them all' }).click();
	await expect(grid.locator('tbody tr')).toHaveCount(Math.min(birds.length, 24));

	// The view chosen is this device's own, and still chosen when the page is opened again.
	await page.reload();
	await settled(page);
	await expect(views.getByRole('button', { name: 'Heatmap' })).toHaveAttribute('aria-pressed', 'true');
	await expect(heard.getByRole('table')).toBeVisible();
	await views.getByRole('button', { name: 'List' }).click();
	await expect(heard.getByRole('table')).toHaveCount(0);
	await find.fill(word);
	await expect(heard.locator('.find-count')).toHaveText(`${matching} of ${birds.length} birds`);
});

test('Today: Heard today keeps its order while the station listens: by how much each bird was heard, or by name', async ({ page, isMobile }) => {
	const now = await get(page, '/api/v2/now');
	const known: { species_id: number; sci_name: string; common_name: string }[] = (await get(page, '/api/v2/species')).items.slice(0, 5);
	test.skip(known.length < 5, 'the station has hardly heard a bird at all');
	// A day made up from the station's own birds, in which who came most often is not who called most,
	// and neither is who was heard last.
	const amounts = [
		{ visits: 2, events: 40 },
		{ visits: 9, events: 12 },
		{ visits: 5, events: 30 },
		{ visits: 9, events: 20 },
		{ visits: 5, events: 30 }
	];
	// The day, a quarter hour at a time, midnight to midnight: each bird heard in a stretch of its own.
	test.skip(!now.day, 'this station’s engine is older than the day’s chart');
	const QUARTERS: number = now.day.counts.length;
	const made = known.map((bird, i) => ({
		species_id: bird.species_id,
		sci_name: bird.sci_name,
		common_name: bird.common_name,
		...amounts[i],
		first_utc_ms: now.generated_utc_ms - 6 * 3_600_000,
		last_utc_ms: now.generated_utc_ms - (i + 1) * 600_000,
		last_event_id: 0,
		max_conf: 0.9,
		confidence_word: 'Very likely',
		hours: Array.from({ length: 24 }, (_, h) => (h === 6 + i ? amounts[i].events : 0)),
		quarters: Array.from({ length: QUARTERS }, (_, q) => (q === 60 + 4 * i ? amounts[i].events : 0)),
		clip_event_id: null,
		clip_utc_ms: null,
		badge: null
	}));
	const today = { ...now.today, species: made.length, events: made.reduce((a, m) => a + m.events, 0), visits: made.reduce((a, m) => a + m.visits, 0) };
	const day = { ...now.day, counts: Array.from({ length: QUARTERS }, (_, q) => made.reduce((a, m) => a + m.quarters[q], 0)) };
	// (The station sends them with the bird heard last first.)
	let sent = made;
	// (Told as late in the day, whenever this runs: a stretch of the day the station's clock hasn't
	// reached is "Still to come" whatever was heard in it, and these birds were heard at 3 PM and after.)
	const late = now.day.end_utc_ms - 30 * 60_000;
	await page.route('**/api/v2/now', (route) => route.fulfill({ json: { ...now, generated_utc_ms: late, species: sent, today, day } }));
	type Made = (typeof made)[number];
	const names = (list: Made[]) => list.map((m) => m.common_name);
	const byName = (a: Made, b: Made) => a.common_name.localeCompare(b.common_name);
	// "Most active" is the most detections; birds level there (two of these are) keep to the alphabet.
	// It is not the order they came in, nor that of their visits.
	const byCalls = [...made].sort((a, b) => b.events - a.events || byName(a, b));
	expect(names(byCalls)).not.toEqual(names(made));
	expect(names(byCalls)).not.toEqual(names([...made].sort((a, b) => b.visits - a.visits || byName(a, b))));

	await page.goto('/');
	await settled(page);
	const heard = page.getByRole('region', { name: 'Heard today' });
	const sorts = heard.getByRole('group', { name: 'Sort birds' });
	// Two orders, neither of them "the last heard first": that one moves under the reader's eyes.
	await expect(sorts.getByRole('button')).toHaveText(['Most active', 'A–Z']);
	await expect(sorts.getByRole('button', { name: 'Most active' })).toHaveAttribute('aria-pressed', 'true');
	// The order and the view share a line, the view at its end (stood one over the other, the two
	// never lined up: they are not the same width).
	const order = (await sorts.boundingBox())!;
	const views = (await heard.getByRole('group', { name: 'Show the birds as' }).boundingBox())!;
	expect(Math.abs(order.y - views.y), 'the order and the view share a line').toBeLessThanOrEqual(1);
	expect(views.x, 'the view comes after the order').toBeGreaterThan(order.x + order.width - 1);
	const listed = heard.locator('.bird-rows .bird-link .bird-name');
	// The list: the bird detected most comes first.
	await expect(listed).toHaveText(names(byCalls));

	// A bird's line says how many times it was detected and, in words beside that number, in how many
	// visits (two bare numbers side by side would say nothing about which is which); then when it
	// was last heard and how sure the station was. (On a phone there are no columns: when and how
	// much are said in words under the name.)
	const top = byCalls[0];
	const line = heard.locator('.bird-rows .bird-link').first();
	await expect(line).toContainText(top.common_name);
	if (isMobile) {
		await expect(line.locator('.phone-line')).toContainText(`${top.events} detections`);
	} else {
		// The headings, in plain words and none of them in capitals.
		const head = heard.locator('.birds-head');
		// (Over the small charts the heading is their scale: they run from midnight to midnight.)
		await expect(head.locator('> span')).toHaveText(['Bird', /^12 AM\s*Noon\s*12 AM$/, 'Detections', 'Last heard', 'How sure']);
		// A bird's small chart has the room to be read (it used to be a sliver at the end of an
		// empty column), and pointing at one of its bars says how many and when.
		const spark = line.locator('.col-day .spark');
		expect((await spark.boundingBox())!.width, 'the small chart has room').toBeGreaterThanOrEqual(150);
		await spark.locator('> span').nth(30).hover();
		await expect(page.locator('.bar-tip')).toContainText(`${top.events} detections`);
		await expect(page.locator('.bar-tip')).toContainText('3:00 PM to 3:30 PM');
		await page.mouse.move(0, 0);
		await expect(page.locator('.bar-tip')).toBeHidden();
		expect(await head.evaluate((el) => getComputedStyle(el).textTransform)).toBe('none');
		await expect(line.locator('.col-dets .count')).toHaveText(new RegExp(`^${top.events}\\b`));
		await expect(line.locator('.col-dets .in-visits')).toContainText(`in ${top.visits} visits`);
		// Every column starts where its heading does, and no heading runs into the next: in the
		// project's window, and in two narrower ones.
		const measured = () =>
			head.evaluate((row) => {
				const letters = (el: Element | ChildNode) => {
					const range = document.createRange();
					range.selectNodeContents(el);
					return range.getBoundingClientRect();
				};
				const first = row.parentElement!.querySelector('.bird-link')!;
				const starts: Record<string, number> = {};
				const words: DOMRect[] = [];
				for (const column of ['col-day', 'col-dets', 'col-last', 'col-sure']) {
					const word = letters(row.querySelector(`.${column}`)!);
					words.push(word);
					starts[column] = Math.round(first.querySelector(`.${column}`)!.getBoundingClientRect().left - word.left);
				}
				return {
					starts,
					apart: words.slice(1).map((word, i) => Math.round(word.left - words[i].right)),
					oneLine: words.every((word) => word.height < 20)
				};
			});
		const window = page.viewportSize()!;
		for (const width of [window.width, 1366, 1280]) {
			await page.setViewportSize({ width, height: window.height });
			const at = await measured();
			for (const [column, off] of Object.entries(at.starts)) expect(Math.abs(off), `the ${column} column starts under its heading (window ${width} wide)`).toBeLessThanOrEqual(1);
			for (const gap of at.apart) expect(gap, `the headings keep clear of each other (window ${width} wide)`).toBeGreaterThanOrEqual(10);
			expect(at.oneLine, `each heading keeps to one line (window ${width} wide)`).toBe(true);
		}
		await page.setViewportSize(window);
	}
	// (The numbers are named for a screen reader, which reads the line as one link.)
	await expect(line).toHaveAccessibleName(new RegExp(isMobile ? `${top.events} detections` : `${top.events} detections\\s*in ${top.visits} visits\\s*, last heard`));

	// Another bird is heard last: nothing changes places.
	sent = [...made].reverse();
	await page.reload();
	await settled(page);
	await expect(listed).toHaveText(names(byCalls));

	// The heatmap ends each row with the day's detections, and is in the same order.
	await heard.getByRole('group', { name: 'Show the birds as' }).getByRole('button', { name: 'Heatmap' }).click();
	await expect(heard.getByRole('table').locator('tbody tr .nm')).toHaveText(names(byCalls));
	await sorts.getByRole('button', { name: 'A–Z' }).click();
	await expect(heard.getByRole('table').locator('tbody tr .nm')).toHaveText(names([...made].sort(byName)));
	await heard.getByRole('group', { name: 'Show the birds as' }).getByRole('button', { name: 'List' }).click();
	await expect(listed).toHaveText(names([...made].sort(byName)));
});

test('Today: what Review asks is the number beside Review, and Today has no card for it', async ({ page }) => {
	const now = await get(page, '/api/v2/now');
	// How many birds Review asks about is made up here.
	let birds = 0;
	await page.route('**/api/v2/now', (route) => route.fulfill({ json: { ...now, stories: [], review_count: birds } }));
	await page.route('**/api/v2/review/queue*', async (route) => {
		const response = await route.fetch();
		await route.fulfill({ response, json: { ...(await response.json()), items: [], total: birds, others: [] } });
	});
	const open = async () => {
		await page.goto('/');
		await settled(page);
		await expect(page.getByRole('region', { name: 'Heard today' })).toBeVisible();
	};
	// Whatever waits, Today says nothing of it in the page: that was "Worth a look", which said
	// again what the bell and the number beside Review already say.
	const nothingOfReview = async () => {
		await expect(page.getByRole('region', { name: 'Worth a look' })).toHaveCount(0);
		await expect(page.getByRole('main').getByText(/caught up|Needs your ear|to check|quick checks?|spot checks?|ready to look through/i)).toHaveCount(0);
	};
	const beside = async () => (await page.locator('.badge').allInnerTexts()).find(Boolean) ?? '';

	// Nothing asked, as on most days: no number beside Review either.
	await open();
	await nothingOfReview();
	await expect(page.locator('.badge')).toHaveCount(0);

	// Birds to check: their number. (Spot checks, and birds with nothing to play, aren't in it:
	// the station leaves them out of the count it sends.)
	birds = 3;
	await open();
	await expect.poll(beside).toBe('3');
	await nothingOfReview();
	await fitsAndReads(page, 'on Today with Review waiting');
});

test('Today: the headline is the day’s news without a bird’s name, and the birds stand on pills under it', async ({ page }) => {
	// The day's news is made up here (from the station's own birds), so the wording is checked
	// whatever has or hasn't happened at the demo today.
	const now = await get(page, '/api/v2/now');
	const known: { species_id: number; sci_name: string; common_name: string }[] = (await get(page, '/api/v2/species')).items;
	test.skip(known.length < 6, 'the station has hardly heard a bird at all');
	type Bird = (typeof known)[number];
	const item = (kind: string, bird: Bird, i = 0) => ({ kind, species_id: bird.species_id, sci_name: bird.sci_name, common_name: bird.common_name, utc_ms: now.generated_utc_ms - 60_000 + i });
	let news: ReturnType<typeof item>[] = [];
	await page.route('**/api/v2/now', (route) => route.fulfill({ json: { ...now, stories: [], news } }));
	const headline = page.getByRole('heading', { level: 1 });
	const under = page.locator('.today-top .lede');
	const pills = page.getByRole('list', { name: 'Today’s news' }).getByRole('listitem');
	const heard = now.today.species > 0;
	const [first, second] = known;

	// One piece of news. The big line says what happened and never which bird: the bird in the big
	// picture under it is the one singing now. The bird is on a pill, which opens it.
	for (const [kind, said, label] of [
		['first_ever', 'A new bird today.', 'New bird'],
		['rare', 'A rare visitor today.', 'Rare visitor'],
		['unusual_here', 'An unusual bird today.', 'Unusual for here']
	] as const) {
		news = [item(kind, first)];
		await page.goto('/');
		await expect(headline, `when the news is ${kind}`).toHaveText(said);
		await expect(headline).not.toContainText(first.common_name);
		if (heard) {
			await expect(pills).toHaveText([`${label} ${first.common_name}`]);
			await expect(pills.getByRole('link')).toHaveAttribute('href', `/birds/${first.species_id}`);
			// No sentence stands between the headline and its pills.
			await expect(under).toHaveCount(0);
		}
	}
	// It is the page's one headline, in the serif the app keeps for what it has to say.
	await expect(page.getByRole('heading', { level: 1 })).toHaveCount(1);
	await expect(headline).toHaveClass(/headline/);
	// The biggest news leads, whatever order it came in: a new bird before a rare visitor, and a
	// rare visitor before one that is unusual for here. Every bird has its pill, the biggest news first.
	news = [item('rare', second), item('first_ever', first)];
	await page.goto('/');
	await expect(headline).toHaveText('A new bird today.');
	if (heard) await expect(pills).toHaveText([`New bird ${first.common_name}`, `Rare visitor ${second.common_name}`]);
	news = [item('unusual_here', second), item('rare', first)];
	await page.goto('/');
	await expect(headline).toHaveText('A rare visitor today.');
	if (heard) await expect(pills).toHaveText([`Rare visitor ${first.common_name}`, `Unusual for here ${second.common_name}`]);
	// Those three are all the news there is. A bird's first song of the year is not news, nor is a
	// bird that is back after a while away: an answer that still names one (kept from before
	// they were dropped) shows nothing of it, and the headline is how the day is going.
	for (const dropped of ['first_of_year', 'back_after']) {
		news = [item(dropped, first)];
		await page.goto('/');
		await expect(headline, `when all there is is ${dropped}`).not.toHaveText('');
		await expect(headline).not.toContainText(/year|back|undefined/);
		await expect(pills).toHaveCount(0);
	}
	// Several of a kind are counted, however many: the first few have pills, and the rest are a press away.
	news = [item('first_ever', first), item('first_ever', second, 1)];
	await page.goto('/');
	await expect(headline).toHaveText('Two new birds today.');
	news = known.slice(0, 6).map((bird, i) => item('rare', bird, i));
	await page.goto('/');
	await expect(headline).toHaveText('Six rare visitors today.');
	if (heard) {
		await expect(pills).toHaveCount(5);
		await pills.getByRole('button', { name: '2 more' }).click();
		await expect(pills).toHaveText(known.slice(0, 6).map((bird) => `Rare visitor ${bird.common_name}`));
		// (The first of the ones just shown is where a keyboard carries on from.)
		await expect(pills.nth(4).getByRole('link')).toBeFocused();
		await fitsAndReads(page, 'on Today with six birds in the news');
	}
	// No news: how the day is going (or that the station is listening for its first bird), and the
	// one sentence about the birds heard most.
	news = [];
	await page.goto('/');
	await expect(headline).not.toHaveText('');
	await expect(headline).not.toContainText(first.common_name);
	await expect(pills).toHaveCount(0);
	if (heard) await expect(under).toHaveText(/have been heard most\.$|the only birds? so far\.$/);
});
