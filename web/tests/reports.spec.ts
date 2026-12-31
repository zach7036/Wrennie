import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';
import { clearOfBars } from './bars';

// Reports (a week, a month or a year against the one before), Year & records, and the Research
// pages of days that stood out, station accuracy and weather. Nothing here changes the station.

const DEMO = { name: process.env.WRENNIE_USER ?? 'demo', password: process.env.WRENNIE_PASSWORD ?? 'maple-lane' };

const get = async (page: Page, path: string) => (await page.request.get(path)).json();

test.beforeEach(async ({ page }) => {
	const answer = await page.request.post('/api/v2/auth/login', { data: DEMO });
	expect(answer.ok(), 'signing in to the demo station').toBeTruthy();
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

test('Reports: a week, a month and a year, each with its address', async ({ page }) => {
	const week = await get(page, '/api/v2/insights/reports');
	expect(week.period).toBe('week');
	expect(new Date(`${week.first}T12:00:00Z`).getUTCDay(), 'a week starts on a Monday').toBe(1);

	await page.goto('/insights/reports');
	await settled(page);
	const periods = page.getByRole('group', { name: 'How long a stretch' });
	await expect(periods.getByRole('button', { name: 'Week' })).toHaveAttribute('aria-pressed', 'true');
	// (The year it ends in: the week over New Year starts in one and ends in the next.)
	await expect(page.getByRole('heading', { level: 1 })).toContainText(week.last.slice(0, 4));
	await expect(page.getByRole('heading', { name: 'Birds heard' })).toBeVisible();
	await expect(page.locator('table.birds tbody tr')).toHaveCount(week.birds.length);
	await expect(page.locator('.kpi').first()).toContainText(String(week.now.species));
	await fitsAndReads(page, 'on a week’s report');

	// The week before, and back: the address follows, so a report can be linked to. (A week is
	// what the page opens on, so the address names only the day.)
	await page.getByRole('button', { name: 'The week before' }).click();
	await expect(page).toHaveURL(new RegExp(`day=${week.previous}`));
	const before = await get(page, `/api/v2/insights/reports?period=week&day=${week.previous}`);
	await expect(page.locator('.kpi').first()).toContainText(String(before.now.species));
	await expect(page.locator('header p')).toContainText('Compared with the week before');
	await page.getByRole('button', { name: 'The week after' }).click();
	await expect(page).toHaveURL(new RegExp(`day=${week.first}`));

	// Each stretch's tab opens the present one, wherever the arrows had got to. (It used to carry
	// the day along: from an earlier week, Month and then Week landed on yet another week.)
	await page.getByRole('button', { name: 'The week before' }).click();
	await expect(page).toHaveURL(new RegExp(`day=${week.previous}`));
	await periods.getByRole('button', { name: 'Month' }).click();
	await expect(page).toHaveURL(/period=month$/);
	await periods.getByRole('button', { name: 'Week' }).click();
	await expect(page).toHaveURL(/\/insights\/reports$/);
	await expect(page.locator('.kpi').first()).toContainText(String(week.now.species));

	// A month and a year (the year has its months, and leads to the year in birds).
	await periods.getByRole('button', { name: 'Month' }).click();
	await expect(page).toHaveURL(/period=month/);
	await expect(page.getByRole('heading', { name: 'Day by day' })).toBeVisible();
	await periods.getByRole('button', { name: 'Year' }).click();
	await expect(page).toHaveURL(/period=year/);
	const year = await get(page, '/api/v2/insights/reports?period=year');
	await expect(page.getByRole('heading', { level: 1 })).toHaveText(year.first.slice(0, 4));
	await expect(page.getByRole('heading', { name: 'Month by month' })).toBeVisible();
	await fitsAndReads(page, 'on a year’s report');
	// (The link in the report itself, to that year: the tab of the same name opens the current one.)
	await page.locator('.report').getByRole('link', { name: 'Year & records' }).click();
	await expect(page).toHaveURL(/\/insights\/year\?year=\d{4}/);
});

test('Reports: a tab of Insights, and Back leaves it in one press', async ({ page }) => {
	await page.goto('/insights');
	await settled(page);
	const nav = page.getByRole('navigation', { name: 'Insights' });
	await nav.getByRole('link', { name: 'Reports' }).click();
	await expect(page).toHaveURL(/\/insights\/reports$/);
	await settled(page);
	await expect(nav.locator('[aria-current="page"]')).toHaveText('Reports');
	// Stepping back a week and choosing a month change the address in place.
	await page.getByRole('button', { name: 'The week before' }).click();
	await expect(page).toHaveURL(/day=\d{4}-\d{2}-\d{2}/);
	await page.getByRole('group', { name: 'How long a stretch' }).getByRole('button', { name: 'Month' }).click();
	await expect(page).toHaveURL(/period=month$/);
	await page.goBack();
	await expect(page).toHaveURL(/\/insights$/);
});

test('Reports: the link an alert carries opens its own week', async ({ page }) => {
	// A week in the middle of the station's history, by any day in it (whatever the time of year).
	const today = (await get(page, '/api/v2/station')).local_date;
	const day = new Date(Date.parse(today) - 60 * 24 * 3600 * 1000).toISOString().slice(0, 10);
	const then = await get(page, `/api/v2/insights/reports?period=week&day=${day}`);
	await page.goto(`/insights/reports?period=week&day=${then.first}`);
	await settled(page);
	await expect(page.locator('table.birds tbody tr')).toHaveCount(then.birds.length);
	await expect(page.locator('header p')).toContainText(`Listened on ${then.now.listening_days} of 7 days`);
	await expect(page.locator('.bars .col')).toHaveCount(7);
});

test('Reports: today isn’t compared with a whole day, and what can’t be compared isn’t', async ({ page }) => {
	const week = await get(page, '/api/v2/insights/reports');
	const totals = { ...week.now, listening_days: 4, detections: 400, species: 20, new: 0, back: 0, per_day: 100, species_per_day: 12 };
	const jay = { ...week.birds[0], days: 4, detections: 90, new: false };
	const at = { period: 'week', first: '2027-01-11', last: '2027-01-17', through: '2027-01-15', complete: false, birds: [{ ...jay, days_over: 3, days_before: 3 }] };
	let of: Record<string, unknown> = { now: { ...totals, listening_days: 5, detections: 410, species: 21 }, over: { ...totals, last: '2027-01-14' }, before: { ...totals, species: 18, per_day: 80, first: '2027-01-04', last: '2027-01-07' } };
	await page.route('**/api/v2/insights/reports**', (route) => route.fulfill({ json: { ...week, ...at, ...of } }));
	await page.goto('/insights/reports');
	await settled(page);
	const said = page.locator('header p');
	const kpi = (n: number) => page.locator('.kpi').nth(n);
	// 21 so far with today's; the days that are over had 20, against 18 on the same days before.
	await expect(kpi(0)).toContainText('21');
	await expect(kpi(0)).toContainText('2 more than');
	await expect(said).toContainText('Compared with the same days of the week before');
	await expect(said).toContainText('Today isn’t compared yet because it isn’t over.');
	await expect(page.locator('table.birds tbody tr').first().locator('.trend'), 'heard on as many days as before').toHaveCount(0);
	await fitsAndReads(page, 'on a week under way');

	// Too little to compare: no "more than", and nothing said to be compared.
	of = { ...of, before: null };
	await page.reload();
	await settled(page);
	await expect(said).not.toContainText('Compared');
	await expect(page.locator('.kpi .delta', { hasText: /than|same as/ })).toHaveCount(0);

	// A week's first morning has no whole day to average yet.
	of = { now: { ...totals, listening_days: 1, detections: 37, species: 9, per_day: null, species_per_day: null }, over: null, before: null };
	await page.reload();
	await settled(page);
	await expect(page.locator('.kpi', { hasText: 'Detections so far' })).toContainText('37');
});

test('Reports: a week that runs over New Year says both years', async ({ page }) => {
	const week = await get(page, '/api/v2/insights/reports');
	let of = { first: '2026-12-28', last: '2027-01-03', before: { first: '2026-12-21', last: '2026-12-27' } };
	await page.route('**/api/v2/insights/reports**', (route) =>
		route.fulfill({ json: { ...week, ...of, complete: true, before: { ...(week.before ?? week.now), ...of.before } } })
	);
	await page.goto('/insights/reports');
	await settled(page);
	const title = page.getByRole('heading', { level: 1 });
	await expect(title).toHaveText('December 28, 2026 – January 3, 2027');
	expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth), 'as wide as the window').toBeLessThanOrEqual(0);
	// The week after compares itself with it, and any other week says its year once.
	of = { first: '2027-01-04', last: '2027-01-10', before: { first: '2026-12-28', last: '2027-01-03' } };
	await page.reload();
	await expect(title).toHaveText('January 4 – 10, 2027');
	if (week.before) await expect(page.locator('header p')).toContainText('(December 28, 2026 – January 3, 2027)');
});

test('Year & records: how the list grew, what stood out, and a picture', async ({ page }) => {
	const year = await get(page, '/api/v2/insights/year');
	const records = await get(page, '/api/v2/insights/records');
	// (Where the browser has a share sheet the picture goes to it, which a test can't answer:
	// here it is saved instead, as on any browser without one.)
	await page.addInitScript(() => Object.defineProperty(navigator, 'canShare', { value: () => false, configurable: true }));
	await page.goto('/insights/year');
	await settled(page);
	await expect(page.getByRole('heading', { level: 1 })).toHaveText('Year & records');
	await expect(page.locator('header p')).toContainText(`${year.year} so far`);
	await expect(page.locator('.list-size .figure')).toHaveText(String(records.yard_list.total));

	// What stood out, each thing once: the year's birds, then the station's records.
	const tiles = page.locator('a.tile');
	await expect(tiles.filter({ hasText: 'Heard on the most days' })).toContainText(year.top.common_name);
	if (year.champions.rarest) await expect(tiles.filter({ hasText: 'Rarest find' })).toContainText(year.champions.rarest.confirmed ? 'Confirmed by you' : 'Identified by BirdNET');
	if (year.champions.dawn) await expect(tiles.filter({ hasText: 'First at dawn' })).toContainText(year.champions.dawn.common_name);
	if (year.champions.night) await expect(tiles.filter({ hasText: 'Most nights' })).toContainText(year.champions.night.common_name);
	for (const r of records.records) await expect(tiles.filter({ hasText: r.title }), `one card for “${r.title}”`).toHaveCount(1);
	for (const gone of ['Rarities', 'Most faithful', 'Backbone of your yard', 'What it’s based on']) await expect(page.getByText(gone), `“${gone}” is gone`).toHaveCount(0);

	// Species by month, or day by day: the choice is kept in the address.
	const count = page.getByRole('region', { name: 'How many species' });
	await expect(count.getByRole('button', { name: 'By month' })).toHaveAttribute('aria-pressed', 'true');
	await count.getByRole('button', { name: 'By day' }).click();
	await expect(page).toHaveURL(/by=day/);
	await expect(count.getByRole('button', { name: 'By day' })).toHaveAttribute('aria-pressed', 'true');
	await fitsAndReads(page, 'on Year & records');

	// The picture is drawn here in the browser and saved: nothing is sent anywhere.
	const sharing = page.waitForEvent('download');
	await page.getByRole('button', { name: 'Share as a picture' }).click();
	expect((await sharing).suggestedFilename()).toBe(`year-in-birds-${year.year}.png`);

	// An earlier year, by its button, when there is one.
	if (year.years.length > 1) {
		const earlier = year.years.find((y: number) => y < year.year);
		await page.getByRole('button', { name: `The year ${earlier}` }).click();
		await expect(page).toHaveURL(new RegExp(`year=${earlier}`));
		await expect(page.locator('header p')).toContainText(`${earlier}:`);
	}
	// A year nothing was heard in says so, and which years there are.
	await page.goto('/insights/year?year=2001');
	await settled(page);
	await expect(page.getByText('Nothing was heard in 2001.')).toBeVisible();
});

test('Research: days that stood out, how clearly birds come through, and how warm it was', async ({ page }) => {
	await page.goto('/insights/days');
	await settled(page);
	await expect(page.getByRole('heading', { level: 1 })).toHaveText('Busy and quiet days');
	const trends = await get(page, '/api/v2/insights/trends');
	if (trends.unusual.busy.length || trends.unusual.quiet.length) {
		await expect(page.locator('a.day')).toHaveCount(trends.unusual.busy.length + trends.unusual.quiet.length);
		const first = trends.unusual.busy[0] ?? trends.unusual.quiet[0];
		await expect(page.locator(`a.day[href="/journal/${first.date}"]`)).toContainText('usually');
	}
	await fitsAndReads(page, 'on Busy and quiet days');

	await page.goto('/insights/station');
	await settled(page);
	await expect(page.getByRole('heading', { level: 1 })).toHaveText('Station accuracy');
	await expect(page.getByRole('heading', { name: 'How clearly birds come through' })).toBeVisible();
	await expect(page.getByText('These numbers were worked out')).toHaveCount(0);
	await fitsAndReads(page, 'on Station accuracy');

	await page.goto('/insights/weather');
	await settled(page);
	await expect(page.getByRole('heading', { level: 1 })).toHaveText('Weather and song');
	const weather = await get(page, '/api/v2/insights/weather');
	if (weather.temperatures?.birds.length) {
		const warm = page.getByRole('region', { name: 'How warm it was when each bird was heard' });
		await expect(warm).toContainText('Every hour of the year');
		await expect(warm).toContainText(weather.temperatures.birds[0].common_name); // the coolest first
	}
	await fitsAndReads(page, 'on Weather and song');
});

test('a bird’s page says when in the year it is heard most', async ({ page }) => {
	const cardinal = (await get(page, '/api/v2/species')).items.find((b: { common_name: string }) => b.common_name === 'Northern Cardinal');
	const details = await get(page, `/api/v2/species/${cardinal.species_id}/insights`);
	// (Its patterns are a part of the page with an address of its own.)
	await page.goto(`/birds/${cardinal.species_id}?tab=patterns`);
	await settled(page);
	const peak = page.locator('#peak');
	if (details.peak.available) {
		// (A station that has listened through most of a year knows; the cardinal is here all year.)
		await expect(peak).toContainText(details.peak.even ? 'about equally all year' : 'heard on');
	} else {
		// Too young a station to say: it says so, and how far along it is, rather than claim a peak.
		await expect(peak).toContainText('Its peak weeks will show here once the station has listened for most of a year');
		await expect(peak).toContainText(`${details.peak.weeks} of ${details.peak.needed} weeks so far`);
	}
});
