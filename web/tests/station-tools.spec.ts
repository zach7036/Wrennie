import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';
import { clearOfBars } from './bars';

// Looking after the station: pausing and starting again, the computer under it, the check-up and
// its fixes, the logs, updates, and starting over. Whatever a test changes it puts back, and what
// would restart, look something up on the internet or remove anything is answered by a stand-in
// here, so the station is left exactly as it was and nothing leaves it.

const DEMO = { name: process.env.WRENNIE_USER ?? 'demo', password: process.env.WRENNIE_PASSWORD ?? 'maple-lane' };
const NOWHERE = 'http://127.0.0.1:9';

let csrf = '';
let settingsBefore: Record<string, unknown> = {};

const get = async (page: Page, path: string) => (await page.request.get(path)).json();

test.beforeEach(async ({ page }) => {
	const answer = await page.request.post('/api/v2/auth/login', { data: DEMO });
	expect(answer.ok(), 'signing in to the demo station').toBeTruthy();
	csrf = (await answer.json()).csrf;
	settingsBefore = await get(page, '/api/v2/settings');
});

test.afterEach(async ({ page }) => {
	// Whatever a test saved (a pause, detailed logs, a microphone, how it updates): as it was.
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
	const wide = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
	expect(wide, `nothing runs off the side ${what}`).toBeLessThanOrEqual(1);
	await clearOfBars(page); // (no button judged by the sliver of it showing beside a bar's)
	const axe = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']).analyze();
	expect(
		axe.violations.filter((v) => v.impact === 'serious' || v.impact === 'critical').map((v) => `${v.id}: ${v.nodes[0]?.target.join(' ')}`),
		`accessibility ${what}`
	).toEqual([]);
}

/** Answer the station's health as if it were listening (or paused), whatever the demo is doing. */
async function pretendHealth(page: Page, change: Record<string, unknown>) {
	const real = await get(page, '/api/v2/health');
	const now = Date.now();
	const engine = {
		running: true,
		started_utc_ms: now - 3 * 3_600_000,
		updated_utc_ms: now,
		inference_ms: 14,
		model: { name: 'BirdNET', version: '2.4' },
		sources: [{ name: 'Yard', kind: 'alsa', state: 'running', message: '', lag_seconds: 1, dropped_seconds: 0, restarts: 0, last_audio_utc_ms: now }]
	};
	await page.route('**/api/v2/health', (route) => route.fulfill({ json: { ...real, status: 'ok', pause: null, engine, ...change } }));
	// The page's answer also draws on the check-up: one that found nothing, whatever the demo's own would say.
	const checkup = await get(page, '/api/v2/checkup');
	const fine = checkup.items.filter((i: { state: string }) => i.state === 'ok' || i.state === 'off');
	await page.route('**/api/v2/checkup', (route) =>
		route.fulfill({ json: { ...checkup, items: fine, counts: { ...checkup.counts, problem: 0, look: 0 }, summary: 'Everything is working' } })
	);
}

test('Station: a disk the old app keeps nearly full is said calmly, and one running out is not', async ({ page }) => {
	const GB = 1e9;
	const disk = { total_bytes: 62 * GB, free_bytes: 3.1 * GB, used_percent: 95, min_free_bytes: 4.2 * GB, low: true, when_full: 'stop' };
	const storage = page.getByRole('button', { name: /^Storage/ });
	await pretendHealth(page, { disk: { ...disk, theirs: true } });
	await page.goto('/station');
	await settled(page);
	await expect(storage).toContainText('95% used');
	await expect(storage).toContainText('3.1 GB free, which is normal while BirdNET-Pi runs the station');
	await expect(storage).not.toContainText('Short of room');
	await fitsAndReads(page, 'on Station, with the disk nearly full');

	await page.unroute('**/api/v2/health');
	await pretendHealth(page, { disk: { ...disk, theirs: false } });
	await page.reload();
	await settled(page);
	await expect(storage).toContainText('Short of room');
});

test('Station: pausing listening and starting it again', async ({ page }) => {
	await page.goto('/station');
	await settled(page);
	// The check-up and the logs are named at the top of the page.
	const top = page.getByRole('group', { name: 'Station tools' });
	await expect(top.getByRole('link', { name: 'Run a check-up' })).toHaveAttribute('href', '/station/checkup');
	await expect(top.getByRole('link', { name: 'Logs' })).toHaveAttribute('href', '/station/logs');
	const tools = page.getByRole('group', { name: 'Looking after the station' });

	// Pause: how long is asked first, starting from the shortest.
	await tools.getByRole('button', { name: 'Pause listening' }).click();
	const dialog = page.getByRole('dialog');
	await expect(dialog.getByRole('heading', { name: 'Pause listening?' })).toBeVisible();
	await expect(dialog.getByRole('radio', { name: /For an hour/ })).toBeChecked();
	await fitsAndReads(page, 'with the pause dialog open');
	await dialog.getByRole('radio', { name: /Until I start it again/ }).check();
	await dialog.getByRole('button', { name: 'Pause listening' }).click();
	await expect(dialog).toBeHidden();

	// The station is asked to hold off, and says so wherever it is asked how it is.
	await expect(tools.getByRole('button', { name: 'Listen again' })).toBeVisible();
	expect((await get(page, '/api/v2/settings')).pause).toEqual({ until_utc_ms: null });
	expect((await get(page, '/api/v2/health')).pause).toEqual({ by: 'pause', until_utc_ms: null });
	await expect(page.getByText(/paused until someone starts it again/)).toBeVisible();

	// And starts again.
	await tools.getByRole('button', { name: 'Listen again' }).click();
	await expect(tools.getByRole('button', { name: 'Pause listening' })).toBeVisible();
	expect((await get(page, '/api/v2/settings')).pause).toBeNull();
	expect((await get(page, '/api/v2/health')).pause).toBeNull();
});

test('Station: a paused station says so, and a listening one can restart its microphones', async ({ page, isMobile }) => {
	// Paused for an hour.
	const until = Date.now() + 3_600_000;
	await pretendHealth(page, { status: 'paused', pause: { by: 'pause', until_utc_ms: until } });
	await page.goto('/station');
	await settled(page);
	// The page opens with its answer: what the station is doing, said as a sentence.
	const answer = page.locator('#answer-title');
	await expect(answer).toHaveText('Listening is paused.');
	await expect(page.locator('.answer .status')).toContainText(/Nothing is recorded or counted until \d/);
	if (!isMobile) await expect(page.getByRole('navigation', { name: 'Main' }).locator('.station-state')).toHaveText('Paused');
	const tools = page.getByRole('group', { name: 'Looking after the station' });
	await expect(tools.getByRole('button', { name: 'Listen again' })).toBeVisible();
	await expect(tools.getByRole('button', { name: 'Restart listening' })).toHaveCount(0);
	await fitsAndReads(page, 'on a paused station');

	// Every microphone turned off: the way back is to turn one on.
	await page.unroute('**/api/v2/health');
	await pretendHealth(page, { status: 'paused', pause: { by: 'sources', until_utc_ms: null } });
	await page.goto('/station');
	await settled(page);
	await expect(answer).toHaveText('Nothing is listening.');
	await expect(tools.getByRole('link', { name: 'Turn a microphone on' })).toHaveAttribute('href', '/station/settings/listening');

	// Listening: its microphones and streams can be started afresh (a stand-in answers, so nothing is).
	await page.unroute('**/api/v2/health');
	await pretendHealth(page, {});
	let asked = 0;
	await page.route('**/api/v2/listening/restart', (route) => {
		asked += 1;
		return route.fulfill({ json: { restarting: true } });
	});
	await page.goto('/station');
	await settled(page);
	await expect(answer).toHaveText('Everything is working.');
	// It asks first, as pausing does, and says what stops and for how long: cancelled, nothing is asked.
	await tools.getByRole('button', { name: 'Restart listening' }).click();
	const sure = page.getByRole('dialog', { name: 'Restart listening?' });
	await expect(sure).toContainText('The station misses a few seconds of sound, but you won’t lose any detections.');
	await expect(sure).toContainText('Try this if there’s a problem with the sound');
	await fitsAndReads(page, 'asking before listening is restarted');
	await sure.getByRole('button', { name: 'Cancel' }).click();
	expect(asked).toBe(0);
	await tools.getByRole('button', { name: 'Restart listening' }).click();
	await sure.getByRole('button', { name: 'Restart listening' }).click();
	await expect(page.getByText('Every microphone and stream is restarting. This takes a few seconds.')).toBeVisible();
	await expect(sure).toHaveCount(0);
	expect(asked).toBe(1);
});

test('Station: the computer, the software and what it can’t do for itself', async ({ page, isMobile }) => {
	await page.goto('/station');
	await settled(page);

	// The computer under the station: one of the parts, its details a press away, with its versions to copy.
	const parts = page.getByRole('group', { name: 'The parts of the station' });
	await parts.getByRole('button', { name: /^The computer/ }).click();
	const system = page.getByRole('region', { name: 'The computer', exact: true });
	await expect(system.getByText('Runs on')).toBeVisible();
	const details = await get(page, '/api/v2/system');
	expect(details.versions).toMatch(/^Wrennie \d/);
	expect(details.helper).toEqual({ available: false, last: null });
	await system.getByRole('button', { name: 'Copy version info' }).click();
	// Copied, or (where the browser won't) shown to copy by hand.
	await expect(system.getByRole('button', { name: 'Copied' }).or(system.getByRole('textbox'))).toBeVisible();

	// A station that wasn't set up by the installer can't restart itself, and says so instead of offering to.
	const power = page.getByRole('region', { name: 'Restart or shut down' });
	await expect(power.getByText(/you can’t restart it from here/)).toBeVisible();
	await expect(power.getByRole('button', { name: 'Shut down' })).toHaveCount(0);
	await parts.getByRole('button', { name: /^Updates/ }).click();
	const software = page.getByRole('region', { name: 'Updates', exact: true });
	const refused = await page.request.post('/api/v2/power', { data: { action: 'reboot' }, headers: { 'X-CSRF-Token': csrf } });
	expect(refused.status()).toBe(409);

	// Looking for a newer version (a stand-in answers: the station asks nobody).
	const state = await get(page, '/api/v2/update');
	expect(state.latest.available).toBe(false);
	await page.route('**/api/v2/update/check', (route) =>
		route.fulfill({
			json: { ...state, latest: { version: '99.0.0', published: null, url: `${NOWHERE}/notes`, checked_utc_ms: Date.now(), error: null, available: true } }
		})
	);
	await software.getByRole('button', { name: 'Check for updates' }).click();
	await expect(software.getByText(/Wrennie 99\.0\.0 is out\. This station wasn’t set up with Wrennie’s installer/)).toBeVisible();
	const notice = page.locator('.notice');
	await expect(notice).toContainText('Wrennie 99.0.0 is out.');
	await expect(notice.getByRole('link', { name: 'What’s new' })).toHaveAttribute('href', `${NOWHERE}/notes`);
	// (The menu down the side marks it too; a phone has no menu, and says it on this page.)
	const dot = page.getByRole('navigation', { name: 'Main' }).getByRole('img', { name: 'An update is available' });
	if (!isMobile) await expect(dot).toBeVisible();
	await fitsAndReads(page, 'with an update out');

	// "Not now" puts that version aside in this browser: no notice, no dot.
	await notice.getByRole('button', { name: 'Not now' }).click();
	await expect(notice).toBeHidden();
	await expect(dot).toHaveCount(0);
});

test('An update that was undone: why, and whether it is tried again', async ({ page }) => {
	// Made up in what the page is told: nothing is installed here.
	const real = await get(page, '/api/v2/update');
	const latest = { ...real.latest, version: '99.1.0', available: true, error: null, checked_utc_ms: Date.now() - 3_600_000 };
	const status = { state: 'rolled back', version: '99.1.0', back_to: real.version, why: 'sound', at_utc_ms: Date.now() - 3_600_000 };
	let state: Record<string, unknown> = { ...real, installed: true, check: true, automatic: true, latest, status, failed_here: true };
	await page.route('**/api/v2/update', (route) => (route.request().method() === 'GET' ? route.fulfill({ json: state }) : route.fallback()));
	await page.goto('/station#software'); // (with the Updates card open)
	await settled(page);
	const notice = page.locator('.notice').filter({ hasText: 'Wrennie 99.1.0 is out.' });
	await expect(notice).toContainText(`This station runs ${real.version}.`);
	await expect(notice).not.toContainText('tonight');
	const said = page.locator('p').filter({ hasText: 'The last update, to 99.1.0,' });
	await expect(said).toContainText('didn’t get any sound from your microphone or camera, so the station went back to the old version.');
	await expect(said).toContainText('The station won’t install 99.1.0 again by itself, but you can try it again with the button below.');
	await expect(said).not.toContainText('isn’t the cause');
	await expect(page.getByRole('button', { name: 'Update to 99.1.0' })).toBeEnabled();
	await fitsAndReads(page, 'on Station with an update that was undone');

	// The old version heard nothing either: not the update's doing, and it is tried again.
	state = { ...state, status: { ...status, old_too: true }, failed_here: false };
	await page.reload();
	await expect(notice).toContainText('will install the new one tonight');
	await expect(said).toContainText('That one didn’t get any sound either, so the update isn’t the cause.');
	await expect(said).toContainText('The station will install it tonight.');

	// One that came out today is installed once it has been out for a day; pressing Update now doesn't wait.
	state = { ...state, held: true };
	await page.reload();
	await expect(notice).toContainText('will install the new one overnight, once it has been out for a day.');
	await expect(said).toContainText('The station will install it overnight, once it has been out for a day.');
	await expect(notice.getByRole('button', { name: 'Update now' })).toBeEnabled();
	state = { ...state, held: false };

	// A backup waits to be restored: that is finished or canceled first, and pressing anyway says so.
	state = { ...state, status: null, restore_waits: true };
	const why = 'You chose to restore a backup, and it’s waiting for Wrennie to restart. Finish or cancel the restore in Settings → Backups, then update.';
	await page.route('**/api/v2/update', (route) => (route.request().method() === 'POST' ? route.fulfill({ status: 409, json: { detail: why } }) : route.fallback()));
	await page.reload();
	await expect(notice).toContainText('This station runs');
	await expect(notice).not.toContainText('tonight');
	const line = page.locator('.say-line').filter({ hasText: 'Wrennie 99.1.0 is out.' });
	await expect(line).toContainText('You chose to restore a backup, so finish or cancel the restore in Settings → Backups first.');
	await expect(line).not.toContainText('tonight');
	await page.getByRole('button', { name: 'Update to 99.1.0' }).click();
	await expect(page.getByText(why)).toBeVisible();
	await fitsAndReads(page, 'on Station with an update that waits for a restore');
});

test('Station: its parts stand on one line, Settings beside what restarts it, and Appearance a press away', async ({ page, isMobile }) => {
	test.skip(isMobile, 'on a phone the boxes stand one under another');
	await page.setViewportSize({ width: 1536, height: 734 });
	await page.goto('/station');
	await settled(page);
	const right = (b: { x: number; width: number }) => b.x + b.width;
	const foot = (b: { y: number; height: number }) => b.y + b.height;
	// The parts people check (the microphone, BirdNET, storage, the computer, updates): all on one
	// line, so none is left on a row by itself.
	const parts = page.getByRole('group', { name: 'The parts of the station' }).getByRole('button');
	await expect(parts).toHaveCount(5);
	await expect(parts.filter({ hasText: 'Updates' })).toHaveCount(1);
	const tops = await parts.evaluateAll((all) => all.map((e) => Math.round(e.getBoundingClientRect().y)));
	expect(Math.max(...tops) - Math.min(...tops), 'the parts start on one line').toBeLessThanOrEqual(1);
	// Settings: under them, on the left. What restarts or shuts the station down stands apart,
	// beside it, with Privacy under that.
	const box = async (name: string) => (await page.getByRole('region', { name, exact: true }).boundingBox())!;
	const [settings, power, privacy] = [await box('Settings'), await box('Restart or shut down'), await box('Privacy')];
	expect(settings.y, 'Settings comes under the parts').toBeGreaterThan(Math.max(...tops));
	expect(Math.abs(power.y - settings.y), 'Restart starts level with Settings').toBeLessThanOrEqual(1);
	expect(power.x, 'to its right').toBeGreaterThanOrEqual(right(settings));
	expect(privacy.y, 'Privacy comes under Restart').toBeGreaterThanOrEqual(foot(power));
	expect(Math.abs(privacy.x - power.x), 'in the same column').toBeLessThanOrEqual(1);
	// Appearance is a row of Settings like every other settings page, saying what is set now...
	const rows = page.getByRole('region', { name: 'Settings', exact: true }).getByRole('link');
	await expect(rows.filter({ hasText: 'Appearance & units' })).toHaveAttribute('href', '/station/settings/appearance');
	await expect(rows.filter({ hasText: 'Your account' })).toHaveAttribute('href', '/station/settings/account');
	await fitsAndReads(page, 'on Station');
	// ...and your own light or dark is in the menu under your initial, on every page.
	const you = page.getByRole('button', { name: /^You/ });
	await you.click();
	await expect(page.getByRole('group', { name: 'Appearance' })).toBeVisible();
	await you.click();
});

test('Check-up: what needs seeing to comes first, and a fix is one press', async ({ page }) => {
	await page.goto('/station/checkup');
	await settled(page);
	await expect(page.getByRole('heading', { level: 1 })).toHaveText(/Everything is working|Not listening yet|worth a look|attention/);
	await expect(page.getByRole('heading', { name: 'The last bird' })).toBeVisible();
	await expect(page.getByRole('heading', { name: 'Disk space' })).toBeVisible();
	await fitsAndReads(page, 'on the check-up');

	// The file to send when asking for help: a zip, with nothing in it that says where the station is.
	const link = page.getByRole('link', { name: 'Download a diagnostics file' });
	await expect(link).toHaveAttribute('href', '/api/v2/diagnostics.zip');
	const file = await page.request.get('/api/v2/diagnostics.zip');
	expect(file.ok()).toBeTruthy();
	expect(file.headers()['content-type']).toContain('zip');
	expect((await file.body()).subarray(0, 2).toString()).toBe('PK');

	// A check-up with something wrong and something worth a look (stand-ins: the demo is left alone).
	const real = await get(page, '/api/v2/checkup');
	const items = [
		{ key: 'source:Roof', title: 'Roof', state: 'problem', text: 'This stream isn’t giving any sound: Connection refused. The station keeps trying.', fix: { name: 'restart-listening', label: 'Restart listening' }, link: { href: '/station/settings/listening', label: 'Its settings' } },
		{ key: 'weather', title: 'Weather', state: 'look', text: 'The last look-up didn’t work: no answer.', fix: { name: 'weather', label: 'Try again now' }, link: null },
		...real.items.filter((i: { state: string }) => i.state === 'ok').slice(0, 2)
	];
	await page.route('**/api/v2/checkup', (route) =>
		route.fulfill({ json: { ...real, items, counts: { problem: 1, look: 1, ok: 2, off: 0 }, summary: '1 thing needs attention' } })
	);
	const pressed: string[] = [];
	await page.route('**/api/v2/checkup/fix/*', (route) => {
		const name = route.request().url().split('/').pop() ?? '';
		pressed.push(name);
		return route.fulfill({ json: { fix: name, said: 'The weather will update in a few seconds.' } });
	});
	await page.getByRole('button', { name: 'Check again' }).click();
	await expect(page.getByRole('heading', { level: 1 })).toHaveText('1 thing needs attention.');
	const groups = page.locator('section.group h2');
	await expect(groups).toHaveText(['Needs attention', 'Worth a look', 'Working']);
	await expect(page.getByRole('link', { name: 'Its settings' })).toHaveAttribute('href', '/station/settings/listening');
	await page.getByRole('button', { name: 'Try again now' }).click();
	await expect(page.getByText('The weather will update in a few seconds.')).toBeVisible();
	expect(pressed).toEqual(['weather']);
	await fitsAndReads(page, 'on a check-up with things to fix');
});

test('Logs: reading, finding, and writing more of them', async ({ page }) => {
	await page.goto('/station/logs');
	await settled(page);
	await expect(page.getByRole('heading', { level: 1, name: 'Logs' })).toBeVisible();
	const lines = page.locator('table.lines tbody tr');
	await expect(lines.first()).toBeVisible(); // a running station has always written something
	await expect(page.getByRole('link', { name: 'Download' })).toHaveAttribute('href', '/api/v2/logs.txt');
	const text = await page.request.get('/api/v2/logs.txt');
	expect(text.ok()).toBeTruthy();
	expect(text.headers()['content-disposition']).toMatch(/attachment; filename="wrennie-logs-/);
	await fitsAndReads(page, 'on the logs');

	// Finding: only the lines with the words in them; none, said plainly.
	const find = page.getByRole('searchbox', { name: 'Find in the logs' });
	await find.fill('nothing-was-ever-written-like-this');
	await expect(page.getByText('No line has “nothing-was-ever-written-like-this” in it.')).toBeVisible();
	await find.fill('');
	await expect(lines.first()).toBeVisible();
	const errors = page.getByRole('group', { name: 'Which lines to show' }).getByRole('button', { name: 'Errors', exact: true });
	await errors.click();
	await expect(errors).toHaveAttribute('aria-pressed', 'true');

	// Detailed logs: one switch, taking effect at once.
	const detailed = page.getByRole('checkbox', { name: 'Detailed logs' });
	await expect(detailed).not.toBeChecked();
	await detailed.check();
	await expect.poll(async () => (await get(page, '/api/v2/settings')).detailed_logs).toBe(true);
	expect((await get(page, '/api/v2/logs')).detailed).toBe(true);
	await detailed.uncheck();
	await expect.poll(async () => (await get(page, '/api/v2/settings')).detailed_logs).toBe(false);
});

test('Settings: the BirdNET model says what it is, what is missing and what the button does', async ({ page }) => {
	// (The demo listens with test tones and needs no BirdNET: what a real station would answer is
	// made up here, and nothing is downloaded.)
	const about = { origin: 'the model’s own release', license: 'Apache 2.0', makers: 'its makers' };
	const files = (size: 'full' | 'light', beside: boolean, state: 'missing' | 'ready') => {
		const audio = size === 'light' ? 70_887_084 : 172_332_864;
		return {
			model: 'birdnet-3.0',
			size,
			beside,
			ready: state === 'ready',
			files: [
				{ path: 'audio-model.tflite', size: audio, state },
				{ path: 'labels.csv', size: 8_007_144, state }
			],
			total_bytes: audio + 8_007_144,
			download_bytes: state === 'ready' ? 0 : audio + 8_007_144,
			runtime: true,
			...about,
			install: { running: false } as Record<string, unknown>
		};
	};
	let answer = files('full', false, 'missing');
	const asked: string[] = [];
	await page.route('**/api/v2/models', (route) => route.fulfill({ json: answer }));
	await page.route('**/api/v2/models/install', (route) => {
		asked.push(route.request().method());
		answer = { ...answer, install: { running: true, done_bytes: 71_400_000, total_bytes: answer.total_bytes, file: 'audio-model.tflite' } };
		return route.fulfill({ status: 202, json: answer });
	});
	await page.goto('/station/settings/advanced');
	await settled(page);
	const birdnet = page.getByRole('region', { name: 'The BirdNET model' });

	// Not here yet: what that means comes first, then what the button does, then the button.
	await expect(birdnet).toContainText('BirdNET is the model that identifies every bird this station hears by its songs and calls.');
	await expect(birdnet).toContainText('BirdNET hasn’t been downloaded yet, so Wrennie can’t identify any birds.');
	await expect(birdnet).toContainText('The installer usually does this, but it hasn’t been done here yet.');
	await expect(birdnet).toContainText('Press the button and Wrennie will download BirdNET from its makers (180 MB), check it and start listening.');
	await expect(birdnet).toContainText('You only need to do this once. After that, it works without the internet.');
	await expect(birdnet).not.toContainText('light version');
	await expect(birdnet).not.toContainText('your BirdNET-Pi');
	const download = birdnet.getByRole('button', { name: 'Download BirdNET (180 MB)' });
	await expect(download).toBeVisible();
	await fitsAndReads(page, 'on Advanced, with BirdNET still to download');

	// Pressing it: how far along it is, and that nothing more is asked.
	await download.click();
	await expect(birdnet).toContainText('Downloading BirdNET… 71.4 MB of 180 MB', { timeout: 15_000 });
	await expect(birdnet).toContainText('Listening starts automatically when the download is done.');
	await expect(birdnet.getByRole('button')).toHaveCount(0);
	expect(asked).toEqual(['POST']);

	// Here: said plainly, with nothing left to press.
	answer = files('full', false, 'ready');
	await page.reload();
	await settled(page);
	await expect(birdnet).toContainText('BirdNET+ V3.0 is downloaded and checked (180 MB).');
	await expect(birdnet).toContainText('There’s nothing more to do.');
	await expect(birdnet.getByRole('button')).toHaveCount(0);

	// Beside a BirdNET-Pi, on a small computer: BirdNET-Pi's own, older BirdNET is told from the newer
	// one there is to download, and the light build is named before it is downloaded and after.
	answer = files('light', true, 'missing');
	await page.reload();
	await settled(page);
	await expect(birdnet).toContainText('The newer BirdNET that Wrennie uses hasn’t been downloaded yet, so Wrennie can’t identify any birds.');
	await expect(birdnet).toContainText('BirdNET-Pi also uses BirdNET, but an older version.');
	await expect(birdnet).toContainText('Wrennie uses the newer BirdNET+ V3.0, so it needs its own download. The one in BirdNET-Pi isn’t changed.');
	await expect(birdnet).toContainText('This computer will get the light version. It’s less than half the size of the full one and faster, but a little less certain of what it hears');
	await expect(birdnet.getByRole('button', { name: 'Download BirdNET (78.9 MB)' })).toBeVisible();
	await fitsAndReads(page, 'on Advanced, with the light build still to download');
	answer = files('light', true, 'ready');
	await page.reload();
	await settled(page);
	await expect(birdnet).toContainText('BirdNET+ V3.0, light version, is downloaded and checked (78.9 MB).');
});

test('Settings: a microphone’s side, how the station updates, and starting over', async ({ page }) => {
	// Listening: which side of a stereo microphone to listen to.
	await page.goto('/station/settings/listening');
	await settled(page);
	await page.getByRole('button', { name: 'Add a microphone' }).click();
	const side = page.getByRole('combobox', { name: 'Listen to' }).last();
	await expect(side).toHaveValue('mix');
	await side.selectOption('left');
	await page.getByRole('button', { name: 'Save changes' }).click();
	await expect.poll(async () => ((await get(page, '/api/v2/settings')).sources as { channel: string }[]).at(-1)?.channel).toBe('left');
	await fitsAndReads(page, 'on Listening with a microphone');

	// Advanced: looking for newer versions, and installing them by itself.
	await page.goto('/station/settings/advanced');
	await settled(page);
	const updates = page.getByRole('region', { name: 'Updates' });
	await expect(updates.getByRole('checkbox', { name: 'Look for a newer version every night' })).toBeChecked();
	const automatic = updates.getByRole('checkbox', { name: 'Install updates automatically' });
	await expect(automatic).toBeChecked(); // (as a station comes)
	await automatic.uncheck();
	await page.getByRole('button', { name: 'Save changes' }).click();
	await expect.poll(async () => (await get(page, '/api/v2/settings')).updates).toEqual({ check: true, automatic: false });
	await automatic.check();
	await page.getByRole('button', { name: 'Save changes' }).click();
	await expect.poll(async () => (await get(page, '/api/v2/settings')).updates).toEqual({ check: true, automatic: true });
	// A station that doesn't look can't install either.
	await updates.getByRole('checkbox', { name: 'Look for a newer version every night' }).uncheck();
	await expect(automatic).toBeDisabled();
	await page.getByRole('button', { name: 'Save changes' }).click();
	await expect.poll(async () => (await get(page, '/api/v2/settings')).updates).toEqual({ check: false, automatic: false });

	// Backups: starting over asks for the words, and nothing happens without them.
	const before = await get(page, '/api/v2/start-over');
	await page.goto('/station/settings/backups');
	await settled(page);
	const over = page.getByRole('region', { name: 'Start over' });
	await over.getByRole('button', { name: 'Start over…' }).click();
	await expect(over.getByText('Starting over will delete:')).toBeVisible();
	const go = over.getByRole('button', { name: 'Delete everything and start over' });
	await expect(go).toBeDisabled();
	await over.getByLabel('To delete everything, type “start over”').fill('start');
	await expect(go).toBeDisabled();
	await fitsAndReads(page, 'on Backups, asked about starting over');
	await over.getByRole('button', { name: 'Cancel' }).click();
	await expect(go).toHaveCount(0);
	const refused = await page.request.post('/api/v2/start-over', { data: { confirm: 'yes' }, headers: { 'X-CSRF-Token': csrf } });
	expect(refused.status()).toBe(422);
	expect((await get(page, '/api/v2/start-over')).detections).toBe(before.detections);
});

test('A microphone that gives only silence is said so, on the Station page and on Live', async ({ page }) => {
	const now = Date.now();
	const heard = (more: Record<string, unknown>) => ({ name: 'Yard', kind: 'alsa', state: 'running', message: '', lag_seconds: 1, dropped_seconds: 0, restarts: 0, last_audio_utc_ms: now, ...more });
	const engine = (sources: Record<string, unknown>[]) => ({ running: true, started_utc_ms: now - 3 * 3_600_000, updated_utc_ms: now, inference_ms: 14, model: { name: 'BirdNET', version: '3.0' }, sources });
	await pretendHealth(page, { engine: engine([heard({ silent_minutes: 14 })]) });
	await page.goto('/station');
	await settled(page);
	await expect(page.locator('#answer-title')).toHaveText('Listening, with a problem.');
	const microphone = page.getByRole('button', { name: /^Microphone/ });
	await expect(microphone).toContainText('Only silence');
	if ((await microphone.getAttribute('aria-expanded')) === 'false') await microphone.click();
	await expect(page.getByText('Connected, only silence for 14 minutes')).toBeVisible();
	await fitsAndReads(page, 'with a silent microphone');

	await page.goto('/live');
	await settled(page);
	const card = page.getByRole('region', { name: 'The microphone' });
	await expect(card).toContainText('Connected, but it has given only silence for 14 minutes');
	await expect(card).not.toContainText('Capturing sound');

	// One that gives sound has nothing said of it.
	await page.unroute('**/api/v2/health');
	await pretendHealth(page, { engine: engine([heard({ silent_minutes: null })]) });
	await page.goto('/station');
	await settled(page);
	await expect(page.getByText('Everything is working.')).toBeVisible();
	await expect(microphone).toContainText('Healthy');
});

test('Settings → Listening: the connected microphones by name, and a bird that two of them hear', async ({ page }) => {
	const usb = { device: 'plughw:CARD=Device,DEV=0', name: 'USB PnP Sound Device' };
	const twin = { device: 'plughw:CARD=Device_1,DEV=0', name: 'USB PnP Sound Device' };
	const own = { device: 'plughw:CARD=PCH,DEV=0', name: 'HD Audio' };
	let connected = [usb, own];
	await page.route('**/api/v2/settings/microphones', (route) => route.fulfill({ json: { microphones: connected, automatic: connected[0] ?? null } }));
	const { revision, applied_revision: _applied, ...settings } = await get(page, '/api/v2/settings');
	const mic = (name: string, device: string) => ({ name, kind: 'alsa', device, url: '', enabled: true, delay_s: 0, channel: 'mix' });
	const put = await page.request.put('/api/v2/settings', { data: { revision, settings: { ...settings, sources: [mic('Yard', 'default'), mic('Pond', 'plughw:CARD=Gone,DEV=0')] } }, headers: { 'X-CSRF-Token': csrf } });
	expect(put.ok(), await put.text()).toBeTruthy();
	await page.goto('/station/settings/listening');
	await settled(page);

	const cards = page.locator('article.source');
	const pick = (n: number) => cards.nth(n).getByRole('combobox', { name: /^Which microphone/ });
	const names = (n: number) => pick(n).getByRole('option');
	const chosen = (n: number) => pick(n).locator('option:checked');
	await expect(names(0)).toHaveText(['Automatic (USB PnP Sound Device)', 'USB PnP Sound Device', 'HD Audio', 'Another device…']);
	await expect(chosen(0)).toHaveText('Automatic (USB PnP Sound Device)');
	// One that isn't connected now stays chosen, and says so.
	await expect(chosen(1)).toHaveText('Gone (not connected)');
	await expect(cards.nth(1).getByLabel('Device name')).toHaveCount(0);
	await fitsAndReads(page, 'on Listening with two microphones');

	// Plugged in just now: two of the same make are told apart.
	connected = [usb, twin, own];
	await cards.first().getByRole('button', { name: 'Look for microphones again' }).click();
	await expect(names(0)).toHaveText(['Automatic (USB PnP Sound Device)', 'USB PnP Sound Device (Device)', 'USB PnP Sound Device (Device_1)', 'HD Audio', 'Another device…']);
	await pick(1).selectOption({ label: 'USB PnP Sound Device (Device_1)' });
	await expect(names(1).filter({ hasText: 'Gone' })).toHaveCount(0);

	// A sound setup of one's own is typed in, and is there again when the page is opened later.
	await pick(0).selectOption({ label: 'Another device…' });
	const typed = cards.first().getByLabel('Device name');
	await expect(typed).toHaveValue('default');
	await typed.fill('dsnoop:CARD=Device');
	await expect(chosen(0)).toHaveText('Another device…');
	await fitsAndReads(page, 'on Listening with a device typed in');

	// Two that listen: whether a bird that both hear counts once.
	const together = page.getByRole('checkbox', { name: /Count a bird once when two microphones hear it/ });
	await expect(together).toBeChecked();
	await cards.nth(1).getByRole('checkbox', { name: 'Listen to Pond' }).uncheck();
	await expect(together, 'with one that listens there is nothing to ask').toHaveCount(0);
	await cards.nth(1).getByRole('checkbox', { name: 'Listen to Pond' }).check();
	await together.uncheck();
	await expect(page.getByText('a bird that two microphones hear at the same time will count twice.')).toBeVisible();
	await page.getByRole('button', { name: 'Save changes' }).click();
	await expect.poll(async () => (await get(page, '/api/v2/settings')).detection.count_together).toBe(false);
	expect((await get(page, '/api/v2/settings')).sources.map((s: { device: string }) => s.device)).toEqual(['dsnoop:CARD=Device', twin.device]);
	await page.reload();
	await settled(page);
	await expect(chosen(0)).toHaveText('Another device…');
	await expect(typed).toHaveValue('dsnoop:CARD=Device');
	await expect(chosen(1)).toHaveText('USB PnP Sound Device (Device_1)');

	// None connected: said plainly.
	connected = [];
	await page.reload();
	await settled(page);
	await expect(cards.nth(1)).toContainText('No microphone is connected to the station.');
	await expect(chosen(1)).toHaveText('Device_1 (not connected)');
});

test('Settings → Listening: the microphones come before the streams', async ({ page }) => {
	// (A station that ran beside BirdNET-Pi Enhanced keeps its stream, turned off, from before it had a
	// microphone. Its owner pressed the stream's "Test it" for the microphone's, 2027-01-01.)
	const { revision, applied_revision: _applied, ...settings } = await get(page, '/api/v2/settings');
	const stream = { name: 'BirdNET-Pi', kind: 'stream', device: 'default', url: 'http://127.0.0.1:8000/stream', enabled: false, delay_s: 0, channel: 'mix' };
	const mic = { name: 'Yard', kind: 'alsa', device: 'default', url: '', enabled: true, delay_s: 0, channel: 'mix' };
	const put = await page.request.put('/api/v2/settings', { data: { revision, settings: { ...settings, sources: [stream, mic] } }, headers: { 'X-CSRF-Token': csrf } });
	expect(put.ok(), await put.text()).toBeTruthy();
	let tested: { kind: string; name: string } | null = null;
	await page.route('**/api/v2/settings/sources/test', (route) => {
		tested = route.request().postDataJSON().source;
		return route.fulfill({ json: { ok: true, seconds: 3, level_db: -42, peak_db: -20, message: 'This microphone is working. Wrennie is listening to it now.', detail: null } });
	});
	await page.goto('/station/settings/listening');
	await settled(page);

	const cards = page.locator('article.source');
	const names = () => cards.evaluateAll((all) => all.map((card) => card.querySelector('input:not([type=checkbox])')).map((name) => (name as HTMLInputElement).value));
	await expect(cards).toHaveCount(2);
	expect(await names()).toEqual(['Yard', 'BirdNET-Pi']);
	const save = page.getByRole('button', { name: 'Save changes' });
	await expect(save, 'nothing was changed by opening the page').toHaveCount(0);
	await page.getByRole('button', { name: 'Test it' }).first().click();
	await expect(cards.first().getByRole('status')).toContainText('This microphone is working. Wrennie is listening to it now.');
	expect(tested).toMatchObject({ kind: 'alsa', name: 'Yard' });
	await fitsAndReads(page, 'on Listening with a microphone and a stream');

	// Another one goes with the others of its kind, and is brought into view.
	await page.getByRole('button', { name: 'Add a microphone' }).click();
	await expect(cards).toHaveCount(3);
	expect(await names()).toEqual(['Yard', 'Microphone', 'BirdNET-Pi']);
	await expect(cards.nth(1).getByLabel('Name', { exact: true })).toBeInViewport();

	// What is wrong with one is said on that one, and they are saved in the order they had.
	await cards.nth(2).getByLabel('Address').fill('');
	await save.click();
	await expect(cards.nth(2).locator('.form-error')).toBeVisible();
	await expect(cards.first().locator('.form-error')).toHaveCount(0);
	await cards.nth(2).getByLabel('Address').fill(stream.url);
	await save.click();
	await expect.poll(async () => (await get(page, '/api/v2/settings')).sources.map((s: { name: string }) => s.name)).toEqual(['BirdNET-Pi', 'Yard', 'Microphone']);
	expect(await names()).toEqual(['Yard', 'Microphone', 'BirdNET-Pi']);
});

test('Files that couldn’t be removed are said so', async ({ page }) => {
	const real = await get(page, '/api/v2/start-over');
	await page.route('**/api/v2/start-over', (route) =>
		route.request().method() === 'GET' ? route.fallback() : route.fulfill({ json: { ...real, detections: 12, recordings: 5, other_recordings: 0, bytes: 9e6, stuck_bytes: 2e6 } })
	);
	await page.goto('/station/settings/backups');
	await settled(page);
	const over = page.getByRole('region', { name: 'Start over' });
	await over.getByRole('button', { name: 'Start over…' }).click();
	await over.getByLabel('To delete everything, type “start over”').fill('start over');
	await over.getByRole('button', { name: 'Delete everything and start over' }).click();
	await expect(over.getByRole('status')).toContainText('Some recording files (2.0 MB) couldn’t be removed from the disk. Wrennie will try again the next time it starts.');
});
