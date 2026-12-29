import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';
import { clearOfBars } from './bars';

// The tip about a bird that is often wrong: give just that bird a higher score. The demo's birds
// aren't its own, so it is never due there: that it is, and for which birds, is made up here.

const DEMO = { name: process.env.WRENNIE_USER ?? 'demo', password: process.env.WRENNIE_PASSWORD ?? 'maple-lane' };

test.beforeEach(async ({ page }) => {
	const answer = await page.request.post('/api/v2/auth/login', { data: DEMO });
	expect(answer.ok(), 'signing in to the demo station').toBeTruthy();
});

async function settled(page: Page) {
	await page.waitForLoadState('networkidle', { timeout: 20_000 }).catch(() => {});
	await page.waitForTimeout(300);
}

async function fitsAndReads(page: Page, what: string) {
	const box = (await page.getByRole('dialog').boundingBox())!;
	const size = page.viewportSize()!;
	expect(box.y, `${what} starts in the window`).toBeGreaterThanOrEqual(0);
	expect(box.y + box.height, `${what} fits the window`).toBeLessThanOrEqual(size.height);
	expect(await page.getByRole('dialog').locator('.mid').evaluate((el) => el.scrollHeight - el.clientHeight), `${what} shows whole`).toBeLessThanOrEqual(1);
	await expect(page.getByRole('dialog').getByRole('button', { name: 'Got it' })).toBeInViewport({ ratio: 1 });
	await clearOfBars(page);
	const axe = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']).analyze();
	expect(
		axe.violations.filter((v) => v.impact === 'serious' || v.impact === 'critical').map((v) => `${v.id}: ${v.nodes[0]?.target.join(' ')}`),
		`accessibility ${what}`
	).toEqual([]);
}

/** The station says it is time, for these birds, until it is told the tip was read. */
async function due(page: Page, birds: { species_id: number; sci_name: string; common_name: string; wrong: number }[]) {
	const told: number[][] = [];
	let show = true;
	await page.route('**/api/v2/me/score-tip', (route) => route.fulfill({ json: { show, useful: true, score: 0.6, raise_to: 0.8, firmer: 0.85, birds } }));
	await page.route('**/api/v2/me/score-tip/seen', (route) => {
		told.push(route.request().postDataJSON().birds);
		show = false;
		return route.fulfill({ json: { seen: true } });
	});
	return told;
}

test('the tip rises once, says what to do, and changes nothing by itself', async ({ page }) => {
	const told = await due(page, []);
	const size = page.viewportSize()!;
	await page.setViewportSize({ width: size.width, height: 734 });
	await page.goto('/');
	const box = page.getByRole('dialog', { name: 'Getting false detections of the same few birds?' });
	await expect(box).toBeVisible();
	await expect(box).toContainText('Every other bird');
	await expect(box).toContainText('0.60');
	await expect(box).toContainText('set Counts from a score of to 0.80, or 0.85 if it keeps happening');
	await expect(box).toContainText('A real one that scores lower won’t be recorded either.');
	await expect(box.getByRole('button', { name: 'Got it' })).toBeFocused();
	await fitsAndReads(page, 'the tip');
	expect(told).toEqual([]);
	await box.getByRole('button', { name: 'Got it' }).click();
	await expect(box).toBeHidden();
	expect(told).toEqual([[]]);
	await page.reload();
	await settled(page);
	await expect(page.getByRole('dialog')).toHaveCount(0);
	await page.setViewportSize(size);
});

test('it names a bird said no to a few times, waits while recordings are answered, and leads to its score', async ({ page }) => {
	const list = (await (await page.request.get('/api/v2/species')).json()).items;
	const bird = list[0];
	const told = await due(page, [{ species_id: bird.species_id, sci_name: bird.sci_name, common_name: bird.common_name, wrong: 7 }]);
	const size = page.viewportSize()!;
	await page.setViewportSize({ width: size.width, height: 734 });
	await page.goto('/review');
	await settled(page);
	await expect(page.getByRole('dialog'), 'nothing rises over Review').toHaveCount(0);
	// Leaving Review, by the app's own links.
	await page.evaluate(() => document.querySelector<HTMLAnchorElement>('a[href="/birds"]')!.click());
	const box = page.getByRole('dialog', { name: `Getting false detections of the ${bird.common_name}?` });
	await expect(box).toBeVisible();
	await expect(box).toContainText('You said no 7 times');
	await fitsAndReads(page, 'the tip naming a bird');
	await box.getByRole('link', { name: new RegExp(bird.common_name) }).click();
	await expect(page).toHaveURL(new RegExp(`/birds/${bird.species_id}`));
	await expect(page.getByRole('dialog')).toHaveCount(0);
	await expect(page.getByLabel('Counts from a score of')).toBeVisible();
	expect(told).toEqual([[bird.species_id]]);
	await page.setViewportSize(size);
});

test('several birds are named together, and all of them count as told', async ({ page }) => {
	// (The shortest names, whatever was heard last: on a phone a long one takes two lines, and with two of
	// those the pop-up scrolls a little, as it is meant to.)
	const list = (await (await page.request.get('/api/v2/species')).json()).items as { species_id: number; sci_name: string; common_name: string }[];
	const three = list.sort((a, b) => a.common_name.length - b.common_name.length || a.species_id - b.species_id).slice(0, 3);
	const told = await due(page, three.map((b, i) => ({ species_id: b.species_id, sci_name: b.sci_name, common_name: b.common_name, wrong: 9 - i })));
	const size = page.viewportSize()!;
	await page.setViewportSize({ width: size.width, height: 734 });
	await page.goto('/');
	const box = page.getByRole('dialog', { name: 'Getting false detections of the same few birds?' });
	await expect(box.getByRole('link')).toHaveCount(3);
	await fitsAndReads(page, 'the tip naming three birds');
	await page.keyboard.press('Escape');
	await expect(box).toBeHidden();
	expect(told).toEqual([three.map((b) => b.species_id)]);
	await page.setViewportSize(size);
});

test('one pop-up at a time: an opening that tells of a new version gives no tip', async ({ page }) => {
	const note = { version: '0.2.0', date: '', headline: 'Something new.', changes: [{ title: 'One thing', text: 'It changed.' }] };
	await page.route('**/api/v2/me/whatsnew', (route) => route.fulfill({ json: { version: '0.2.0', unread: [note], notes: [note] } }));
	await page.route('**/api/v2/me/whatsnew/seen', (route) => route.fulfill({ json: { version: '0.2.0', unread: [], notes: [note] } }));
	await due(page, []);
	await page.goto('/');
	await page.getByRole('dialog', { name: 'What’s new in Wrennie 0.2.0' }).getByRole('button', { name: 'Got it' }).click();
	await settled(page);
	await expect(page.getByRole('dialog')).toHaveCount(0);
});

test('Settings → Detection opens it again', async ({ page }) => {
	await page.goto('/station/settings/detection');
	await settled(page);
	await expect(page.getByRole('dialog')).toHaveCount(0);
	await page.getByRole('button', { name: 'Give just those a higher score' }).click();
	const box = page.getByRole('dialog', { name: /^Getting false detections/ });
	await expect(box).toBeVisible();
	await expect(box).not.toContainText('To read this again');
	await box.getByRole('button', { name: 'Close' }).click();
	await expect(box).toBeHidden();
});
