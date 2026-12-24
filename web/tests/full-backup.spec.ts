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
	await expect(waiting).toContainText('The recordings the station has now will be replaced');
	const staged = await get(page, '/api/v2/backups');
	expect(staged.restore_pending).toBe('full');
	expect(staged.restore_full.recordings).toBe(before.full.recordings);
	expect((await get(page, '/api/v2/now')).today).toEqual(heard);
	await fitsAndReads(page, 'on Backups with a full backup waiting');

	// Thought better of: nothing is restored, and what was sent is removed.
	await waiting.getByRole('button', { name: 'Don’t restore' }).click();
	await expect(waiting).toHaveCount(0);
	expect((await get(page, '/api/v2/backups')).restore_pending).toBeNull();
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
	await expect(told).toContainText('The station is as it was, and the backup is still here.');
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
