import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';
import { clearOfBars } from './bars';

// The demo station's own account (it says so on its sign-in page).
const DEMO = { name: process.env.WRENNIE_USER ?? 'demo', password: process.env.WRENNIE_PASSWORD ?? 'maple-lane' };

const PAGES = [
	'/',
	'/live',
	'/display',
	'/journal',
	'/birds',
	'/birds?heard=7d',
	'/birds?show=unconfirmed',
	'/insights',
	'/insights/seasons',
	'/insights/daily-song',
	'/insights/year',
	'/insights/reports',
	'/insights/reports?period=month',
	'/insights/research',
	'/insights/explore',
	'/insights/station',
	'/insights/weather',
	'/insights/arrivals',
	'/insights/nights',
	'/insights/days',
	'/review',
	'/review/answers',
	'/review/set-aside',
	'/recordings',
	'/recordings?view=birds',
	'/recordings?view=days',
	'/recordings/deleted',
	'/more',
	'/station',
	'/station/checkup',
	'/station/logs',
	'/station/settings',
	'/station/settings/station',
	'/station/settings/appearance',
	'/station/settings/listening',
	'/station/settings/detection',
	'/station/settings/recordings',
	'/station/settings/notifications',
	'/station/settings/people',
	'/station/settings/backups',
	'/station/settings/advanced',
	'/station/settings/account',
	'/setup/station',
	'/setup/choices',
	'/setup/listening',
	'/setup/birdnet',
	'/setup/history',
	'/setup/done'
];

test.beforeEach(async ({ page }) => {
	const answer = await page.request.post('/api/v2/auth/login', { data: DEMO });
	expect(answer.ok(), 'signing in to the demo station').toBeTruthy();
});

async function settled(page: Page) {
	await page.waitForLoadState('networkidle', { timeout: 20_000 }).catch(() => {});
	await page.waitForTimeout(400); // charts measure themselves after a frame or two
}

/**
 * What runs off the side of the page, if anything: the elements past the right edge that nothing
 * around them clips or scrolls (a timeline that scrolls sideways inside its card is as it should be).
 */
async function overflowing(page: Page): Promise<string[] | null> {
	return page.evaluate(() => {
		const width = document.documentElement.clientWidth;
		if (document.documentElement.scrollWidth <= width + 1) return null;
		const held = (e: Element) => {
			for (let p = e.parentElement; p && p !== document.body; p = p.parentElement) if (getComputedStyle(p).overflowX !== 'visible') return true;
			return false;
		};
		const wide = [...document.querySelectorAll('body *')].filter((e) => e.getBoundingClientRect().right > width + 1 && !held(e));
		const deepest = wide.filter((e) => ![...e.children].some((c) => wide.includes(c)));
		const named = deepest.slice(0, 5).map((e) => {
			const text = (e.textContent ?? '').trim().replace(/\s+/g, ' ').slice(0, 40);
			return `${e.tagName.toLowerCase()}.${String(e.className).split(' ')[0]} “${text}” reaches ${Math.round(e.getBoundingClientRect().right)} of ${width}`;
		});
		return named.length ? named : [`the page is ${document.documentElement.scrollWidth} wide, the screen ${width}`];
	});
}

async function check(page: Page, path: string) {
	const problems: string[] = [];
	page.on('pageerror', (err) => problems.push(`error: ${err.message}`));
	page.on('console', (msg) => {
		// A station with no BirdNET yet answers some requests 404/409 on purpose; the page copes.
		if (msg.type() === 'error' && !/Failed to load resource/.test(msg.text())) problems.push(`console: ${msg.text()}`);
	});
	await page.goto(path);
	await settled(page);
	await expect(page.locator('main, .wizard, .sheet').first()).toBeVisible();

	expect(await overflowing(page), `nothing runs off the side of ${path}`).toBeNull();

	await clearOfBars(page); // (no button judged by the sliver of it showing beside a bar's)
	const axe = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']).analyze();
	const serious = axe.violations
		.filter((v) => v.impact === 'serious' || v.impact === 'critical')
		.map((v) => `${v.id} (${v.impact}): ${v.help} → ${v.nodes.slice(0, 3).map((n) => n.target.join(' ')).join(' | ')}`);
	expect(serious, `accessibility on ${path}`).toEqual([]);
	expect(problems, `console on ${path}`).toEqual([]);
}

for (const path of PAGES) {
	test(`${path} fits, runs cleanly and is accessible`, async ({ page }) => check(page, path));
}

// A bird's page, for a bird that counts, one that waits for its owner's yes and one set aside as
// unlikely here (the demo has all three): each says where the bird stands in the one box.
for (const kind of ['counted', 'waiting', 'set-aside'] as const) {
	test(`a ${kind} bird's page fits, runs cleanly and is accessible`, async ({ page }) => {
		const get = async (path: string) => (await page.request.get(path)).json();
		let bird: { species_id: number } | undefined;
		if (kind === 'counted') bird = (await get('/api/v2/species')).items[0];
		else if (kind === 'waiting') {
			const queue = await get('/api/v2/review/queue');
			bird = queue.items.find((i: { kind: string }) => i.kind === 'waiting') ?? queue.others[0];
		} else bird = (await get('/api/v2/review/aside')).items[0];
		expect(bird, `the demo has a ${kind} bird`).toBeTruthy();
		await check(page, `/birds/${bird!.species_id}`);
		const box = page.getByRole('region', { name: 'At your station' });
		await expect(box).toBeVisible();
		await expect(box.locator('.standing')).toContainText(kind === 'counted' ? 'Counts.' : kind === 'waiting' ? 'Waits for your approval.' : 'Set aside.');
	});
}

// A detection's own page (where alert links land), for one with a recording when the station has any.
test('a detection’s page fits, runs cleanly and is accessible', async ({ page }) => {
	const recorded = (await (await page.request.get('/api/v2/recordings?limit=1')).json()).items[0];
	const any = (await (await page.request.get('/api/v2/events?limit=1')).json()).items[0];
	const event = recorded ?? any;
	expect(event, 'the demo has detections').toBeTruthy();
	await check(page, `/detections/${event.id}`);
	await expect(page.getByRole('heading', { name: 'What the station heard' })).toBeVisible();
});

// Which visit the Journal opens with changes through the day, and a long name is what tests the
// layout: so choose the station's longest-named bird, on the last day it was heard.
test('the Journal fits with its longest-named bird chosen', async ({ page }) => {
	const birds: { species_id: number; common_name: string; last_date: string }[] = (await (await page.request.get('/api/v2/species')).json()).items;
	test.skip(!birds.length, 'no bird has been counted here yet');
	const bird = [...birds].sort((a, b) => b.common_name.length - a.common_name.length)[0];
	await page.goto(`/journal/${bird.last_date}`);
	await settled(page);
	const lane = page.locator('.lane', { has: page.locator(`a[href="/birds/${bird.species_id}"]`) });
	await lane.locator('button.blk').first().evaluate((b: HTMLElement) => b.click());
	await expect(page.locator('#visit-title')).toHaveText(bird.common_name);
	expect(await overflowing(page), `nothing runs off the side with the ${bird.common_name} chosen`).toBeNull();

	// The same bird wherever else its name is written large: its page, its recordings, a detection.
	const event = (await (await page.request.get(`/api/v2/events?species_id=${bird.species_id}&limit=1`)).json()).items[0];
	for (const path of [`/birds/${bird.species_id}`, `/recordings?bird=${bird.species_id}`, `/detections/${event.id}`]) {
		await page.goto(path);
		await settled(page);
		expect(await overflowing(page), `nothing runs off the side of ${path} (${bird.common_name})`).toBeNull();
	}
});

test('the keyboard reaches the content first', async ({ page, isMobile }) => {
	test.skip(isMobile, 'a phone has no Tab key');
	await page.goto('/');
	await settled(page);
	await page.keyboard.press('Tab');
	await expect(page.locator(':focus')).toHaveText('Skip to content');
	await page.keyboard.press('Enter');
	await expect(page.locator('main')).toBeFocused();
});
