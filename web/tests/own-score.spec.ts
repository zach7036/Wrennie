import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';
import { clearOfBars } from './bars';

// A bird's own score to count from, applied to what was heard of it before as well: asked for on its
// page, said in full, and taken back the same way. The bird's score is put back whatever happens.

const DEMO = { name: process.env.WRENNIE_USER ?? 'demo', password: process.env.WRENNIE_PASSWORD ?? 'maple-lane' };
const number = new Intl.NumberFormat('en-US');

let csrf = '';
let bird: { species_id: number; common_name: string; events: number } | undefined;

const get = async (page: Page, path: string) => (await page.request.get(path)).json();
const prefs = (page: Page, data: unknown) => page.request.post(`/api/v2/species/${bird!.species_id}/prefs`, { data, headers: { 'X-CSRF-Token': csrf } });

test.beforeEach(async ({ page }) => {
	const answer = await page.request.post('/api/v2/auth/login', { data: DEMO });
	expect(answer.ok(), 'signing in to the demo station').toBeTruthy();
	csrf = (await answer.json()).csrf;
	// A bird with some detections under 0.80 and some over it, the fewer the better.
	const { items } = await get(page, '/api/v2/species');
	bird = undefined;
	for (const one of [...items].sort((a, b) => a.events - b.events).filter((s) => s.events >= 8)) {
		bird = one;
		await prefs(page, { min_conf: 0.8 });
		const { own_score, stats, prefs: had } = await get(page, `/api/v2/species/${one.species_id}`);
		await prefs(page, { min_conf: null });
		if (own_score.under >= 2 && own_score.under < stats.events && !had.score_past) break;
	}
	expect(bird, 'a bird heard both under and over 0.80').toBeTruthy();
});

test.afterEach(async ({ page }) => {
	if (bird) await prefs(page, { min_conf: null });
});

async function settled(page: Page) {
	await page.waitForLoadState('networkidle', { timeout: 20_000 }).catch(() => {});
	await page.waitForTimeout(300);
}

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

test('a bird’s own score can hold for what was heard before, and be taken back', async ({ page }) => {
	const at = `/api/v2/species/${bird!.species_id}`;
	const before = (await get(page, at)).stats;
	await page.goto(`/birds/${bird!.species_id}`);
	await settled(page);
	const box = page.getByRole('region', { name: 'At your station' });
	const earlier = box.locator('.earlier');
	await expect(earlier).toHaveCount(0); // (nothing to say of a bird that counts from the station's score)

	// A score of its own: from now on, and what was heard before is said, with a way to leave it out.
	await box.getByLabel('Counts from a score of').selectOption('0.8');
	await expect(box.locator('.saved')).toContainText('This bird now needs a score of 0.80 to count. Lower scores won’t be recorded.');
	const { under } = (await get(page, at)).own_score;
	await expect(earlier).toContainText(`${number.format(under)} earlier detections scored below 0.80 and still count.`);
	expect((await get(page, at)).stats.events).toBe(before.events);

	// Asked for: they stop counting, and nothing is deleted.
	await earlier.getByRole('button', { name: 'Don’t count them' }).click();
	await expect(box.locator('.saved')).toContainText(`${number.format(under)} detections don’t count any more. Nothing was deleted.`);
	await expect(earlier).toContainText(`${number.format(under)} earlier detections below 0.80 aren’t counted.`);
	await expect(box.locator('.standing')).toContainText(`${number.format(before.events - under)} detection`);
	const held = (await get(page, at)).stats;
	expect([held.events, held.detections, held.recordings]).toEqual([before.events - under, before.detections, before.recordings]);
	await fitsAndReads(page, 'on a bird’s page with detections held back');

	// Each of them says why it doesn't count.
	const { items } = await get(page, `/api/v2/events?species_id=${bird!.species_id}&status=unconfirmed&limit=100`);
	const one = items.find((e: { flags: string[] }) => e.flags.includes('under_score'));
	expect(one, 'a detection that was held back').toBeTruthy();
	await page.goto(`/detections/${one.id}`);
	await settled(page);
	await expect(page.locator('main')).toContainText('It scored below the minimum set for this bird');

	// Taken back, every one of them counts again.
	await page.goto(`/birds/${bird!.species_id}`);
	await settled(page);
	await earlier.getByRole('button', { name: 'Count them again' }).click();
	await expect(box.locator('.saved')).toContainText(`${number.format(under)} detections count again.`);
	expect((await get(page, at)).stats).toEqual(before);

	// Left out once more, and the station's score given back: that brings them back as well.
	await earlier.getByRole('button', { name: 'Don’t count them' }).click();
	await expect(earlier).toContainText('aren’t counted');
	await box.getByLabel('Counts from a score of').selectOption('');
	await expect(box.locator('.saved')).toContainText(`Now using the station’s score. ${number.format(under)} detections count again.`);
	await expect(earlier).toHaveCount(0);
	expect((await get(page, at)).stats).toEqual(before);
});
