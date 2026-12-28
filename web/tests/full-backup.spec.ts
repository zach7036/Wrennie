import fs from 'node:fs';
import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';
import { clearOfBars } from './bars';

// The full backup, with recordings: downloaded as it is made, and sent back to be restored. The
// restore itself only happens when Wrennie restarts, and here it is always called off first: the
// demo station is left exactly as it was, with nothing waiting.

const DEMO = { name: process.env.WRENNIE_USER ?? 'demo', password: process.env.WRENNIE_PASSWORD ?? 'maple-lane' };

let csrf = '';

const get = async (page: Page, path: string) => (await page.request.get(path)).json();

test.beforeEach(async ({ page }) => {
	const answer = await page.request.post('/api/v2/auth/login', { data: DEMO });
	expect(answer.ok(), 'signing in to the demo station').toBeTruthy();
	csrf = (await answer.json()).csrf;
});

test.afterEach(async ({ page }) => {
	// Nothing is left waiting to be restored, whatever happened.
	await page.request.delete('/api/v2/backups/restore', { headers: { 'X-CSRF-Token': csrf } });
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

test('Backups: recordings that only play from the old station are named as not in a full backup', async ({ page }) => {
	let linked = 1204;
	await page.route('**/api/v2/backups', async (route) => {
		const real = await (await route.fetch()).json();
		return route.fulfill({ json: { ...real, full: { bytes: 5.2e8, recordings: 312, linked, linked_bytes: 1.94e9, downloading: false } } });
	});
	await page.goto('/station/settings/backups');
	await settled(page);
	const everything = page.getByRole('region', { name: 'Everything, with recordings' });
	await expect(everything).toContainText('with 312 recordings');
	await expect(everything.locator('.left-out')).toContainText(/1,204 recordings from BirdNET-Pi( Enhanced)? aren’t in it/);
	await fitsAndReads(page, 'on Backups with recordings left out');
	await everything.getByRole('link', { name: 'Settings → Advanced' }).click();
	await expect(page.getByRole('heading', { name: /^Coming from BirdNET-Pi/ })).toBeInViewport();

	// A station with none of those isn't told about any.
	linked = 0;
	await page.goto('/station/settings/backups');
	await expect(everything).toContainText('with 312 recordings');
	await expect(everything.locator('.left-out')).toHaveCount(0);
});

test('Backups: everything with recordings comes down as one file, and goes back up to be restored', async ({ page }) => {
	const before = await get(page, '/api/v2/backups');
	expect(before.restore_pending).toBeNull();
	const heard = (await get(page, '/api/v2/now')).today;

	await page.goto('/station/settings/backups');
	await settled(page);
	const everything = page.getByRole('region', { name: 'Everything, with recordings' });
	await expect(everything).toContainText(`${new Intl.NumberFormat('en-US').format(before.full.recordings)} recording`);

	// The whole station as an ordinary .tar, made as it downloads.
	const saving = page.waitForEvent('download');
	await everything.getByRole('link', { name: 'Download a full backup' }).click();
	const file = await saving;
	expect(file.suggestedFilename()).toMatch(/^wrennie-full-\d{8}-\d{6}\.tar$/);
	const path = await file.path();
	const tar = fs.readFileSync(path);
	expect(tar.subarray(0, 13).toString()).toBe('manifest.json'); // a tar begins with its first file's name
	expect(tar.length % 512).toBe(0);
	const manifest = JSON.parse(tar.subarray(512, 512 + parseInt(tar.subarray(124, 135).toString(), 8)).toString());
	expect(manifest.kind).toBe('full');
	expect(Object.keys(manifest.files)).toContain('wrennie.db');

	// Something that isn't a backup is refused, and nothing is left waiting.
	const restore = page.getByRole('region', { name: 'Restore from a file' });
	await restore.locator('input[type=file]').setInputFiles({ name: 'holiday.tar', mimeType: 'application/x-tar', buffer: Buffer.from('not a backup at all '.repeat(100)) });
	await expect(page.getByRole('alert')).toContainText('isn’t a full backup made by Wrennie');
	expect((await get(page, '/api/v2/backups')).restore_pending).toBeNull();

	// The real one is checked as it arrives. What it holds is said where it was sent from, and nothing waits for a restart.
	const sent = async () => {
		await restore.locator('input[type=file]').setInputFiles(path);
		await expect(offered).toContainText('Full backup of ', { timeout: 30_000 });
	};
	const offered = restore.getByRole('group', { name: 'The backup you uploaded' });
	const count = new Intl.NumberFormat('en-US').format(before.full.recordings);
	await sent();
	await expect(page.getByRole('alert')).toHaveCount(0);
	await expect(offered).toBeFocused();
	await expect(offered).toContainText(`It has ${count} recordings. If you restore it, they’ll replace the ${count} recordings on the station now.`);
	const seen = await get(page, '/api/v2/backups');
	expect(seen.restore_pending).toBeNull();
	// Every recording is in it and whole, so nothing is said of any; and what becomes of the passwords is said.
	expect([seen.restore_offered.missing, seen.restore_offered.damaged, seen.restore_offered.linked]).toEqual([0, 0, 0]);
	await expect(offered).not.toContainText(/missing|damaged/);
	await expect(offered).toContainText('This backup doesn’t contain passwords. The station keeps its own for cameras and alerts that are the same in the backup.');
	await fitsAndReads(page, 'on Backups with a backup to decide on');
	const waiting = page.locator('#restore-waiting');
	await expect(waiting).toHaveCount(0);

	// Not wanted after all: it goes, and nothing has changed.
	await offered.getByRole('button', { name: 'Don’t restore' }).click();
	await expect(offered).toHaveCount(0);
	expect((await get(page, '/api/v2/backups')).restore_offered).toBeNull();

	// Wanted: now it waits for a restart, and still nothing has changed.
	await sent();
	await offered.getByRole('button', { name: 'Restore this backup' }).click();
	await expect(offered).toHaveCount(0);
	await expect(waiting).toBeInViewport();
	await expect(waiting).toContainText('Restart Wrennie to finish restoring the full backup');
	await expect(waiting).toContainText('The station’s current recordings will be replaced');
	const staged = await get(page, '/api/v2/backups');
	expect(staged.restore_pending).toBe('full');
	expect(staged.restore_full.recordings).toBe(before.full.recordings);
	// A file that is no good doesn't undo that choice.
	await restore.locator('input[type=file]').setInputFiles({ name: 'holiday.tar', mimeType: 'application/x-tar', buffer: Buffer.from('not a backup at all '.repeat(100)) });
	await expect(restore.getByRole('alert')).toContainText('isn’t a full backup made by Wrennie');
	await expect(waiting).toBeVisible();
	expect((await get(page, '/api/v2/now')).today).toEqual(heard);
	await fitsAndReads(page, 'on Backups with a full backup waiting');

	// Thought better of: nothing is restored, and what was sent is removed.
	await waiting.getByRole('button', { name: 'Don’t restore' }).click();
	await expect(waiting).toHaveCount(0);
	expect((await get(page, '/api/v2/backups')).restore_pending).toBeNull();
});

test('Before a restore: the recordings a backup is missing, and whether it contains passwords', async ({ page }) => {
	// Made up in what the page is told: nothing of the demo's is staged or restored.
	const real = await get(page, '/api/v2/backups');
	const item = (name: string, reason: string, passwords: boolean | null) => ({ name, reason, passwords, bytes: 31_000_000, created_utc_ms: Date.UTC(2026, 11, 20, 9, 15) });
	const items = [
		item('wrennie-update-20261220-091500.tar.gz', 'update', true),
		item('wrennie-daily-20261219-091500.tar.gz', 'daily', false),
		item('wrennie-upload-20261218-091500.tar.gz', 'upload', null)
	];
	const full = { kind: 'full', created: '20261220-141500', station: 'Maple Lane', recordings: 1200, bytes: 9_000_000_000, secrets: false, missing: 3, linked: 12 };
	let state: Record<string, unknown> = { items, secrets: true, restore_pending: 'full', restore_full: full, restore_problem: null, restore_offered: null };
	await page.route('**/api/v2/backups', (route) => (route.request().method() === 'GET' ? route.fulfill({ json: { ...real, ...state } }) : route.fallback()));
	await page.goto('/station/settings/backups');
	await settled(page);
	const waiting = page.locator('.pending');
	await expect(waiting).toContainText('3 recordings are missing from this backup. Their detections are in it.');
	await expect(waiting).toContainText(/12 recordings were kept in BirdNET-Pi( Enhanced)?’s own folder, which isn’t on this station\./);
	await expect(waiting.getByRole('button', { name: 'Don’t restore' })).toBeVisible(); // (still a choice, either way)
	// Which backups contain passwords is on each of them, and beside the full backup's button.
	const rows = page.getByRole('region', { name: 'Kept on the station' }).locator('.list li');
	await expect(rows.nth(0)).toContainText('Before an update · 31.0 MB · Contains passwords');
	await expect(rows.nth(1)).not.toContainText('passwords');
	await expect(rows.nth(2)).not.toContainText('passwords'); // (one that doesn't say)
	await expect(page.getByRole('region', { name: 'Everything, with recordings' })).toContainText('Contains passwords');
	await fitsAndReads(page, 'on Backups with recordings missing');

	// One recording reads as one; and a backup with passwords says they replace the station's.
	state = { ...state, restore_full: { ...full, missing: 1, linked: 0, secrets: true } };
	await page.reload();
	await expect(waiting).toContainText('1 recording is missing from this backup. Its detection is in it.');
	await expect(waiting).not.toContainText('own folder');
	await expect(waiting).toContainText('This backup contains passwords for cameras and alerts. They’ll replace the ones on the station.');
	// An ordinary backup says the same of its passwords.
	state = { ...state, restore_pending: items[1].name, restore_full: null };
	await page.reload();
	await expect(waiting).toContainText(`Restart Wrennie to finish restoring ${items[1].name}.`);
	await expect(waiting).toContainText('This backup doesn’t contain passwords.');

	// While it is only looked at, all of that is said where it was sent from, before anything is chosen.
	state = { ...state, restore_pending: null, restore_offered: { ...full, name: 'full', damaged: 2 } };
	await page.reload();
	const offered = page.getByRole('region', { name: 'Restore from a file' }).getByRole('group', { name: 'The backup you uploaded' });
	await expect(waiting).toHaveCount(1); // (this one: nothing waits for a restart)
	for (const words of [/Full backup of Maple Lane, made .*December 20/, 'It has 1,200 recordings.', '3 recordings are missing from this backup.', '2 recordings in this backup are damaged. They’re empty or cut short.', 'This backup doesn’t contain passwords.'])
		await expect(offered).toContainText(words);
	await fitsAndReads(page, 'on Backups with an incomplete backup to decide on');
	state = { ...state, restore_offered: { kind: 'backup', name: items[2].name, created: '20261218-091500', station: 'Maple Lane', secrets: true } };
	await page.reload();
	await expect(offered).toContainText(/Backup of Maple Lane, made .*December 18/);
	await expect(offered).toContainText('It has detections, reviews, notes and settings, but no recordings.');
	await expect(offered).toContainText('This backup contains passwords for cameras and alerts.');
	// One that can't be restored says why, there.
	await page.route('**/api/v2/backups/restore/accept', (route) => route.fulfill({ status: 422, json: { detail: 'Not enough space to restore that backup.' } }));
	await offered.getByRole('button', { name: 'Restore this backup' }).click();
	await expect(page.getByRole('region', { name: 'Restore from a file' }).getByRole('alert')).toHaveText('Not enough space to restore that backup.');
	await expect(offered).toBeVisible();
});

test('Before a restore: another backup uploaded meanwhile has to be looked at first', async ({ page }) => {
	// Made up in what the page is told: nothing of the demo's is staged or restored.
	const real = await get(page, '/api/v2/backups');
	const held = (offer_id: string, station: string, recordings: number) => ({ kind: 'full', name: 'full', offer_id, station, recordings, created: '20261220-141500', secrets: true });
	const [maple, oak] = [held('11aa', 'Maple Lane', 1200), held('22bb', 'Oak Hollow', 7)];
	let now: typeof maple | null = maple;
	const said: string[] = [];
	await page.route('**/api/v2/backups', (route) => (route.request().method() === 'GET' ? route.fulfill({ json: { ...real, restore_pending: null, restore_full: null, restore_problem: null, restore_offered: now } }) : route.fallback()));
	const other = 'A different backup has been uploaded since you opened this page, so nothing was changed. Check the details below, then choose again.';
	await page.route(/\/api\/v2\/backups\/restore(\/accept|\?.*)$/, (route) => {
		const asked = route.request();
		const id = asked.method() === 'DELETE' ? new URL(asked.url()).searchParams.get('offer_id') : asked.postDataJSON().offer_id;
		said.push(`${asked.method()} ${id}`);
		if (id !== now?.offer_id) return route.fulfill({ status: 409, json: { detail: other } });
		now = null;
		return route.fulfill({ json: { staged: null } });
	});
	await page.goto('/station/settings/backups');
	await settled(page);
	const restore = page.getByRole('region', { name: 'Restore from a file' });
	const offered = restore.getByRole('group', { name: 'The backup you uploaded' });
	for (const [button, method] of [['Restore this backup', 'POST'], ['Don’t restore', 'DELETE']]) {
		now = maple;
		await page.reload();
		await expect(offered).toContainText('Full backup of Maple Lane');
		now = oak; // (sent from another device)
		await offered.getByRole('button', { name: button }).click();
		// It says so, and shows the one that is there now: nothing has been restored or removed.
		await expect(restore.getByRole('alert')).toHaveText(other);
		await expect(offered).toContainText('Full backup of Oak Hollow');
		await expect(offered).toContainText('It has 7 recordings.');
		await fitsAndReads(page, `on Backups after another backup was uploaded (${method})`);
		// Having seen it, the same button is about that one.
		await offered.getByRole('button', { name: button }).click();
		await expect(offered).toHaveCount(0);
		await expect(restore.getByRole('alert')).toHaveCount(0);
		expect(said.splice(0)).toEqual([`${method} 11aa`, `${method} 22bb`]);
	}
});

test('A place alerts go to whose password wasn’t in the backup asks to be set up again', async ({ page }) => {
	const real = await get(page, '/api/v2/notify/targets');
	const place = {
		id: 901, kind: 'email', name: 'me@example.com', enabled: true, level: 'unusual', daily_summary: false, weekly_report: false,
		quiet_from: null, quiet_to: null, config: {}, failures: 0, failing_since_utc_ms: null, paused_until_utc_ms: null, last_error: null,
		last_sent_utc_ms: Date.now() - 3_600_000, created_utc_ms: Date.now() - 86_400_000, password_set: false, set_up: false
	};
	await page.route('**/api/v2/notify/targets', (route) => (route.request().method() === 'GET' ? route.fulfill({ json: { ...real, items: [place] } }) : route.fallback()));
	await page.goto('/station/settings/notifications');
	await settled(page);
	const row = page.locator('.target').filter({ hasText: 'me@example.com' });
	await expect(row).toContainText('The station doesn’t have the password or address for this. Remove it, then add it again.');
	await expect(row.getByRole('button', { name: 'Send a test' })).toBeDisabled();
	await expect(row.getByRole('button', { name: 'Remove' })).toBeEnabled();
	await fitsAndReads(page, 'on Notifications with a place to set up again');
});

test('A restore that couldn’t be done is said, with why, and tried again only when asked', async ({ page }) => {
	// Made up in what the page is told: nothing of the demo's is staged or restored.
	const real = await get(page, '/api/v2/backups');
	const why = 'Not enough space for a backup: it needs about 412 MB and 96 MB is free.';
	const full = { kind: 'full', created: '20261220-141500', station: 'Maple Lane', recordings: 1200, bytes: 9_000_000_000, secrets: false };
	let state: Record<string, unknown> = { restore_pending: null, restore_full: full, restore_problem: { name: 'full', message: why, at_utc_ms: Date.now() } };
	let room = false;
	await page.route('**/api/v2/backups', (route) => (route.request().method() === 'GET' ? route.fulfill({ json: { ...real, ...state } }) : route.fallback()));
	await page.route('**/api/v2/backups/restore/again', (route) => {
		if (!room) return route.fulfill({ status: 422, json: { detail: 'There isn’t room on the station to restore that.' } });
		state = { restore_pending: 'full', restore_full: full, restore_problem: null };
		return route.fulfill({ json: { staged: 'full' } });
	});
	await page.goto('/station/settings/backups');
	await settled(page);
	const told = page.locator('.pending.wrong');
	await expect(told).toContainText('The full backup made');
	await expect(told).toContainText('wasn’t restored.');
	await expect(told).toContainText(why);
	await expect(told).toContainText('Nothing on the station has changed, and the backup is still here.');
	await expect(page.locator('.pending')).toHaveCount(1); // (nothing is waiting for a restart)
	await fitsAndReads(page, 'on Backups with a restore that couldn’t be done');

	// Still no room: it says so, and stays.
	await told.getByRole('button', { name: 'Try again' }).click();
	await expect(page.locator('.form-error')).toContainText('There isn’t room on the station to restore that.');
	await expect(told).toBeVisible();
	// Room made: it waits for a restart, as it did the first time.
	room = true;
	await told.getByRole('button', { name: 'Try again' }).click();
	await expect(told).toHaveCount(0);
	await expect(page.locator('.pending')).toContainText('Restart Wrennie to finish restoring the full backup');
	await expect(page.locator('.form-error')).toHaveCount(0);
});

test('Start over names everything it would remove, and waits for a full backup to finish', async ({ page }) => {
	const real = await get(page, '/api/v2/backups');
	let downloading = false;
	await page.route('**/api/v2/backups', (route) => (route.request().method() === 'GET' ? route.fulfill({ json: { ...real, full: { ...real.full, downloading } } }) : route.fallback()));
	let goes = { detections: 1204, days: 45, recordings: 312, other_recordings: 14, linked: 0, deleted: 3, answers: 1, bytes: 2.1e9 };
	const asked: unknown[] = [];
	await page.route('**/api/v2/start-over', (route) => {
		if (route.request().method() === 'GET') return route.fulfill({ json: { ...goes, confirm: 'start over', version: '1.0.0' } });
		asked.push(route.request().postDataJSON()); // (never the demo's own)
		return route.fulfill({ status: 409, json: { detail: 'A full backup is still downloading. Try again after it finishes.' } });
	});
	await page.goto('/station/settings/backups');
	await settled(page);
	const over = page.getByRole('region', { name: 'Start over' });
	const open = async () => over.getByRole('button', { name: 'Start over…' }).click();
	await open();
	await expect(over.getByRole('listitem')).toHaveText(['1,204 detections from 45 days', '312 recordings of birds', '14 recordings of other sounds', '1 answer given in Review', '3 items in Recently deleted']);
	await expect(over).toContainText('This can’t be undone. The only way to get anything back is to restore a backup. Deleting it all frees about 2.1 GB.');
	const full = over.getByRole('link', { name: 'Download a full backup' });
	await expect(full).toHaveAttribute('href', '/api/v2/backups/full.tar');
	const go = over.getByRole('button', { name: 'Delete everything and start over' });
	const words = over.getByLabel('To delete everything, type “start over”');
	await words.fill('start over');
	await expect(go).toBeEnabled();

	// While the backup it offers is on its way, the page says what starting over would do to it, in place of the last step.
	await full.evaluate((el) => el.addEventListener('click', (e) => e.preventDefault())); // (only the press: nothing is downloaded)
	downloading = true;
	await full.click();
	await expect(over.getByRole('status')).toContainText('Wait for the full backup to finish');
	await expect(over.getByRole('status')).toContainText('the recordings it hasn’t copied yet would be deleted from the station and missing from the backup.');
	await expect(go).toHaveCount(0);
	await expect(words).toHaveCount(0);
	await expect(full).toHaveCount(0); // (one at a time)
	await fitsAndReads(page, 'on Backups with a full backup on its way');
	downloading = false;
	await expect(go).toBeEnabled();
	await expect(over.getByRole('status')).toHaveCount(0);
	// The station has the last word, said beside the button.
	await go.click();
	await expect(over.getByRole('alert')).toHaveText('A full backup is still downloading. Try again after it finishes.');
	expect(asked).toEqual([{ confirm: 'start over' }]);
	await over.getByRole('button', { name: 'Cancel' }).click();

	// A station that has heard only other sounds has something to lose too; one with nothing hasn't.
	goes = { detections: 0, days: 0, recordings: 0, other_recordings: 1, linked: 2, deleted: 0, answers: 0, bytes: 60_000 };
	await open();
	await expect(over.getByRole('listitem')).toHaveText(['1 recording of other sounds']);
	await expect(over).toContainText(/The 2 recordings in BirdNET-Pi( Enhanced)?’s own folder won’t be deleted\./);
	await over.getByRole('button', { name: 'Cancel' }).click();
	goes = { ...goes, other_recordings: 0, linked: 0, bytes: 0 };
	await open();
	await expect(over).toContainText('There’s nothing to delete yet.');
	await expect(go).toHaveCount(0);
	await over.getByRole('button', { name: 'Close' }).click();
});
