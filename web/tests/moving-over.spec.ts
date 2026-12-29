import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page, type Route } from '@playwright/test';
import { clearOfBars } from './bars';

// Coming from BirdNET-Pi. The demo station is left as it was: no history and no recordings are sent
// to it (the engine's own tests bring those in), the one setting taken is put back, a place alerts
// would go is never taken, and a BirdNET-Pi "on the same computer" is only ever an answer made up
// here. The settings files and the backup are this test's own, with made-up values.

const DEMO = { name: process.env.WRENNIE_USER ?? 'demo', password: process.env.WRENNIE_PASSWORD ?? 'maple-lane' };
const CONF = [
	'SITE_NAME="Oak Hill"',
	"CADDY_PWD='a-made-up-password'",
	'CONFIDENCE=0.7',
	'SENSITIVITY=1.25',
	'TIME_FORMAT=24',
	'COLOR_SCHEME=light', // (as BirdNET-Pi's installer leaves it)
	'APPRISE_NOTIFY_NEW_SPECIES=1',
	'RECS_DIR=$HOME/BirdSongs'
].join('\n');
const FILES = [
	{ name: 'birdnet.conf', mimeType: 'text/plain', buffer: Buffer.from(CONF) },
	{ name: 'apprise.txt', mimeType: 'text/plain', buffer: Buffer.from('ntfy://a-made-up-topic\n') },
	{ name: 'holiday.jpg', mimeType: 'image/jpeg', buffer: Buffer.from('not one of its files') }
];

const BASE = process.env.WRENNIE_URL ?? 'http://127.0.0.1:8390'; // (as playwright.config.ts has it)
const ownPort = Number(new URL(BASE).port);
/** What a station says of itself once Wrennie has taken over from the BirdNET-Pi on its computer. */
const SWITCHED = { beside: true, available: true, switched: true, under_way: false, doing: null, microphones: [], own: [], model: 'birdnet-3.0', last: null, port: 8390, port_80: true };
const OLD_PAGE = '<!doctype html><html lang="en"><title>The old app</title><h1>The old app’s own page</h1></html>';

/** The old app's pages, at an address of its own. */
const theOldApp = (page: Page, address: string) => page.route(address, (route) => route.fulfill({ contentType: 'text/html; charset=utf-8', body: OLD_PAGE }));

/**
 * The demo station, opened at another address, as through something that passes that address on to it
 * (Tailscale, a proxy). ``answer`` may answer a request itself: null leaves it to the station.
 */
async function passedOn(page: Page, address: string, station: URL, answer: (route: Route, path: string) => Promise<void> | null) {
	await page.addInitScript(() => localStorage.setItem('wrennie.newbird.shown', '9999999999999'));
	const cookie = (await page.context().cookies(station.origin)).map((c) => `${c.name}=${c.value}`).join('; ');
	await page.route(`${address}**`, async (route) => {
		const url = new URL(route.request().url());
		const own = answer(route, url.pathname);
		if (own) return own;
		if (url.pathname === '/api/v2/stream') return route.abort(); // (a feed never ends, so it can't be passed on whole)
		const got = await route.fetch({ url: station.origin + url.pathname + url.search, headers: { ...route.request().headers(), host: station.host, origin: station.origin, cookie } });
		return route.fulfill({ response: got });
	});
}

let csrf = '';
let settingsBefore: Record<string, unknown> & { revision: number } = { revision: 0 };

const get = async (page: Page, path: string) => (await page.request.get(path)).json();

test.beforeEach(async ({ page }) => {
	const answer = await page.request.post('/api/v2/auth/login', { data: DEMO });
	expect(answer.ok(), 'signing in to the demo station').toBeTruthy();
	csrf = (await answer.json()).csrf;
	settingsBefore = await get(page, '/api/v2/settings');
});

test.afterEach(async ({ page }) => {
	// The setting a test took is put back, and no place for alerts is left behind whatever happened.
	for (const t of (await get(page, '/api/v2/notify/targets')).items as { id: number; name: string }[]) {
		if (t.name === 'From BirdNET-Pi') await page.request.delete(`/api/v2/notify/targets/${t.id}`, { headers: { 'X-CSRF-Token': csrf } });
	}
	const now = await get(page, '/api/v2/settings');
	if (now.revision !== settingsBefore.revision) {
		const { revision: _revision, applied_revision: _applied, ...settings } = settingsBefore;
		await page.request.put('/api/v2/settings', { data: { revision: now.revision, settings }, headers: { 'X-CSRF-Token': csrf } });
	}
});

async function settled(page: Page) {
	await page.waitForLoadState('networkidle', { timeout: 20_000 }).catch(() => {});
	await page.waitForTimeout(300);
}

async function fitsAndReads(page: Page, what: string) {
	await page.evaluate(() => window.scrollTo(0, 0));
	const wide = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
	expect(wide, `nothing runs off the side ${what}`).toBeLessThanOrEqual(1);
	await clearOfBars(page); // (no button judged by the sliver of it showing beside a bar's)
	const axe = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']).analyze();
	expect(
		axe.violations.filter((v) => v.impact === 'serious' || v.impact === 'critical').map((v) => `${v.id}: ${v.nodes[0]?.target.join(' ')}`),
		`accessibility ${what}`
	).toEqual([]);
}

/** A plain .tar of these files, as BirdNET-Pi's "Backup data" lays one out (here with no history and no recordings in it). */
function tar(files: Record<string, string>): Buffer {
	const blocks: Buffer[] = [];
	for (const [name, text] of Object.entries(files)) {
		const body = Buffer.from(text);
		const head = Buffer.alloc(512);
		head.write(name, 0);
		head.write('0000644\0', 100);
		head.write('0000000\0', 108);
		head.write('0000000\0', 116);
		head.write(body.length.toString(8).padStart(11, '0') + '\0', 124);
		head.write('00000000000\0', 136);
		head.write('        ', 148); // (spaces stand in for the checksum while it is worked out)
		head.write('0', 156);
		head.write('ustar\0' + '00', 257);
		head.write(head.reduce((sum, byte) => sum + byte, 0).toString(8).padStart(6, '0') + '\0 ', 148);
		blocks.push(head, body, Buffer.alloc((512 - (body.length % 512)) % 512));
	}
	blocks.push(Buffer.alloc(1024));
	return Buffer.concat(blocks);
}

const card = (page: Page) => page.getByRole('region', { name: 'Coming from BirdNET-Pi' });

test('Coming from BirdNET-Pi: its settings are looked through, and only what is ticked is taken', async ({ page }) => {
	const targetsBefore = (await get(page, '/api/v2/notify/targets')).items.length;
	await page.goto('/station/settings/advanced');
	await settled(page);
	const coming = card(page);
	// With no BirdNET-Pi on this computer, its backup file is the way offered first; the rest is folded away.
	await expect(coming.getByRole('heading', { name: 'Its backup: everything in one file' })).toBeVisible();
	await expect(coming.getByText('Choose its backup file')).toBeVisible();
	await expect(coming.getByText('Choose birds.db')).toBeHidden();
	await fitsAndReads(page, 'on Coming from BirdNET-Pi, before anything is chosen');

	await coming.getByText('Bring over only its settings').click();
	await coming.locator('input[type=file][multiple]').setInputFiles(FILES);
	const review = coming.getByRole('group', { name: 'What would be brought over' });
	await expect(review).toBeVisible();
	await expect(coming.getByText('Skipped: holiday.jpg')).toBeVisible();
	// What each thing would become is said, with what the station has now; passwords stay behind, unshown.
	// The score a bird counted from is said and left where it was: it is a number of the model
	// BirdNET-Pi ran, and the newer one here scores the same call higher. No box to tick; the reason given.
	const sure = review.locator('li', { hasText: 'Minimum score to count a bird' });
	await expect(sure).toContainText('Confidence 0.7 at sensitivity 1.25');
	await expect(sure).toContainText('Wrennie uses the newer BirdNET model (V3.0), which gives higher scores than the older one');
	await expect(sure).toContainText('Wrennie counts from');
	await expect(sure.getByRole('link', { name: 'Open this setting' })).toHaveAttribute('href', '/station/settings/detection#sure-title');
	await expect(review.locator('[id="take-min_conf"]')).toHaveCount(0);
	// (The clock was chosen by its owner: ticked. What BirdNET-Pi's installer chose, the light theme, starts unticked, and says so.)
	await expect(review.locator('li', { hasText: 'BirdNET-Pi’s default' }).first()).toBeVisible();
	await expect(review.locator('[id="take-appearance.theme"]')).not.toBeChecked();
	await expect(review.locator('[id="take-appearance.clock"]')).toBeChecked();
	await expect(review.locator('li', { hasText: 'not brought over' }).first()).toBeVisible();
	await expect(coming).not.toContainText('a-made-up-password');
	await expect(coming).not.toContainText('a-made-up-topic');
	await fitsAndReads(page, 'on Coming from BirdNET-Pi, looking through its settings');

	// Looking changed nothing. Only the clock is taken: everything else is unticked first.
	expect((await get(page, '/api/v2/settings')).revision).toBe(settingsBefore.revision);
	for (const box of await review.getByRole('checkbox').all()) await box.uncheck();
	await expect(coming.getByRole('button', { name: /^Bring/ })).toBeDisabled();
	await review.locator('[id="take-appearance.clock"]').check();
	await coming.getByRole('button', { name: 'Bring this over' }).click();
	await expect(coming.getByRole('status')).toContainText('One thing was brought over');
	const after = await get(page, '/api/v2/settings');
	expect(after.appearance.clock).toBe('24');
	expect(after.detection.min_conf).toBe((settingsBefore.detection as { min_conf: number }).min_conf);
	expect(after.station_name).toBe(settingsBefore.station_name);
	expect((await get(page, '/api/v2/notify/targets')).items.length).toBe(targetsBefore);
	await expect(review.locator('li', { hasText: 'Clock' }).first()).toContainText('Already so');
});

test('Its backup file is sent whole, and its settings come back to be looked through', async ({ page }) => {
	const heard = (await get(page, '/api/v2/now')).today;
	await page.goto('/station/settings/advanced');
	await settled(page);
	const coming = card(page);
	const chooser = coming.locator('input[type=file][accept*=".tar"]');

	// Something that isn't a .tar at all is turned away before any of it is sent...
	let sent = 0;
	page.on('request', (r) => r.url().includes('/import/birdnetpi/backup') && sent++);
	await chooser.setInputFiles({ name: 'holiday.tar', mimeType: 'application/x-tar', buffer: Buffer.from('not a backup at all '.repeat(200)) });
	await expect(coming.getByRole('alert')).toContainText('That file isn’t a BirdNET-Pi backup');
	expect(sent).toBe(0);
	// ...and a .tar of something else is refused by the station, in words.
	await chooser.setInputFiles({ name: 'holiday.tar', mimeType: 'application/x-tar', buffer: tar({ 'holiday/notes.txt': 'hello' }) });
	await expect(coming.getByRole('alert')).toContainText('That file doesn’t have anything from a BirdNET-Pi backup in it');
	expect(sent).toBe(1);

	// A backup with only its settings in it (no history, no recordings): nothing is brought in, and
	// the settings are listed to be looked through, as they are from the full file.
	const backup = tar({ 'birdnet.conf': CONF, 'apprise.txt': 'ntfy://a-made-up-topic\n', 'BirdDB.txt': 'Date;Time\n' });
	await chooser.setInputFiles({ name: 'backup-20260927T101500.tar', mimeType: 'application/x-tar', buffer: backup });
	const review = coming.getByRole('group', { name: 'What would be brought over' });
	await expect(review).toBeVisible({ timeout: 30_000 });
	await expect(review).toContainText('Minimum score to count a bird');
	await expect(coming.getByRole('list', { name: 'The files read' })).toContainText('birdnet.conf');
	await expect(coming.getByText('had no birds.db in it')).toBeVisible();
	// Its backups never hold its whitelist or its front-page note: that is said, with where to find them.
	await expect(coming.getByText('BirdNET-Pi’s backup doesn’t include')).toContainText('whitelist_species_list.txt');
	await expect(coming.getByText('These weren’t included:')).not.toContainText('whitelist_species_list.txt');
	const job = await get(page, '/api/v2/import/birdnetpi');
	expect(job.running).toBeFalsy();
	expect((await get(page, '/api/v2/now')).today).toEqual(heard);
	expect((await get(page, '/api/v2/settings')).revision).toBe(settingsBefore.revision);
});

test('A BirdNET-Pi on the same computer is offered first, and its recordings can be kept', async ({ page }) => {
	// (What the station would say with a BirdNET-Pi beside it; the demo has none, and is asked for nothing.)
	let free = 50e9;
	await page.route('**/api/v2/import/birdnetpi/beside', (route) =>
		route.request().method() === 'GET'
			? route.fulfill({
					json: { found: true, history: true, settings: ['birdnet.conf'], recordings: true, linked: { count: 1234, bytes: 3_456_000_000 }, free_bytes: free }
				})
			: route.abort()
	);
	await page.route('**/api/v2/import/birdnetpi/keep', (route) => route.abort());
	await page.route('**/api/v2/import/birdnetpi/settings', (route) =>
		route.fulfill({
			json: {
				read: ['birdnet.conf'],
				missing: ['apprise.txt'],
				proposals: [
					{ key: 'station_name', group: 'Station', title: 'Station name', old: 'Oak Hill', new: 'Oak Hill', kind: 'change', note: '', href: '', here: 'Maple Lane', ticked: true }
				]
			}
		})
	);
	await page.goto('/station/settings/advanced');
	await settled(page);
	const coming = card(page);
	await expect(coming.getByRole('heading', { name: 'The BirdNET-Pi on this computer' })).toBeVisible();
	await expect(coming.getByRole('button', { name: 'Bring in what it heard' })).toBeEnabled();
	await expect(coming.getByText('Choose its backup file')).toBeHidden(); // folded away, still there
	await coming.getByText('From its backup file instead').click();
	await expect(coming.getByText('Choose its backup file')).toBeVisible();

	// Its settings are read by the station where they are, and listed like any others.
	await coming.getByRole('button', { name: 'Look through its settings' }).click();
	await expect(coming.getByRole('list', { name: 'The files read' })).toContainText('read from the BirdNET-Pi on this computer');
	await expect(coming.getByRole('group', { name: 'What would be brought over' })).toContainText('Here now: Maple Lane');

	// Recordings that still play from its folder: copies can be kept while there is room for them all.
	const recordings = coming.getByRole('region', { name: 'Its recordings' });
	await expect(recordings).toContainText('1,234 recordings still play from BirdNET-Pi’s folder (3.5 GB)');
	await expect(recordings.getByRole('button', { name: 'Keep copies here' })).toBeEnabled();
	await fitsAndReads(page, 'on Coming from BirdNET-Pi, with one on the same computer');
	free = 1e9;
	await page.reload();
	await settled(page);
	await expect(card(page).getByRole('region', { name: 'Its recordings' })).toContainText('There isn’t enough free space to copy them all. The station has 1.0 GB free.');
	await expect(card(page).getByRole('button', { name: 'Keep copies here' })).toBeDisabled();
});

test('Setting up, and Backups, both lead to it', async ({ page }) => {
	await page.goto('/setup/history');
	await settled(page);
	await expect(page.getByRole('heading', { level: 1, name: 'Coming from BirdNET-Pi?' })).toBeVisible();
	await expect(page.getByRole('heading', { level: 2, name: 'Its backup: everything in one file' })).toBeVisible();
	await expect(page.getByRole('heading', { level: 2, name: 'What it heard' })).toBeVisible();
	await expect(page.getByRole('heading', { level: 2, name: 'How it was set up' })).toBeVisible();
	await page.getByText('Bring over only its detections, from a copy of birds.db').click();
	await expect(page.getByText('Choose birds.db')).toBeVisible();
	await fitsAndReads(page, 'on the wizard’s Coming from BirdNET-Pi step');

	await page.goto('/station/settings/backups');
	await settled(page);
	await page.getByRole('region', { name: 'Restore from a file' }).getByRole('link', { name: 'Coming from BirdNET-Pi' }).click();
	await expect(page).toHaveURL(/\/station\/settings\/advanced#moving-title$/);
	await expect(card(page)).toBeVisible();
});

test('Switching over from a BirdNET-Pi on the same computer, and going back', async ({ page }) => {
	// (What a station set up by the installer beside a BirdNET-Pi would say. The demo has none: the
	// answers are made up here, and nothing is asked of the demo station.)
	const usb = { device: 'plughw:CARD=Device,DEV=0', name: 'USB PnP Sound Device' };
	const beside = { beside: true, available: true, switched: false, under_way: false, doing: null, microphones: [usb], own: [] as string[], model: 'birdnet-3.0', last: null, port: ownPort, port_80: false, home: 'birdnetpi.local' };
	let state: Record<string, unknown> = beside;
	const asked: { action: string; microphone: string | null }[] = [];
	await page.route('**/api/v2/switch', (route) => {
		if (route.request().method() === 'GET') return route.fulfill({ json: state });
		const body = route.request().postDataJSON();
		asked.push(body);
		state = { ...state, under_way: true, doing: body.action, microphones: [], last: null };
		return route.fulfill({ status: 202, json: { asked: body.action } });
	});
	// (Its heading says what is left to do, then that it is done: so it is found by what it is.)
	const taking = card(page).locator('section[aria-labelledby="taking-over"]');
	/** The box that asks first says all that will happen, and fits a short window whole. */
	const fitsShortWindow = async (name: string) => {
		const size = page.viewportSize()!;
		await page.setViewportSize({ width: size.width, height: 734 });
		const box = page.getByRole('dialog', { name });
		await expect(box).toBeVisible();
		const at = (await box.boundingBox())!;
		expect(at.y, `${name} starts in the window`).toBeGreaterThanOrEqual(0);
		expect(at.y + at.height, `${name} fits a 734 px tall window`).toBeLessThanOrEqual(734);
		await page.setViewportSize(size);
		return box;
	};

	await page.goto('/station/settings/advanced');
	await settled(page);
	// Where things stand comes first (whoever reads this is in Wrennie already): both are running, and
	// it is BirdNET-Pi that has the microphone. Then why one would switch: what Wrennie is, by what it has.
	await expect(taking.getByRole('heading', { name: 'The last step: switch over to Wrennie' })).toBeVisible();
	await expect(taking.locator('p').first()).toContainText('Right now, both are running on this computer. BirdNET-Pi is still in charge of the microphone');
	await expect(taking.locator('p').nth(1)).toContainText('Switch over, and Wrennie runs your station by itself. It’s a completely new app, built from the ground up');
	// What stops is an app. The model is BirdNET still, in a newer version: said before anything is asked.
	await expect(taking).toContainText('Your birds are still identified by BirdNET, in a newer version.');
	await expect(taking).toContainText('BirdNET+ V3.0, which knows nearly 10,000 birds, compared with about 6,500 in the version BirdNET-Pi uses');
	await expect(taking).toContainText('BirdNET-Pi is stopped, not removed');
	await expect(taking).toContainText('Wrennie will listen to USB PnP Sound Device.'); // (one microphone: nothing to choose)
	await taking.getByRole('button', { name: 'Switch over to Wrennie' }).click();
	let box = await fitsShortWindow('Switch over to Wrennie?');
	await expect(box.getByRole('listitem').first()).toContainText('Wrennie runs your station by itself. It’s a completely new app, built from the ground up');
	await expect(box).toContainText('Your birds are still identified by BirdNET, in a newer version');
	await expect(box).toContainText('If there’s no sound, BirdNET-Pi goes back to how it was');
	await expect(box).toContainText('The BirdNET-Pi app finishes analyzing its last recordings');
	await expect(box).toContainText('Nothing in BirdNET-Pi is deleted');
	await box.getByRole('button', { name: 'Cancel' }).click();
	expect(asked, 'nothing is asked until it is said outright').toEqual([]);

	// Going ahead: it is under way (the page keeps asking how it is going), then done.
	await taking.getByRole('button', { name: 'Switch over to Wrennie' }).click();
	await page.getByRole('dialog', { name: 'Switch over to Wrennie?' }).getByRole('button', { name: 'Switch over' }).click();
	await expect(taking.getByRole('status')).toContainText('Switching over.');
	await expect(taking.getByRole('button')).toHaveCount(0); // (nothing to press while it is done)
	expect(asked).toEqual([{ action: 'over', microphone: usb.device }]);
	const steps = ['BirdNET-Pi stopped recording.', 'The microphone was tested, and it works.', 'BirdNET-Pi is stopped and won’t start again on its own.'];
	// (The helper writes plain apostrophes; the page sets them as it sets its own.)
	state = { ...beside, switched: true, microphones: [], port_80: true, last: { action: 'over', ok: true, message: 'Wrennie has taken over from BirdNET-Pi.', steps: steps.map((s) => s.replace('’', "'")), at_utc_ms: Date.now() } };
	await expect(taking).toContainText('Wrennie has taken BirdNET-Pi’s place.', { timeout: 15_000 });
	await expect(taking.getByRole('heading', { name: 'Wrennie runs your station now' })).toBeVisible(); // done wins over to-do
	await expect(taking).toContainText(/The web address you used for\s+BirdNET-Pi( Enhanced)? now opens Wrennie too\./);
	await expect(taking).toContainText('Your birds are still identified by BirdNET, in a newer version (BirdNET+ V3.0).');
	await expect(taking.getByRole('button', { name: 'Switch over to Wrennie' })).toHaveCount(0); // done wins over to-do
	await taking.getByText('What was done').click();
	await expect(taking.getByRole('listitem')).toHaveText(steps);
	await fitsAndReads(page, 'once Wrennie has taken over from BirdNET-Pi');

	// Going back says what BirdNET-Pi will be missing, and is asked for the same way. The box says
	// where Wrennie will be afterwards before anything is pressed: its own address, the one way back.
	const host = new URL(page.url()).hostname;
	const ours = `${host}:${ownPort}`;
	await taking.getByRole('button', { name: 'Go back to BirdNET-Pi' }).click();
	box = await fitsShortWindow('Go back to BirdNET-Pi?');
	await expect(box).toContainText('BirdNET-Pi won’t have any detections from the time Wrennie was running the station');
	await expect(box).toContainText(`To get back to Wrennie later, just add :${ownPort} to the end of the web address: ${ours}`);
	await box.getByRole('button', { name: 'Go back' }).click();
	expect(asked[1]).toEqual({ action: 'back', microphone: null });
	// The whole screen then says how it goes, drawn by the page already open. (It used to jump to an
	// address that wasn't answering yet: a blank white page, for as long as anyone waited.) The way back
	// to Wrennie is there from the first moment; nothing to press is, until it leads somewhere.
	let going = page.getByRole('dialog', { name: 'Going back to BirdNET-Pi…' });
	await expect(going).toBeVisible();
	// (It covers the page: with nothing behind its words but the page's own ground. It was once
	// see-through, its words written over the settings underneath.)
	const ground = await going.evaluate((el) => [getComputedStyle(el).backgroundColor, getComputedStyle(document.body).backgroundColor]);
	expect(ground[0], 'the going-back screen is not see-through').toBe(ground[1]);
	expect(ground[0]).not.toMatch(/rgba\(0, 0, 0, 0\)|transparent/);
	{
		// (All of it in a short window: what is happening, and the way back.)
		const size = page.viewportSize()!;
		await page.setViewportSize({ width: size.width, height: 734 });
		const inner = (await going.locator('.box').boundingBox())!;
		expect(inner.y, 'the going-back screen starts in the window').toBeGreaterThanOrEqual(0);
		expect(inner.y + inner.height, 'the going-back screen fits a 734 px tall window').toBeLessThanOrEqual(734);
		await page.setViewportSize(size);
	}
	await expect(going.getByRole('status')).toHaveText('This usually takes a minute or two. Keep this page open, and it will tell you when it’s ready.');
	const back = going.getByRole('region', { name: 'How to get back to Wrennie' });
	await expect(back).toContainText(`Just add :${ownPort} to the end of the web address:`);
	await expect(back.locator('.address')).toHaveText(ours);
	await expect(going.getByRole('link')).toHaveCount(0);
	await expect(going.getByRole('button')).toHaveCount(0);
	await fitsAndReads(page, 'while going back to BirdNET-Pi');
	// Wrennie, up again, says it is done. Nothing opens by itself: there is a button for each app, and
	// the way back is still there to read.
	await theOldApp(page, `http://${host}/`);
	state = { ...beside, last: { action: 'back', ok: true, message: 'BirdNET-Pi is back, and Wrennie is listening alongside it.', steps: [], at_utc_ms: Date.now() } };
	const done = page.getByRole('dialog', { name: 'BirdNET-Pi is back' });
	await expect(done).toBeVisible({ timeout: 15_000 });
	await expect(done.getByRole('heading', { name: 'BirdNET-Pi is back' })).toBeFocused();
	await expect(done.getByRole('status')).toHaveText('It’s running your station again. Which one would you like to open?');
	await expect(done.locator('.address')).toHaveText(ours);
	{
		// (Both buttons and the way back, whole, in a short window.)
		const size = page.viewportSize()!;
		await page.setViewportSize({ width: size.width, height: 734 });
		const inner = (await done.locator('.box').boundingBox())!;
		expect(inner.y, 'the finished screen starts in the window').toBeGreaterThanOrEqual(0);
		expect(inner.y + inner.height, 'the finished screen fits a 734 px tall window').toBeLessThanOrEqual(734);
		await page.setViewportSize(size);
	}
	await fitsAndReads(page, 'once BirdNET-Pi is back');
	await page.waitForTimeout(3000);
	await expect(done, 'nothing opens by itself').toBeVisible();
	await done.getByRole('link', { name: 'Open BirdNET-Pi' }).click();
	await expect(page.getByRole('heading', { name: 'The old app’s own page' })).toBeVisible();
	expect(page.url()).toBe(`http://${host}/`);
	// Back in Wrennie, at its own address, the card says so.
	await page.goto(`http://${ours}/station/settings/advanced`);
	await settled(page);
	await expect(page.getByRole('dialog')).toHaveCount(0);
	await expect(taking.getByRole('status')).toContainText('BirdNET-Pi is running again, just as it was', { timeout: 15_000 });
	await expect(taking.getByRole('heading', { name: 'The last step: switch over to Wrennie' })).toBeVisible();
	await expect(taking.getByRole('button', { name: 'Switch over to Wrennie' })).toBeVisible();

	// Going back that doesn't work says why on that same screen, and that Wrennie still runs the station.
	state = { ...beside, switched: true, microphones: [], port_80: true, last: null };
	await page.reload();
	await settled(page);
	await taking.getByRole('button', { name: 'Go back to BirdNET-Pi' }).click();
	await page.getByRole('dialog', { name: 'Go back to BirdNET-Pi?' }).getByRole('button', { name: 'Go back' }).click();
	await expect(page.getByRole('dialog', { name: 'Going back to BirdNET-Pi…' })).toBeVisible();
	state = { ...beside, switched: true, microphones: [], port_80: true, last: { action: 'back', ok: false, message: "BirdNET-Pi's services didn't start. Wrennie carries on.", steps: [], at_utc_ms: Date.now() } };
	going = page.getByRole('dialog', { name: 'Going back didn’t work' });
	await expect(going.getByRole('alert')).toHaveText('BirdNET-Pi’s services didn’t start. Wrennie carries on. Wrennie still runs the station, as before.', { timeout: 15_000 });
	await going.getByRole('button', { name: 'Back to Settings' }).click();
	await expect(page.getByRole('dialog')).toHaveCount(0);
	await expect(taking.getByRole('button', { name: 'Go back to BirdNET-Pi' })).toBeVisible();
	state = beside;
	await page.reload();
	await settled(page);

	// A switch that didn't work says why, and that BirdNET-Pi is as it was. With more than one thing
	// to listen to, there is a choice (a camera of Wrennie's own can do without a microphone).
	const failed = { action: 'over', ok: false, message: 'The microphone gave no sound at all: check that it is plugged in and not muted, then try again. BirdNET-Pi was put back as it was.', steps: [], at_utc_ms: Date.now() };
	state = { ...beside, microphones: [usb, { device: 'plughw:CARD=Webcam,DEV=0', name: 'HD Webcam' }], own: ['Camera'], last: failed };
	await page.reload();
	await settled(page);
	await expect(taking.getByRole('alert')).toContainText('Switching over didn’t work. The microphone gave no sound at all');
	const listen = taking.getByLabel('Wrennie will listen to');
	await expect(listen.getByRole('option')).toHaveText(['USB PnP Sound Device', 'HD Webcam', 'No microphone: only Camera']);
	await listen.selectOption({ label: 'No microphone: only Camera' });
	await taking.getByRole('button', { name: 'Switch over to Wrennie' }).click();
	await expect(page.getByRole('dialog', { name: 'Switch over to Wrennie?' })).toContainText('Wrennie listens only to Camera, as it does now.');
	await fitsAndReads(page, 'asking before switching over');
	await page.getByRole('dialog', { name: 'Switch over to Wrennie?' }).getByRole('button', { name: 'Cancel' }).click();

	// A day later the failure is old news; a station not set up by the installer can't be asked;
	// and with no BirdNET-Pi on the computer there is nothing here at all.
	state = { ...beside, available: false, last: { ...failed, at_utc_ms: Date.now() - 2 * 24 * 3600_000 } };
	await page.reload();
	await settled(page);
	await expect(taking).toContainText('This station wasn’t set up with Wrennie’s installer');
	await expect(taking.getByRole('alert')).toHaveCount(0);
	await expect(taking.getByRole('button')).toHaveCount(0);
	state = { ...beside, beside: false, microphones: [] };
	await page.reload();
	await settled(page);
	await expect(card(page)).toBeVisible();
	await expect(taking).toBeHidden();
	await expect(card(page).getByRole('heading', { name: 'The last step: switch over to Wrennie' })).toHaveCount(0);
	// (Switching over, going back, and the going back that was made not to work.)
	expect(asked.map((a) => a.action), 'only what was said outright was asked').toEqual(['over', 'back', 'back']);
});

/** Going back, asked for on the page that is open: what the station answers from then on is up to the test. */
async function goBack(page: Page) {
	await page.getByRole('button', { name: 'Go back to BirdNET-Pi' }).click();
	const box = page.getByRole('dialog', { name: 'Go back to BirdNET-Pi?' });
	await expect(box).toBeVisible();
	return box;
}

test('Going back at the plain address: done once both apps answer, each opened by its own button', async ({ page }) => {
	const here = new URL(BASE);
	const at = `http://birdnetpi.test/`; // (no port: the computer's plain address, which both apps have in turn)
	const old = { status: 502, body: '' };
	let theirs = false; // the old app's server has the address back
	let ours = false; // Wrennie is up again, at its own
	await page.route('http://birdnetpi.test:8390/**', (route) => {
		if (!ours) return route.abort('connectionrefused');
		return route.fulfill({ contentType: 'text/html; charset=utf-8', body: '<!doctype html><title>Wrennie</title><h1>Wrennie, at its own address</h1>' });
	});
	let state: Record<string, unknown> = { ...SWITCHED, home: 'birdnetpi.local' };
	await passedOn(page, at, here, (route, path) => {
		if (path === '/api/v2/switch' && route.request().method() === 'POST') {
			state = { ...state, under_way: true, doing: 'back' };
			return route.fulfill({ status: 202, json: { asked: 'back' } });
		}
		if (theirs) return route.fulfill({ status: old.status, contentType: 'text/html; charset=utf-8', body: old.body });
		if (path === '/api/v2/switch') return route.fulfill({ json: state });
		return null;
	});
	await page.goto(`${at}station/settings/advanced`);
	await settled(page);
	const box = await goBack(page);
	await expect(box).toContainText('To get back to Wrennie later, just add :8390 to the end of the web address: birdnetpi.test:8390');
	await box.getByRole('button', { name: 'Go back' }).click();
	const waiting = page.getByRole('dialog', { name: 'Going back to BirdNET-Pi…' });
	await expect(waiting).toBeVisible();
	// Its server is up before its pages are: an error page is not the old app being back.
	theirs = true;
	await page.waitForTimeout(7000);
	await expect(waiting).toBeVisible();
	// Its pages are, and Wrennie isn't yet (it starts last): a button to it would open an error page.
	Object.assign(old, { status: 200, body: OLD_PAGE });
	await page.waitForTimeout(6000);
	await expect(waiting).toBeVisible();
	ours = true;
	const done = page.getByRole('dialog', { name: 'BirdNET-Pi is back' });
	await expect(done).toBeVisible({ timeout: 15_000 });
	await expect(done.getByRole('link', { name: 'Open Wrennie' })).toHaveAttribute('href', 'http://birdnetpi.test:8390/station/settings/advanced#taking-over');
	// (At the address both apps have in turn, the old app's page is loaded afresh, not looked for in Wrennie.)
	await done.getByRole('link', { name: 'Open BirdNET-Pi' }).click();
	await expect(page.getByRole('heading', { name: 'The old app’s own page' })).toBeVisible();
	expect(page.url()).toBe(at);
});

test('Going back through an address passed on to Wrennie, like Tailscale’s: the home address is what is said', async ({ page }) => {
	// (Their own station, 2026-12-26: Wrennie open at its Tailscale address. The address stays
	// Wrennie's, so BirdNET-Pi never opened there; and Tailscale's own "502", while Wrennie restarted,
	// was taken for BirdNET-Pi being back. What they were left with was an error page.)
	const at = 'https://birdnetpi.tail0000.ts.net/';
	let state: Record<string, unknown> = { ...SWITCHED, home: 'birdnetpi.local' };
	let away = false; // Wrennie is stopped, and Tailscale answers in its place
	const left: string[] = [];
	page.on('framenavigated', (frame) => frame === page.mainFrame() && left.push(frame.url()));
	await passedOn(page, at, new URL(BASE), (route, path) => {
		if (path === '/api/v2/switch' && route.request().method() === 'POST') {
			state = { ...state, under_way: true, doing: 'back' };
			return route.fulfill({ status: 202, json: { asked: 'back' } });
		}
		if (away) return route.fulfill({ status: 502, body: '' });
		if (path === '/api/v2/switch') return route.fulfill({ json: state });
		return null;
	});
	await theOldApp(page, 'http://birdnetpi.local/');
	await page.goto(`${at}station/settings/advanced`);
	await settled(page);
	const box = await goBack(page);
	await expect(box).toContainText('To get back to Wrennie later, just add :8390 to the end of the web address: birdnetpi.local:8390 (on your home network)');
	await expect(box).not.toContainText('ts.net');
	await fitsAndReads(page, 'asking before going back, at an address passed on to Wrennie');
	away = true;
	await box.getByRole('button', { name: 'Go back' }).click();
	const waiting = page.getByRole('dialog', { name: 'Going back to BirdNET-Pi…' });
	await expect(waiting).toBeVisible();
	await expect(waiting.locator('.address')).toHaveText('birdnetpi.local:8390');
	await expect(waiting).toContainText('This address works on your home network.');
	await expect(waiting).not.toContainText('ts.net');
	left.length = 0;
	await page.waitForTimeout(7000); // (three askings and more, each answered with that error)
	await expect(waiting, 'an error in between is not BirdNET-Pi being back').toBeVisible();
	// Wrennie is up again, and says it is done. Its button stays here, where Wrennie still is.
	state = { ...state, switched: false, under_way: false, doing: null, port_80: false, last: { action: 'back', ok: true, message: 'BirdNET-Pi is back.', steps: [], at_utc_ms: Date.now() } };
	away = false;
	const done = page.getByRole('dialog', { name: 'BirdNET-Pi is back' });
	await expect(done).toBeVisible({ timeout: 15_000 });
	await expect(done.getByRole('button', { name: 'Open Wrennie' })).toBeVisible();
	await fitsAndReads(page, 'once BirdNET-Pi is back, at an address passed on to Wrennie');
	await page.waitForTimeout(1500);
	expect(left, 'nothing opened by itself').toEqual([]);
	await done.getByRole('link', { name: 'Open BirdNET-Pi' }).click();
	await expect(page.getByRole('heading', { name: 'The old app’s own page' })).toBeVisible();
	expect(page.url()).toBe('http://birdnetpi.local/');
});

// A station the installer moved (Wrennie took over from the BirdNET-Pi on its computer as it was
// installed). The demo is no such station: what one would say is made up here, and nothing is asked
// of the demo. The old app is BirdNET-Pi Enhanced, and is called so wherever it is named.
const OLD = 'BirdNET-Pi Enhanced';
const setting = (key: string, group: string, title: string, old: string, now: string, note = '', where = '') => ({
	key,
	group,
	title,
	old,
	new: now,
	note,
	href: where,
	here: ''
});
const MOVED = {
	beside: true,
	name: OLD,
	moved: true,
	history: { detections: 1013669, visits: 240118, birds: 216, first: '2026-03-02', last: '2026-12-06', reviews: 9, named: 2, favorites: 12, notes: 3, pinned: 666, weather_hours: 6480, weather_own_hours: 0 },
	bringing: false,
	recordings: { count: 136410, bytes: 6_100_000_000 },
	listening: ['Microphone'],
	model: 'birdnet-3.0',
	model_ready: true,
	port_80: true,
	settled: {
		at_utc_ms: 1_797_000_000_000,
		brought: [
			setting('station_name', 'Station', 'Station name', 'Oak Hill', 'Oak Hill', '', '/station/settings/station#name-title'),
			setting('location', 'Station', 'Where the station is', '38.6271, -90.1994', '38.6271, -90.1994', 'BirdNET-Pi’s settings don’t include a time zone, so check that the one next to the location is right.', '/station/settings/station#where-title'),
			setting('alerts', 'Notifications', 'Where alerts go', '1 Apprise address (ntfy)', 'A place called “From BirdNET-Pi” tells of new birds', '', '/station/settings/notifications#where-title')
		],
		yours: [setting('visit_gap', 'Detection', 'A visit ends after', '5 quiet minutes', '5 quiet minutes', 'BirdNET-Pi Enhanced’s default.', '/station/settings/detection#counting')],
		left: [
			setting('password', 'People & sharing', 'The password for the web page', 'Set', 'Not brought over. In Wrennie, each person has their own account.', '', '/station/settings/people#people-title'),
			setting(
				'min_conf',
				'Detection',
				'Minimum score to count a bird',
				'Confidence 0.7 at sensitivity 1.25',
				'Not brought over. Wrennie uses the newer BirdNET model (V3.0), which gives higher scores than the older one, so 0.7 would count far too many birds here. Wrennie counts from 0.70. After a day or two, you can change it in Settings → Detection.',
				'',
				'/station/settings/detection#sure-title'
			)
		],
		failed: []
	}
};

/** The station's word of itself, as one that has moved would give it. */
async function asMoved(page: Page, also: Record<string, unknown> = {}) {
	await page.route('**/api/v2/auth/me', async (route) => {
		const answer = await route.fetch();
		await route.fulfill({ response: answer, json: { ...(await answer.json()), moved: true, old_app: OLD, ...also } });
	});
}

test('A station that has moved: its welcome says what came over, and what didn’t', async ({ page }) => {
	let state: Record<string, unknown> = MOVED;
	const asked = { settle: 0, finish: 0 };
	await asMoved(page, { moved_welcome: true });
	await page.route('**/api/v2/import/birdnetpi/moved', (route) => {
		if (route.request().method() === 'POST') {
			asked.settle += 1;
			state = MOVED;
		}
		return route.fulfill({ json: state });
	});
	await page.route('**/api/v2/setup/finish', (route) => {
		asked.finish += 1;
		return route.fulfill({ json: { finished_utc_ms: 1 } });
	});
	const switched = { beside: true, available: true, switched: true, under_way: false, doing: null, microphones: [], own: ['Microphone'], model: 'birdnet-3.0', last: null, port: 8390, port_80: true };
	await page.route('**/api/v2/switch', (route) => route.fulfill({ json: switched }));

	// Until the station has answered, nobody is told that it didn't move: it is asked again.
	let away = 1;
	await page.route('**/api/v2/import/birdnetpi/moved', (route) => (away-- > 0 ? route.fulfill({ status: 503, json: { detail: 'Starting' } }) : route.fallback()));

	// No steps to go through: where things stand, then what's switched on, and the way in.
	await page.goto('/setup/moved');
	await expect(page.getByText('The station hasn’t answered yet. This list will appear as soon as it does.')).toBeVisible();
	await expect(page.getByText('didn’t move from another app')).toBeHidden();
	await expect(page.getByText('Everything it heard')).toBeVisible({ timeout: 15_000 });
	await settled(page);
	await expect(page.getByRole('heading', { level: 1, name: 'Your station has moved to Wrennie' })).toBeVisible();
	await expect(page.getByRole('navigation', { name: 'Setting up' })).toBeHidden();
	await expect(page.getByRole('main')).toContainText('Welcome · 1 of 2');
	await expect(page.getByRole('main')).toContainText(`Here’s what came over from ${OLD}, and the few things that didn’t. You don’t have to set anything up, and you can change it all later in Settings.`);
	const came = page.getByRole('region', { name: 'Your station has moved to Wrennie' });
	const line = (title: string) => came.getByRole('listitem').filter({ hasText: title }).first();
	await expect(line('Everything it heard')).toContainText('1,013,669 detections of 216 birds, from March 2, 2026 to December 6, 2026');
	await expect(line('Everything it heard')).toContainText('with 9 answers you gave, 12 favorites, 3 notes, 666 recordings you protected and 6,480 hours of weather records');
	await expect(line('Its recordings')).toContainText(`136,410 recordings play here (6.1 GB), straight from ${OLD}’s folder`);
	await expect(line('Listening')).toContainText(`Wrennie now listens to Microphone itself. ${OLD} is stopped`);
	// What stops is an app. The model is BirdNET still, in its newer version.
	await expect(line('BirdNET, the model that identifies your birds')).toContainText(`It’s still BirdNET, in a newer version. BirdNET+ V3.0 knows nearly 10,000 birds, compared with about 6,500 in the version ${OLD} uses.`);
	await expect(line('The address you know')).toContainText(`It now opens Wrennie instead of ${OLD}.`);
	await expect(line('How it was set up')).toContainText('3 settings are just as you had them.');
	// What came is in view as the page opens, and the way in stays in a short window.
	const size = page.viewportSize()!;
	await page.setViewportSize({ width: size.width, height: 734 });
	await expect(came.getByText('Everything it heard')).toBeInViewport();
	await expect(came.getByRole('link', { name: 'Next' })).toBeInViewport();
	await page.setViewportSize(size);
	await line('How it was set up').getByText('See them').click();
	await expect(line('How it was set up').getByRole('listitem').filter({ hasText: 'Where alerts go' })).toContainText('A place called “From BirdNET-Pi” tells of new birds');

	// What couldn't come says why, and where it is set here; what came with something to know says it.
	const missed = came.getByRole('region', { name: 'What didn’t come over' });
	await expect(missed.getByRole('listitem')).toHaveCount(2);
	await expect(missed.getByRole('listitem').first()).toContainText(`The password for the web page ${OLD} had: Set Not brought over. In Wrennie, each person has their own account.`);
	await expect(missed.getByRole('link', { name: 'Open this setting' }).first()).toHaveAttribute('href', '/station/settings/people#people-title');
	// The score a bird counted from is one of them: a number of the model the old app ran, which
	// the newer BirdNET here scores above. It says so, and where the station's own is set.
	const score = missed.getByRole('listitem').nth(1);
	await expect(score).toContainText(`Minimum score to count a bird ${OLD} had: Confidence 0.7 at sensitivity 1.25 Not brought over. Wrennie uses the newer BirdNET model (V3.0)`);
	await expect(score).toContainText('Wrennie counts from 0.70');
	await expect(score.getByRole('link', { name: 'Open this setting' })).toHaveAttribute('href', '/station/settings/detection#sure-title');
	const noted = came.getByRole('region', { name: 'Worth knowing' });
	await expect(noted.getByRole('listitem')).toHaveText([/Where the station is\s*BirdNET-Pi’s settings don’t include a time zone, so check that the one next to the location is right\./]);
	await expect(came).toContainText(`One of ${OLD}’s settings was still what its installer chose, so Wrennie uses its own instead.`);
	await expect(came.getByRole('link', { name: 'Look through it' })).toHaveAttribute('href', '/station/settings/advanced#its-settings');
	await expect(came).toContainText(`${OLD} is stopped, not removed. Its recordings, history and settings are still there.`);
	await fitsAndReads(page, 'on the welcome of a station that has moved');

	// Then the switches people turn on and off most, as they stand, in one list: nothing was off in
	// the old app that is on here, so none of them says so.
	await came.getByRole('link', { name: 'Next' }).click();
	await expect(page).toHaveURL(/[/]setup[/]choices$/);
	await settled(page);
	const on = page.getByRole('region', { name: 'Choose what’s switched on' });
	await expect(page.getByRole('main')).toContainText('Welcome · 2 of 2');
	await expect(page.getByRole('main')).toContainText('as they are on your station now');
	await expect(page.getByRole('navigation', { name: 'Setting up' })).toBeHidden();
	await expect(on.getByRole('checkbox')).toHaveCount(8);
	await expect(on.getByText(`Was off in ${OLD}`)).toHaveCount(0);
	await expect(on.getByRole('link', { name: 'Back' })).toHaveAttribute('href', '/setup/moved');
	await fitsAndReads(page, 'on the switches of a station that has moved');
	// Opening Wrennie is all there is to do (and Today stops pointing here).
	expect(asked).toEqual({ settle: 0, finish: 0 });
	await on.getByRole('button', { name: 'Open Wrennie' }).click();
	await expect(page).toHaveURL(/\/$/);
	expect(asked).toEqual({ settle: 0, finish: 1 });

	// In Settings it stands first. A station that took over later, from Settings, hasn't had its
	// settings brought over: that is offered, once, and nothing is taken before it is asked for.
	state = { ...MOVED, settled: null };
	await page.goto('/station/settings/advanced');
	await settled(page);
	await expect(page.getByRole('heading', { name: `Coming from ${OLD}` })).toBeVisible(); // (called by the name its owner knows)
	await expect(card(page)).toContainText(`See what came over when your station moved from ${OLD}, and bring over more`);
	const first = card(page).locator('section[aria-labelledby="came-over"]');
	await expect(first.getByRole('heading', { name: 'What came over with your station' })).toBeVisible();
	await expect(first).toContainText(`${OLD}’s settings haven’t come over yet.`);
	await expect(first.getByText('How it was set up')).toHaveCount(0);
	expect(asked.settle).toBe(0);
	await first.getByRole('button', { name: 'Bring its settings over' }).click();
	await expect(first).toContainText('3 settings are just as you had them.');
	await expect(first.getByRole('button', { name: 'Bring its settings over' })).toHaveCount(0); // done wins over to-do
	expect(asked.settle).toBe(1);
	await fitsAndReads(page, 'in Settings, on a station that has moved');
});

test('The way to the old app’s pages is offered only while it runs beside Wrennie', async ({ page }) => {
	// (Its address is where the old app answered. Once the station has moved, Wrennie answers there:
	// the link opened Wrennie again, on the station of the person who found it.)
	await page.route('**/api/v2/settings', async (route) => {
		if (route.request().method() !== 'GET') return route.fallback();
		const answer = await route.fetch();
		await route.fulfill({ response: answer, json: { ...(await answer.json()), classic_url: 'http://birdnetpi.local/' } });
	});
	await page.goto('/station');
	await settled(page);
	const way = page.getByRole('link', { name: 'Open it' });
	await expect(way).toHaveAttribute('href', 'http://birdnetpi.local/');
	await expect(page.getByText('The old app, still running alongside this one.')).toBeVisible();

	await asMoved(page);
	await page.reload();
	await settled(page);
	await expect(page.getByRole('link', { name: 'Open display' })).toBeVisible();
	await expect(way).toHaveCount(0);
	await expect(page.getByText('The old app, still running alongside this one.')).toHaveCount(0);
});

test('Before there is an account, a station that has moved says so', async ({ page }) => {
	// (Nobody is signed in on a station that is new to its owner.)
	await page.context().clearCookies();
	await page.route('**/api/v2/auth/me', async (route) => {
		const answer = await route.fetch();
		await route.fulfill({ response: answer, json: { ...(await answer.json()), setup_needed: true, demo: false, moved: true, old_app: OLD } });
	});
	await page.goto('/setup');
	await settled(page);
	await expect(page.getByRole('heading', { level: 1, name: 'Your station has moved to Wrennie.' })).toBeVisible();
	await expect(page.getByRole('main')).toContainText(`Wrennie now runs your station, with everything from ${OLD} brought over. You just need to create your account.`);
	await expect(page.getByRole('main')).not.toContainText('five short steps');
	await fitsAndReads(page, 'on the welcome of a station that has moved, before it has an account');
	await page.getByRole('button', { name: 'Begin' }).click();
	await expect(page.getByRole('heading', { level: 1, name: 'Make this station yours.' })).toBeVisible();
	await page.unroute('**/api/v2/auth/me');
	await page.request.post('/api/v2/auth/login', { data: DEMO }); // (signed in again, for what tidies up after each test)
});

test('A setup code handed over with the address is filled in, and leaves the address', async ({ page }) => {
	// (The old app's "Move to Wrennie" page holds the code for its owner, and sends them here with it.)
	await page.context().clearCookies();
	await page.route('**/api/v2/auth/me', async (route) => {
		const answer = await route.fetch();
		await route.fulfill({ response: answer, json: { ...(await answer.json()), setup_needed: true, demo: false, moved: true, old_app: OLD } });
	});
	await page.goto('/setup#code=wren-2345');
	await settled(page);
	await expect(page).toHaveURL(/[/]setup$/);
	await page.getByRole('button', { name: 'Begin' }).click();
	await expect(page.getByRole('main')).toContainText('Your setup code is already filled in. Just add your name and a password.');
	await expect(page.getByRole('main')).not.toContainText('Enter the setup code');
	await expect(page.getByLabel('Setup code')).toHaveValue('WREN-2345');
	await expect(page.getByLabel('Your name')).toBeFocused();
	await fitsAndReads(page, 'on the account page of a station whose setup code was handed over');
	await page.unroute('**/api/v2/auth/me');

	// The same on a brand-new station, opened with the link the installer ended with; and with the
	// address typed by hand, the code is asked for.
	await page.route('**/api/v2/auth/me', async (route) => {
		const answer = await route.fetch();
		await route.fulfill({ response: answer, json: { ...(await answer.json()), setup_needed: true, demo: false, moved: false, old_app: null } });
	});
	for (const code of ['ABCD-2345', '']) {
		await page.goto('about:blank');
		await page.goto(code ? `/setup#code=${code}` : '/setup');
		await settled(page);
		await expect(page).toHaveURL(/[/]setup$/);
		await expect(page.getByRole('heading', { name: 'Let’s put your yard on the air.' })).toBeVisible();
		await page.getByRole('button', { name: 'Begin' }).click();
		await expect(page.getByLabel('Setup code')).toHaveValue(code);
		await expect(page.getByLabel(code ? 'Your name' : 'Setup code')).toBeFocused();
		if (!code) await expect(page.getByRole('main')).toContainText('Enter the setup code the installer showed at the end.');
	}
	await page.unroute('**/api/v2/auth/me');
	await page.request.post('/api/v2/auth/login', { data: DEMO }); // (signed in again, for what tidies up after each test)
});

test('Someone coming from BirdNET-Pi Enhanced reads its whole name wherever it is named', async ({ page, isMobile }) => {
	// (BirdNET is the model that names the birds; "BirdNET-Pi Enhanced" is the app. The two are too
	// easily taken for each other, so the app is never a bare "BirdNET-Pi". The demo stands beside
	// none: what a station beside one would say is made up here, and nothing is asked of the demo.)
	await asMoved(page, { moved: false });
	const usb = { device: 'plughw:CARD=Device,DEV=0', name: 'USB PnP Sound Device' };
	await page.route('**/api/v2/switch', (route) =>
		route.fulfill({ json: { beside: true, available: true, switched: false, under_way: false, doing: null, microphones: [usb], own: [], model: 'birdnet-3.0', last: null, port: 8390, port_80: false } })
	);
	const bare = /(?<![\w/-])BirdNET-Pi(?![\w/-]| Enhanced)/;

	await page.goto('/station/settings/advanced');
	await settled(page);
	await expect(page.getByRole('heading', { name: `Coming from ${OLD}` })).toBeVisible();
	const taking = card(page).locator('section[aria-labelledby="taking-over"]');
	await expect(taking.locator('p').first()).toContainText(`${OLD} is still in charge of the microphone and works the same as always.`);
	await expect(taking).toContainText(`compared with about 6,500 in the version ${OLD} uses`);
	await expect(taking).toContainText(`${OLD} is stopped, not removed`);
	expect(await taking.innerText(), 'the part about switching over').not.toMatch(bare);
	await taking.getByRole('button', { name: 'Switch over to Wrennie' }).click();
	const box = page.getByRole('dialog', { name: 'Switch over to Wrennie?' });
	await expect(box).toContainText(`Nothing in ${OLD} is deleted. To undo all of this, use Go back to ${OLD} on this page.`);
	expect(await box.innerText(), 'the box that asks first').not.toMatch(bare);
	await box.getByRole('button', { name: 'Cancel' }).click();
	// The other ways in say whose menus to open; a folder keeps the name it has on the disk.
	await expect(card(page)).toContainText(`In ${OLD}, open Settings → System Controls and press Backup data.`);

	// Search says it too: its group, the places in Settings, and where a thing was in the old app.
	if (isMobile) await page.getByRole('button', { name: 'Search' }).click();
	else await page.keyboard.press('Control+k');
	const find = page.getByRole('combobox', { name: /search/i });
	await expect(find).toBeFocused();
	const results = page.getByRole('listbox', { name: 'Results' });
	await find.fill('coming from');
	await expect(results.getByRole('option', { name: `Coming from ${OLD}` }).first()).toBeVisible();
	await find.fill('Species Stats');
	await expect(results.getByRole('group', { name: `From ${OLD}` })).toBeVisible();
	await expect(results.getByRole('group', { name: `From ${OLD}` })).toContainText(`“Species Stats” in ${OLD}`);
	expect(await results.innerText(), 'what search found').not.toMatch(bare);
});
