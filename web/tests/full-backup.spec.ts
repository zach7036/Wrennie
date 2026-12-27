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
		return route.fulfill({ json: { ...real, full: { bytes: 5.2e8, recordings: 312, linked, linked_bytes: 1.94e9 } } });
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

	// The real one is checked as it arrives and waits for a restart; until then nothing has changed.
	await restore.locator('input[type=file]').setInputFiles(path);
	const waiting = page.locator('.pending');
	await expect(waiting).toContainText('Restart Wrennie to finish restoring the full backup', { timeout: 30_000 });
	await expect(waiting).toContainText('The station’s current recordings will be replaced');
	const staged = await get(page, '/api/v2/backups');
	expect(staged.restore_pending).toBe('full');
	expect(staged.restore_full.recordings).toBe(before.full.recordings);
	// Every recording is in it, so none is said to be missing; and what becomes of the passwords is said.
	expect([staged.restore_full.missing, staged.restore_full.linked]).toEqual([0, 0]);
	await expect(waiting).not.toContainText('missing');
	await expect(waiting).toContainText('This backup doesn’t contain passwords. The station keeps its own for cameras and alerts that are the same in the backup.');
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
	let state: Record<string, unknown> = { items, secrets: true, restore_pending: 'full', restore_full: full, restore_problem: null };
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

test('Start over offers the full backup first', async ({ page }) => {
	await page.goto('/station/settings/backups');
	await settled(page);
	const over = page.getByRole('region', { name: 'Start over' });
	await over.getByRole('button', { name: 'Start over…' }).click();
	await expect(over.getByRole('link', { name: 'Download a full backup first' })).toHaveAttribute('href', '/api/v2/backups/full.tar');
	await over.getByRole('button', { name: 'Keep everything' }).click();
});
