import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';
import { clearOfBars } from './bars';

// Insights: it opens on the week's few findings, each with a link to where its numbers are; the
// tabs are This week, Seasons, Daily song, Year & records and Reports, with Research (the pages of
// numbers) at the end of the row. Each thing is on one page only, the old addresses lead to the
// new ones, and a page's choices are in its address. Nothing is saved.

const DEMO = { name: process.env.WRENNIE_USER ?? 'demo', password: process.env.WRENNIE_PASSWORD ?? 'maple-lane' };

const TABS = ['This week', 'Seasons', 'Daily song', 'Year & records', 'Reports', 'Research'];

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

test('Insights: This week is a few findings, each with its link, and the tabs', async ({ page }) => {
	type Finding = { title: string; body: string; link: string };
	const front: { first_listening_date: string | null; highlights: Finding[] } = await get(page, '/api/v2/insights');
	test.skip(!front.first_listening_date, 'the station has no history to find anything in yet');
	expect(front.highlights.length, 'four findings at most').toBeLessThanOrEqual(4);

	await page.goto('/insights');
	await settled(page);
	await expect(page.getByRole('heading', { level: 1 })).toHaveText('This week');

	// The tabs, in order, with Research at the end of the row; the one you are on says so.
	const nav = page.getByRole('navigation', { name: 'Insights' });
	const tabs = nav.getByRole('link');
	await expect(tabs).toHaveCount(TABS.length);
	for (const [i, name] of TABS.entries()) await expect(tabs.nth(i)).toContainText(name);
	await expect(tabs.first()).toHaveAttribute('aria-current', 'page');
	await expect(nav.locator('a[href="/insights/reports"]')).toHaveCount(1);

	// The strongest finding leads, in the dark card; up to three more stand under it.
	if (front.highlights.length) {
		const [first, ...rest] = front.highlights;
		const lead = page.locator('.headline-card');
		await expect(lead.getByRole('heading', { level: 2 })).toHaveText(first.title);
		await expect(lead).toContainText(first.body);
		await expect(lead.locator(`.acts a[href="${first.link}"]`), 'the lead links to where its numbers are').toHaveCount(1);
		const cards = page.locator('section.finding');
		await expect(cards).toHaveCount(rest.length);
		for (const [i, f] of rest.entries()) {
			await expect(cards.nth(i).getByRole('heading', { level: 2 })).toHaveText(f.title);
			await expect(cards.nth(i)).toContainText(f.body);
			await expect(cards.nth(i).locator('a.more-link')).toHaveAttribute('href', f.link);
		}
	} else {
		await expect(page.getByRole('heading', { name: 'A steady week' })).toBeVisible();
	}

	// What the page used to carry is gone: no list of topics, no note under every card.
	for (const gone of ['Where each topic stands', 'What it’s based on', 'These numbers were worked out', 'Likely this week'])
		await expect(page.getByText(gone), `“${gone}” is gone`).toHaveCount(0);
	await fitsAndReads(page, 'on This week');

	// Every address a finding can link to opens a page of Insights.
	const day = (await get(page, '/api/v2/insights/reports')).first;
	for (const [path, title] of [
		['/insights/seasons', 'Seasons'],
		['/insights/daily-song', 'Daily song'],
		['/insights/year', 'Year & records'],
		['/insights/nights', 'Night calls'],
		['/insights/weather', 'Weather and song'],
		['/insights/station#clarity', 'Station accuracy']
	]) {
		await page.goto(path);
		await expect(page.getByRole('heading', { level: 1 }), `at ${path}`).toHaveText(title);
	}
	await page.goto(`/insights/reports?period=week&day=${day}`);
	await expect(page.getByRole('heading', { level: 1 })).toContainText(day.slice(0, 4));
	await expect(nav.locator('[aria-current="page"]')).toHaveText('Reports');
});

test('Insights: the old addresses lead to the new pages', async ({ page }) => {
	for (const [old, now] of [
		['/insights/migration', '/insights/seasons'],
		['/insights/rhythm', '/insights/daily-song'],
		['/insights/records', '/insights/year'],
		['/insights/trends', '/insights/year'],
		['/insights/news', '/insights']
	]) {
		await page.goto(old);
		await expect(page, `${old} leads on`).toHaveURL(new RegExp(`${now}$`));
		await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
	}
});

test('Seasons: who is arriving, who has gone quiet, and who to listen for, in words', async ({ page }) => {
	const m = await get(page, '/api/v2/insights/migration');
	await page.goto('/insights/seasons');
	await settled(page);
	await expect(page.getByRole('heading', { level: 1 })).toHaveText('Seasons');

	const arriving = page.getByRole('region', { name: 'Arriving' });
	const quiet = page.getByRole('region', { name: 'Gone quiet' });
	const next = page.getByRole('region', { name: 'Listen for next' });
	await expect(arriving.locator('.bird-line')).toHaveCount(Math.min(5, m.arrivals.length));
	await expect(quiet.locator('.bird-line')).toHaveCount(Math.min(5, m.leaving.length + m.departed.length));
	if (m.arrivals.length) await expect(arriving).toContainText(m.arrivals[0].common_name);

	// Who to listen for is said in words, with the year as a strip: never a bare number.
	if (m.next.available && m.next.items.length) {
		const rows = next.locator('.bird-line');
		await expect(rows).toHaveCount(Math.min(5, m.next.items.length));
		await expect(rows.first()).toContainText(m.next.items[0].common_name);
		await expect(rows.first()).toContainText('Reported often near you');
		await expect(rows.first().getByRole('img', { name: /Through the year, reported near you most in/ })).toHaveCount(1);
		await expect(rows.first().locator('.strip i')).toHaveCount(48);
		await expect(rows.first().locator('.strip i.now')).toHaveCount(1);
		expect(await next.innerText(), 'no “52 of 100”, no percentages').not.toMatch(/\d+ of 100|%/);
	}

	// The rest of each list is one press away, and the address remembers it.
	const more = page.getByRole('button', { name: /Show every arrival/ });
	if (await more.count()) {
		await more.click();
		await expect(page).toHaveURL(/more=1/);
		await expect(arriving.locator('.bird-line')).toHaveCount(m.arrivals.length);
		await page.reload();
		await settled(page);
		await expect(arriving.locator('.bird-line')).toHaveCount(m.arrivals.length);
	}

	// The year, bird by bird: which birds is a choice kept in the address.
	const grid = page.getByRole('region', { name: 'The year, bird by bird' });
	const which = grid.getByRole('group', { name: 'Which birds' });
	await expect(which.getByRole('button', { name: 'Heard lately' })).toHaveAttribute('aria-pressed', 'true');
	await which.getByRole('button', { name: 'Every bird' }).click();
	await expect(page).toHaveURL(/show=all/);
	await expect(which.getByRole('button', { name: 'Every bird' })).toHaveAttribute('aria-pressed', 'true');
	await fitsAndReads(page, 'on Seasons');
});

test('Daily song: who sings first, and the best time to listen', async ({ page }) => {
	const r = await get(page, '/api/v2/insights/rhythm');
	await page.goto('/insights/daily-song');
	await settled(page);
	await expect(page.getByRole('heading', { level: 1 })).toHaveText('Daily song');
	if (r.dawn.length) {
		const first = page.getByRole('region', { name: 'Who sings first' });
		await expect(first).toContainText(r.dawn[0].common_name);
	}
	if (r.profile.bins.length) {
		const best = page.getByRole('region', { name: 'The best time to listen' });
		if (r.profile.busiest_hour) await expect(best.locator('.finding-line')).toContainText('Go out');
		await expect(best.getByRole('link', { name: /rain, wind and warmth/ })).toHaveAttribute('href', '/insights/weather');
	}
	if (r.clock.weeks.length) await expect(page.getByRole('heading', { name: 'A year of song, hour by hour' })).toBeVisible();
	await fitsAndReads(page, 'on Daily song');
});

test('Research: the numbers, a page each, and one view of every page', async ({ page }) => {
	await page.goto('/insights/research');
	await settled(page);
	await expect(page.getByRole('heading', { level: 1 })).toHaveText('Research');
	const nav = page.getByRole('navigation', { name: 'Insights' });
	await expect(nav.locator('[aria-current="page"]')).toContainText('Research');
	const cards = page.locator('a.research-card');
	await expect(cards).toHaveCount(7);
	for (const path of ['explore', 'station', 'weather', 'arrivals', 'nights', 'days']) await expect(page.locator(`a.research-card[href="/insights/${path}"]`)).toHaveCount(1);
	await expect(cards.last()).toContainText('Download everything');
	await expect(cards.last()).toHaveAttribute('href', /\/api\/v2\//);
	await fitsAndReads(page, 'on Research');

	// Each has the way back above its title.
	await page.locator('a.research-card[href="/insights/nights"]').click();
	await expect(page).toHaveURL(/\/insights\/nights$/);
	await settled(page);
	await expect(page.getByRole('heading', { level: 1 })).toHaveText('Night calls');
	const trail = page.getByRole('navigation', { name: 'Breadcrumb' });
	await expect(trail.getByRole('link', { name: 'Research' })).toHaveAttribute('href', '/insights/research');
	const night = (await get(page, '/api/v2/insights/rhythm')).night;
	if (night.nights.some((n: { calls: number }) => n.calls > 0)) {
		await expect(page.getByRole('heading', { name: 'Calls each night' })).toBeVisible();
		if (night.species.length) await expect(page.getByRole('region', { name: 'Who was calling' })).toContainText(night.species[0].common_name);
	}
	await fitsAndReads(page, 'on Night calls');

	// Arrival dates: a row an arrival, the first sixteen until asked for the rest.
	const table = (await get(page, '/api/v2/insights/migration')).arrival_table;
	await page.goto('/insights/arrivals');
	await settled(page);
	await expect(page.getByRole('heading', { level: 1 })).toHaveText('Arrival dates');
	if (table.length) await expect(page.locator('table.plain tbody tr')).toHaveCount(Math.min(16, table.length));
	await fitsAndReads(page, 'on Arrival dates');

	// No page offers a Simple and a Detailed version of itself.
	for (const path of ['/insights', '/insights/seasons', '/insights/weather', '/insights/explore']) {
		await page.goto(path);
		await settled(page);
		await expect(page.getByRole('group', { name: 'How much detail' }), `on ${path}`).toHaveCount(0);
		await expect(page.getByRole('button', { name: 'Detailed', exact: true }), `on ${path}`).toHaveCount(0);
	}

	// Explore: a stretch of time of one's own, and every detection as a spreadsheet, for everyone.
	await expect(page.getByRole('heading', { level: 1 })).toHaveText('Explore the data');
	const controls = page.getByRole('region', { name: 'What to show' });
	await controls.getByRole('group', { name: 'Period' }).getByRole('button', { name: 'Custom' }).click();
	await expect(controls.getByLabel('From', { exact: true })).toBeVisible();
	await expect(controls.getByLabel('To', { exact: true })).toBeVisible();
	await expect(page.getByRole('link', { name: 'Every detection (CSV)' })).toHaveAttribute('href', /\/api\/v2\//);
	// The chart's title is what it measures, never a "Loading…" left behind.
	await expect(page.locator('.chart-panel h2')).not.toHaveText(/Loading/);
});

test('Station accuracy: the hours the station missed are told on the reader’s clock', async ({ page }) => {
	const topic = await get(page, '/api/v2/insights/station');
	const gaps = [
		{ from: '2026-10-12 13:00', to: '2026-10-12 18:00', hours: 5 },
		{ from: '2026-10-08 22:00', to: '2026-10-09 00:00', hours: 2 }
	];
	await page.route('**/api/v2/insights/station', (route) => route.fulfill({ json: { ...topic, listening: { ...topic.listening, gaps } } }));
	await page.goto('/insights/station');
	await expect(page.locator('.gaps li > span:first-child')).toHaveText(['Monday, October 12, 1:00 PM to 6:00 PM', 'Thursday, October 8, 10:00 PM to Oct 9 12:00 AM']);
});

test('Reports: the birds left out of the table are said to be heard on a day, never on less', async ({ page }) => {
	const report = await get(page, '/api/v2/insights/reports?period=week');
	test.skip(!report.birds.length, 'nothing was heard that week');
	const birds = [...report.birds.slice(0, 3)];
	birds[birds.length - 1] = { ...birds[birds.length - 1], days: 1 };
	await page.route('**/api/v2/insights/reports?*', (route) => route.fulfill({ json: { ...report, birds, birds_total: birds.length + 2 } }));
	await page.goto('/insights/reports');
	await expect(page.getByText(/^And 2 more birds, /)).toHaveText('And 2 more birds, each heard on 1 day.');
});
