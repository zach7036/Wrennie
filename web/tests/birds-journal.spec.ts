import fs from 'node:fs';
import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';
import { csvField, stamp, toCsv } from '../src/lib/csv';
import { clearOfBars } from './bars';

// Pages that grew to cover what BirdNET-Pi's did: the Birds page over a stretch of time and as a
// spreadsheet, the Journal's filter, keys and visits, the eBird checklist's details, and the field
// guides a bird's page links to. Whatever a test saves it puts back; files are made in the browser
// or by the station, and nothing leaves it.

const DEMO = { name: process.env.WRENNIE_USER ?? 'demo', password: process.env.WRENNIE_PASSWORD ?? 'maple-lane' };

let csrf = '';
let settingsBefore: Record<string, unknown> = {};

const get = async (page: Page, path: string) => (await page.request.get(path)).json();
const count = (n: number) => new Intl.NumberFormat('en-US').format(n);

test.describe('a spreadsheet, in plain logic', () => {
	test.skip(({ isMobile, colorScheme }) => isMobile || colorScheme === 'dark', 'the same everywhere');

	test('a field stays one field, and never becomes a formula', () => {
		expect(csvField('Blue Jay')).toBe('Blue Jay');
		expect(csvField('Oak Hill, the yard')).toBe('"Oak Hill, the yard"');
		expect(csvField('the "big" one')).toBe('"the ""big"" one"');
		expect(csvField('two\nlines')).toBe('"two\nlines"');
		expect(csvField('=1+1')).toBe("'=1+1");
		expect(csvField('@home')).toBe("'@home");
		expect(csvField(-5)).toBe('-5'); // a number is a number
		expect(toCsv([['a', 'b'], ['c, d', 2]])).toBe('a,b\r\n"c, d",2\r\n');
		// A moment, on the station's clock, as a spreadsheet reads it (midnight is 00, not 24).
		expect(stamp(Date.UTC(2026, 9, 1, 12, 5), 'America/New_York')).toBe('2026-10-01 08:05');
		expect(stamp(Date.UTC(2026, 9, 1, 4, 0), 'America/New_York')).toBe('2026-10-01 00:00');
		expect(stamp(Date.UTC(2026, 0, 15, 23, 59), 'Europe/Berlin')).toBe('2026-01-16 00:59');
	});
});

test.beforeEach(async ({ page }) => {
	const answer = await page.request.post('/api/v2/auth/login', { data: DEMO });
	expect(answer.ok(), 'signing in to the demo station').toBeTruthy();
	csrf = (await answer.json()).csrf;
	settingsBefore = await get(page, '/api/v2/settings');
});

test.afterEach(async ({ page }) => {
	const now = await get(page, '/api/v2/settings');
	if (now.revision !== settingsBefore.revision) {
		const { revision: _revision, applied_revision: _applied, ...settings } = settingsBefore;
		await page.request.put('/api/v2/settings', { data: { revision: now.revision, settings }, headers: { 'X-CSRF-Token': csrf } });
	}
});

/** Fewer birds than this on the day so far: it has hardly begun (the small hours, a night bird or
 * a few), and the tests that want a full day look at yesterday instead. */
const HARDLY_BEGUN = 6;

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

test('Birds: a stretch of time, the order, and a spreadsheet of what is shown', async ({ page }) => {
	const [all, week] = await Promise.all([get(page, '/api/v2/species'), get(page, '/api/v2/birds/heard?period=7d')]);
	const listed = new Set(all.items.map((s: { species_id: number }) => s.species_id));
	const heard: { species_id: number; events: number; days: number; best_conf: number }[] = week.birds.filter((b: { species_id: number }) => listed.has(b.species_id));
	expect(heard.length, 'the demo has heard birds this week').toBeGreaterThan(0);

	await page.goto('/birds');
	await settled(page);
	await page.getByLabel('Heard when').selectOption('7d');
	// The choice is in the address, under its own name.
	await expect(page).toHaveURL(/[?&]heard=7d(&|$)/);
	await expect(page.locator('.page-top .lede')).toContainText(`heard in the last 7 days, of ${count(all.total)} in all.`);
	const chips = page.getByRole('group', { name: 'Filter birds' });
	await expect(chips.getByRole('button', { name: /^All/ })).toContainText(String(heard.length));
	// Birds that don't count aren't on this page any more: Review has them, under "Set aside".
	await expect(chips.getByRole('button', { name: /^Possible birds/ })).toHaveCount(0);

	// Most heard: each card says how much, and the first is the most.
	await page.getByLabel('Sort birds').selectOption('count');
	const most = heard.reduce((a, b) => (b.events > a.events ? b : a));
	await expect(page.locator('.bird .nums').first()).toContainText(`${count(most.events)} heard`);
	await expect(page.locator('.bird .nums').first()).toContainText(`${most.days} day`);
	await fitsAndReads(page, 'on Birds over the last 7 days');

	// What is shown is what is saved, in the same order.
	const saving = page.waitForEvent('download');
	await page.getByRole('button', { name: 'Export' }).click();
	const file = await saving;
	expect(file.suggestedFilename()).toBe(`birds-7d-${all.today}.csv`);
	const text = fs.readFileSync(await file.path(), 'utf8');
	expect(text.charCodeAt(0), 'the mark that tells Excel it is UTF-8').toBe(0xfeff);
	const lines = text.slice(1).trimEnd().split('\r\n');
	expect(lines[0]).toBe('Common name,Scientific name,Detections,Days heard,Clearest score,First heard,Last heard,Confirmed by you');
	expect(lines.length).toBe(heard.length + 1);
	const first = (await page.locator('.bird .name').first().textContent()) ?? '';
	expect(lines[1].startsWith(`${csvField(first)},`), `the first line is the first bird shown (${first})`).toBeTruthy();
	expect(lines[1]).toContain(`,${most.events},${most.days},${most.best_conf.toFixed(2)},`);
	expect(lines[1]).toMatch(/,\d{4}-\d{2}-\d{2} \d{2}:\d{2},\d{4}-\d{2}-\d{2} \d{2}:\d{2},(yes|no)$/);

	// A to Z: by name, and that is in the address as well.
	await page.getByLabel('Sort birds').selectOption('name');
	await expect(page).toHaveURL(/[?&]sort=name(&|$)/);
	const names = await page.locator('.bird .name').allTextContents();
	expect(names, 'the birds in the order of their names').toEqual([...names].sort((a, b) => a.localeCompare(b)));

	// Any time again: everything, and the address says nothing about a stretch of time.
	await page.getByLabel('Heard when').selectOption('any');
	await expect(chips.getByRole('button', { name: /^All/ })).toContainText(String(all.total));
	await expect(page.locator('.page-top .lede')).toContainText(`${count(all.total)} species`);
	await expect(page).not.toHaveURL(/heard=/);

	// A link can open a stretch of time; and a link from before the choices had these names
	// ("?period=", "?filter=") still opens the same birds.
	await page.goto('/birds?heard=30d');
	await settled(page);
	await expect(page.getByLabel('Heard when')).toHaveValue('30d');
	await expect(page.locator('.page-top .lede')).toContainText('heard in the last 30 days');
	await page.goto('/birds?period=7d&filter=check');
	await settled(page);
	await expect(page).toHaveURL(/\/birds\?(show=unconfirmed&heard=7d|heard=7d&show=unconfirmed)$/);
	await expect(page.getByLabel('Heard when')).toHaveValue('7d');
	await expect(chips.getByRole('button', { name: /^Identified by BirdNET/ })).toHaveAttribute('aria-pressed', 'true');
});

test('Journal: find a bird, turn the days with the arrow keys, and open a visit to its detections', async ({ page, isMobile }) => {
	const station = await get(page, '/api/v2/station');
	const today: string = station.local_date;
	const dayBefore = (date: string) => new Date(Date.parse(`${date}T12:00:00Z`) - 86_400_000).toISOString().slice(0, 10);
	type Lane = {
		species_id: number;
		common_name: string;
		sci_name: string;
		events: number;
		visits: { start_utc_ms: number; end_utc_ms: number; events: number; clip_event_id: number | null }[];
	};
	type Day = { lanes: Lane[]; summary: { events: number }; aside: { common_name: string; detections: number }[] };
	// A day the demo heard several birds on: today, or yesterday while today has hardly begun (the
	// demo's history stops where it was made, and one made in the small hours has an owl or a few to
	// its name: a short day, whose timeline doesn't fill the window).
	let date = today;
	let day: Day = await get(page, `/api/v2/days/${date}`);
	if (day.lanes.length < HARDLY_BEGUN) {
		date = dayBefore(today);
		day = await get(page, `/api/v2/days/${date}`);
	}
	const lanes = day.lanes;
	expect(lanes.length, 'the demo heard several birds on its latest whole day').toBeGreaterThan(2);
	const here = date === today ? '/journal' : `/journal/${date}`;
	const onThisDay = new RegExp(`${here}$`);
	/** On this day still, whatever of the page's choices its address holds. */
	const stillThisDay = (url: URL) => url.pathname === here;

	await page.goto(here);
	await settled(page);
	await expect(page.locator('.lane')).toHaveCount(lanes.length);

	// The day in a sentence and three facts, no more: its detections, its busiest hour, its weather
	// (the last two only where the station knows them). The day's visits, first song and last call
	// are in the chart, not said again above it.
	const facts = page.locator('.story .facts li');
	await expect(facts.first()).toHaveText(`${count(day.summary.events)} ${day.summary.events === 1 ? 'detection' : 'detections'}`);
	expect(await facts.count(), 'the facts over the chart').toBeLessThanOrEqual(3);
	await expect(page.locator('.story')).not.toContainText(/First song|Last call|\bvisits?\b/);
	// "Play the day" stays, wherever the day kept a recording.
	if (lanes.some((l) => l.visits.some((v) => v.clip_event_id !== null))) await expect(page.getByRole('button', { name: 'Play the day' })).toBeVisible();
	// Birds heard clearly but set aside as unlikely here that week: one quiet line under the chart,
	// with the way to the page that says why. Not a line of the chart, and not counted.
	const aside = page.locator('.aside-note');
	if (day.aside.length) {
		await expect(aside).toContainText('Set aside as unlikely this week:');
		for (const bird of day.aside) await expect(aside).toContainText(`${bird.common_name} (${count(bird.detections)}`);
		await expect(aside.getByRole('link', { name: 'See why' })).toHaveAttribute('href', '/review/set-aside');
		for (const bird of day.aside) expect(lanes.some((l) => l.common_name === bird.common_name), `${bird.common_name} has no line in the chart`).toBe(false);
	} else await expect(aside).toHaveCount(0);

	// The strip of days is the last seven, today at its right-hand end (not a calendar's week, with
	// days still to come standing empty after today).
	const strip = page.getByRole('navigation', { name: 'The last seven days' });
	await expect(strip.locator('.wd')).toHaveCount(7);
	await expect(strip.locator('.wd').last()).toHaveAttribute('href', '/journal');
	await expect(strip.locator('.wd.future')).toHaveCount(0);
	await expect(page.getByRole('button', { name: 'The seven days after' })).toBeDisabled();

	// Find a bird: only the lanes whose name holds what was typed.
	const word = lanes[0].common_name.split(' ').pop()!.toLowerCase();
	const matching = lanes.filter((l) => `${l.common_name} ${l.sci_name}`.toLowerCase().includes(word)).length;
	const find = page.getByLabel('Find a bird in this day');
	await find.fill(word);
	await expect(page.locator('.lane')).toHaveCount(matching);
	await expect(page.locator('.find-count')).toHaveText(`${matching} of ${lanes.length} birds`);
	// While typing, the arrows move through what is typed, not through the days. (What is typed goes
	// into the address once the typing pauses, so the day is found again as it was left.)
	await page.keyboard.press('ArrowLeft');
	await expect(page).toHaveURL(stillThisDay);
	await expect(page).toHaveURL((url) => stillThisDay(url) && url.searchParams.get('find') === word);
	await find.fill('no such bird anywhere');
	await expect(page.getByText('No bird heard on this day matches')).toBeVisible();
	await page.getByRole('button', { name: 'Show them all' }).click();
	await expect(page.locator('.lane')).toHaveCount(lanes.length);
	await expect(page).toHaveURL(onThisDay);

	// A visit of several detections opens to each of them, as they were heard. (The one picked is a
	// bird's last visit of the day, and the latest of those: nothing later is drawn over it, however
	// narrow the screen and however full the day.)
	const lastOf = (l: Lane) => l.visits[l.visits.length - 1];
	const lane =
		lanes.filter((l) => l.visits.length && lastOf(l).events > 1).sort((x, y) => lastOf(y).start_utc_ms - lastOf(x).start_utc_ms)[0] ??
		lanes.find((l) => l.visits.some((v) => v.events > 1));
	if (lane) {
		const at = lastOf(lane).events > 1 ? lane.visits.length - 1 : lane.visits.findIndex((v) => v.events > 1);
		const visit = lane.visits[at];
		const row = page.getByRole('group', { name: new RegExp(`^${lane.common_name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}, `) });
		await row.locator('.blk').nth(at).click();
		const opener = page.getByRole('button', { name: /the visit’s \d+ detections/ });
		await expect(opener).toHaveText(new RegExp(`Show the visit’s ${count(visit.events)} detections`));
		await opener.click();
		const listed = (
			await get(page, `/api/v2/events?species_id=${lane.species_id}&from_ms=${visit.start_utc_ms}&to_ms=${visit.end_utc_ms}&counted=true&limit=200`)
		).items.reverse();
		expect(listed.length).toBe(Math.min(visit.events, 200));
		const rows = page.locator('.dets li');
		await expect(rows).toHaveCount(listed.length);
		await expect(rows.first().getByRole('link', { name: /^Open/ })).toHaveAttribute('href', `/detections/${listed[0].id}`);
		const recorded = listed.findIndex((e: { clip: unknown }) => e.clip);
		if (recorded >= 0) {
			const listen = rows.nth(recorded).getByRole('button', { name: /^Listen/ });
			await listen.click();
			await expect(listen).toHaveAttribute('aria-pressed', 'true');
		}
		await fitsAndReads(page, 'on the Journal with a visit opened');
		await opener.click();
		await expect(rows).toHaveCount(0);
	}

	// ← turns to the day before, → back again; a swipe does the same on a phone.
	const earlier = dayBefore(date);
	await page.locator('h1').click();
	await page.keyboard.press('ArrowLeft');
	await expect(page).toHaveURL(new RegExp(`/journal/${earlier}$`));
	await page.keyboard.press('ArrowRight');
	await expect(page).toHaveURL(onThisDay);
	if (date === today) {
		await page.keyboard.press('ArrowRight'); // there is no tomorrow yet
		await expect(page).toHaveURL(/\/journal$/);
	}
	if (isMobile) {
		await settled(page);
		await page.evaluate(() => {
			const el = document.querySelector('h1')!;
			const touch = (x: number, y: number) => new Touch({ identifier: 1, target: el, clientX: x, clientY: y });
			el.dispatchEvent(new TouchEvent('touchstart', { bubbles: true, touches: [touch(110, 120)], changedTouches: [touch(110, 120)] }));
			el.dispatchEvent(new TouchEvent('touchend', { bubbles: true, touches: [], changedTouches: [touch(250, 128)] }));
		});
		await expect(page).toHaveURL(new RegExp(`/journal/${earlier}$`));
	}
});

test('Journal: Back returns to the day as it was left, and a link opens the day at one bird', async ({ page }) => {
	const today: string = (await get(page, '/api/v2/station')).local_date;
	type Lane = { species_id: number; common_name: string; visits: { start_utc_ms: number; events: number; clip_event_id: number | null }[] };
	let date = today;
	let lanes: Lane[] = (await get(page, `/api/v2/days/${date}`)).lanes;
	if (lanes.length < HARDLY_BEGUN) {
		date = new Date(Date.parse(`${today}T12:00:00Z`) - 86_400_000).toISOString().slice(0, 10);
		lanes = (await get(page, `/api/v2/days/${date}`)).lanes;
	}
	test.skip(lanes.length < 2, 'the demo heard too little on its latest day');
	const here = date === today ? '/journal' : `/journal/${date}`;
	await page.goto(here);
	await settled(page);

	// Pick a visit (a bird's last of the day, the latest of those: nothing later is drawn over it),
	// then look for its bird by name: both are in the address.
	const lastOf = (l: Lane) => l.visits[l.visits.length - 1];
	const lane = [...lanes].sort((x, y) => lastOf(y).start_utc_ms - lastOf(x).start_utc_ms)[0];
	const visit = lastOf(lane);
	const named = (l: Lane) => page.getByRole('group', { name: new RegExp(`^${l.common_name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}, `) });
	await named(lane).locator('.blk').last().click();
	const bar = page.getByRole('region', { name: 'The visit you picked' });
	await expect(bar).toBeVisible();
	const picked = (url: URL) => url.pathname === here && url.searchParams.get('bird') === String(lane.species_id) && url.searchParams.get('visit') === String(visit.start_utc_ms);
	await expect(page).toHaveURL(picked);
	const word = lane.common_name.split(' ').pop()!.toLowerCase();
	const find = page.getByLabel('Find a bird in this day');
	await find.fill(word);
	await expect(page).toHaveURL((url) => picked(url) && url.searchParams.get('find') === word);
	const shown = await page.locator('.lane').count();

	// Off to the detection's own page, and Back: the same day, the same visit in its bar, the same
	// birds found. A reload keeps them too.
	await bar.getByRole('link', { name: 'Open the detection' }).click();
	await expect(page).toHaveURL(/\/detections\/\d+$/);
	await page.goBack();
	for (const again of ['Back', 'a reload']) {
		await expect(page, `the address after ${again}`).toHaveURL((url) => picked(url) && url.searchParams.get('find') === word);
		await expect(bar.locator('#visit-title'), `the picked visit after ${again}`).toHaveText(lane.common_name);
		await expect(named(lane).locator('.blk.sel'), `the visit marked in the chart after ${again}`).toHaveCount(1);
		await expect(find, `what was looked for after ${again}`).toHaveValue(word);
		await expect(page.locator('.lane')).toHaveCount(shown);
		if (again === 'Back') await page.reload();
	}

	// Another day keeps what is being looked for, and nothing of the visit: that was this day's.
	await page.locator('h1').click();
	await page.keyboard.press('ArrowLeft');
	await expect(page).toHaveURL((url) => url.pathname !== here && url.pathname.startsWith('/journal/') && url.searchParams.get('find') === word && !url.searchParams.has('visit'));
	await expect(bar).toHaveCount(0);

	// A link that opens the day at one bird (the bird's own page gives one): its line is marked, in
	// view, and nothing is picked or played for the reader.
	const other = lanes.find((l) => l.species_id !== lane.species_id)!;
	await page.goto(`${here}?bird=${other.species_id}`);
	await settled(page);
	const asked = page.locator('.lane.asked');
	await expect(asked).toHaveCount(1);
	await expect(asked.locator('.lane-name')).toHaveText(other.common_name);
	await expect(asked).toBeInViewport();
	await expect(bar).toHaveCount(0);
	await expect(page.locator('.playerbar')).toBeHidden();
});

test('Explore: the eBird checklist’s details, a look at the file, and what was typed remembered', async ({ page }) => {
	await page.goto('/insights/explore');
	await settled(page);
	await page.getByRole('button', { name: 'eBird checklists…' }).click();
	const dialog = page.getByRole('dialog', { name: 'Checklists for eBird' });
	await expect(dialog).toBeVisible();
	const from = await dialog.getByLabel('From').inputValue();
	const to = await dialog.getByLabel('To', { exact: true }).inputValue();
	const plain = await get(page, `/api/v2/export/ebird?from=${from}&to=${to}`);
	const download = dialog.getByRole('link', { name: 'Download the file' });
	const preview = dialog.getByRole('region', { name: 'What the file will hold' });

	if (plain.lines === 0) {
		// Nobody has confirmed a bird in these dates: it says so, and there is nothing to download.
		await expect(preview).toContainText('there is nothing to send');
		await expect(dialog.getByRole('button', { name: 'Download the file' })).toBeDisabled();
		return;
	}
	await expect(preview).toContainText(`${count(plain.lines)} line`);
	await expect(preview.locator('tbody tr')).toHaveCount(Math.min(plain.lines, 6));
	await expect(preview.locator('tbody tr').first()).toContainText('Stationary');
	await fitsAndReads(page, 'on Explore with the eBird dialog open');

	// What is typed is checked as it is typed.
	await dialog.getByLabel('Location name').fill('Maple Lane, the yard');
	await dialog.getByLabel(/State or province/).fill('ny');
	await dialog.getByLabel(/Country/).fill('U1');
	await expect(dialog.getByText('Two letters, like US, CA or GB.')).toBeVisible();
	await expect(dialog.getByRole('button', { name: 'Download the file' })).toBeDisabled();
	await dialog.getByLabel(/Country/).fill('us');
	await dialog.getByRole('radio', { name: /Incidental/ }).check();
	await dialog.getByLabel('People listening').fill('2');
	await expect(preview.locator('tbody tr').first()).toContainText('Incidental');
	await expect(preview.locator('tbody tr').first()).toContainText('Maple Lane, the yard');

	const saving = page.waitForEvent('download');
	await download.click();
	const file = await saving;
	expect(file.suggestedFilename()).toBe('wrennie-ebird.csv');
	const lines = fs.readFileSync(await file.path(), 'utf8').trimEnd().split(/\r?\n/);
	expect(lines.length).toBe(plain.lines);
	expect(lines[0]).toContain('"Maple Lane, the yard"');
	expect(lines[0]).toContain(',NY,US,Incidental,2,,N,');
	await expect(dialog).toBeHidden();

	// The next time, it is as it was left.
	await page.getByRole('button', { name: 'eBird checklists…' }).click();
	await expect(dialog.getByLabel('Location name')).toHaveValue('Maple Lane, the yard');
	await expect(dialog.getByLabel(/State or province/)).toHaveValue('NY');
	await expect(dialog.getByLabel(/Country/)).toHaveValue('US');
	await expect(dialog.getByRole('radio', { name: /Incidental/ })).toBeChecked();
	await expect(dialog.getByLabel('People listening')).toHaveValue('2');
	await dialog.getByRole('button', { name: 'Cancel' }).click();
	await expect(dialog).toBeHidden();
});

test('Field guides: the ones the station chose are the ones a bird’s page links to', async ({ page }) => {
	const bird = (await get(page, '/api/v2/species')).items[0];
	const before: { key: string; label: string; href: string }[] = (await get(page, `/api/v2/species/${bird.species_id}`)).links;
	expect(before.map((g) => g.key)).toContain('xenocanto');

	await page.goto(`/birds/${bird.species_id}`);
	await settled(page);
	const guides = page.locator('#guides a');
	await expect(guides).toHaveCount(before.length);
	const wikipedia = guides.filter({ hasText: 'Wikipedia' });
	await expect(wikipedia).toHaveAttribute('href', /^https:\/\/[a-z]+\.wikipedia\.org\//);
	await expect(wikipedia).toHaveAttribute('target', '_blank');
	await expect(wikipedia).toHaveAttribute('rel', 'noopener noreferrer');

	await page.goto('/station/settings/appearance');
	await settled(page);
	const card = page.getByRole('region', { name: 'Field guides' });
	await card.getByRole('checkbox', { name: /xeno-canto/ }).uncheck();
	await fitsAndReads(page, 'on Settings → Appearance & units');
	await page.getByRole('button', { name: 'Save changes' }).click();
	await expect.poll(async () => (await get(page, '/api/v2/settings')).appearance.guides).toEqual(['allaboutbirds', 'wikipedia']);

	await page.goto(`/birds/${bird.species_id}`);
	await settled(page);
	await expect(guides).toHaveCount(before.length - 1);
	await expect(guides.filter({ hasText: 'xeno-canto' })).toHaveCount(0);
});

test('A bird’s page: its parts have their own addresses, and one “At your station” box says where it stands', async ({ page }) => {
	const bird = (await get(page, '/api/v2/species')).items[0];
	const detail = await get(page, `/api/v2/species/${bird.species_id}`);
	await page.goto(`/birds/${bird.species_id}`);
	await settled(page);
	await expect(page.getByRole('heading', { level: 1 })).toHaveText(bird.common_name);
	const parts = page.getByRole('navigation', { name: 'Parts of this page' });
	await expect(parts.getByRole('link', { name: 'Overview' })).toHaveAttribute('aria-current', 'page');

	// Where the bird stands, whose word that rests on, and everything its owner decides about it are
	// in one box: what "Is this bird here?", "At your station" and "Manage this bird" used to be.
	const box = page.getByRole('region', { name: 'At your station' });
	await expect(box).toHaveCount(1);
	await expect(page.getByRole('heading', { name: /^(Is this bird here\?|Manage this bird)$/ })).toHaveCount(0);
	await expect(box.locator('.standing')).toContainText('Counts.'); // (a bird on the list is one that counts)
	await expect(box.locator('.mark')).toHaveText(detail.stats.confirmed ? 'Confirmed by you' : 'Identified by BirdNET');
	await expect(box.getByRole('button', { name: 'Yes, I have this bird' })).toHaveCount(detail.stats.confirmed ? 0 : 1);
	// How likely it is here: in words, with what the number is out of, and the year in bars.
	if (detail.likely) {
		await expect(box.locator('.likely-top')).toContainText(/(Likely|Possible|Unlikely) here now/);
		await expect(box.locator('.likely-top')).toContainText(`${detail.likely.now} on a scale of 0 to 100`);
		await expect(box.getByRole('img', { name: /through the year/ })).toBeVisible();
		await expect(box.locator('.likely .caption')).toContainText('How often people near you report it, through the year.');
	}
	await expect(box.getByLabel('Alerts')).toHaveValue(detail.prefs.alerts);
	await expect(box.getByLabel('Counts from a score of')).toHaveValue(detail.prefs.min_conf == null ? '' : String(detail.prefs.min_conf));
	await expect(box.getByRole('button', { name: 'Never count this bird' })).toBeVisible();
	// Its last day is a link into the Journal, which opens at this bird.
	await expect(page.getByRole('link', { name: 'Its last day in the Journal' })).toHaveAttribute('href', `/journal/${detail.stats.last_date}?bird=${bird.species_id}`);
	await fitsAndReads(page, 'on a bird’s page');

	// Deleting asks first, and says that only the sound goes.
	const remove = box.getByRole('button', { name: /^Delete its recordings/ });
	if (await remove.count()) {
		await remove.click();
		const asks = page.getByRole('dialog');
		await expect(asks).toContainText('Only the sound goes: its detections stay, so every count stays as it is.');
		await expect(asks).toContainText('Recently deleted for 30 days');
		await fitsAndReads(page, 'on a bird’s page, asked about deleting');
		await asks.getByRole('button', { name: 'Cancel' }).click();
		await expect(asks).toHaveCount(0);
	}

	// A part of the page is in the address, so a link can open it and Back returns to it.
	await parts.getByRole('link', { name: 'Patterns' }).click();
	await expect(page).toHaveURL(/\?tab=patterns$/);
	await expect(parts.getByRole('link', { name: 'Patterns' })).toHaveAttribute('aria-current', 'page');
	await expect(page.locator('#peak')).toBeVisible();
	await fitsAndReads(page, 'on a bird’s patterns');
	await page.goto('/birds');
	await settled(page);
	await page.goBack();
	await expect(page).toHaveURL(/\?tab=patterns$/);
	await expect(parts.getByRole('link', { name: 'Patterns' })).toHaveAttribute('aria-current', 'page');
	const recordings = parts.getByRole('link', { name: /^Recordings/ });
	if (await recordings.count()) {
		await page.goto(`/birds/${bird.species_id}?tab=recordings`);
		await settled(page);
		await expect(recordings).toHaveAttribute('aria-current', 'page');
		// The whole of the week's visits, once asked for, is in the address too.
		const more = page.getByRole('button', { name: /^Show all \d+ visits/ });
		if (await more.count()) {
			await more.click();
			await expect(page).toHaveURL(/[?&]visits=1(&|$)/);
		}
	}

	// A link to its rules, or to deleting its recordings (Recordings has one), lands on the box.
	await page.goto(`/birds/${bird.species_id}#data`);
	await settled(page);
	await expect(box.getByRole('button', { name: 'Never count this bird' })).toBeInViewport();
	// On the box itself, wherever the pictures and charts that arrive above it have pushed it (or as
	// far as the page goes).
	await expect
		.poll(() => box.evaluate((el) => el.getBoundingClientRect().top < 120 || window.scrollY + window.innerHeight >= document.documentElement.scrollHeight - 2))
		.toBe(true);
});

test('A bird’s page: “Yes, I have this bird” and “Never count this bird” are each taken back where they were given', async ({ page }) => {
	const all = await get(page, '/api/v2/species');
	const bird = all.items.find((s: { confirmed: boolean }) => !s.confirmed);
	test.skip(!bird, 'every bird here is confirmed already');
	const path = `/api/v2/species/${bird.species_id}`;
	const stats = async () => (await get(page, path)).stats;
	const before = await stats();
	test.skip(before.verdict !== null, 'the bird already has its owner’s word');
	try {
		await page.goto(`/birds/${bird.species_id}`);
		await settled(page);
		const box = page.getByRole('region', { name: 'At your station' });
		await expect(box.locator('.mark')).toHaveText('Identified by BirdNET');

		// Yes: your word on the whole bird, with nothing to listen to.
		await box.getByRole('button', { name: 'Yes, I have this bird' }).click();
		await expect(box.locator('.mark')).toHaveText('Confirmed by you');
		await expect(box.getByRole('status')).toContainText('Confirmed.');
		expect((await stats()).confirmed, 'the station has your yes').toBe(true);
		// The button that takes it back stands where "Yes" was, and the keyboard is on it.
		const undo = box.getByRole('button', { name: /^Undo/ });
		await expect(undo).toBeFocused();
		await expect(box.getByRole('button', { name: 'Yes, I have this bird' })).toHaveCount(0);
		await fitsAndReads(page, 'on a bird’s page, just confirmed');
		await undo.click();
		await expect(box.locator('.mark')).toHaveText('Identified by BirdNET');
		expect((await stats()).verdict, 'and the yes is taken back').toBeNull();

		// "Never count this bird" lives here and nowhere else; "Count this bird again" takes its place.
		await box.getByRole('button', { name: 'Never count this bird' }).click();
		await expect(box.locator('.standing')).toContainText('Left out.');
		await expect(box.getByRole('button', { name: 'Yes, I have this bird' })).toHaveCount(0);
		expect((await stats()).standing).toBe('never');
		await fitsAndReads(page, 'on the page of a bird that is left out');
		await box.getByRole('button', { name: 'Count this bird again' }).click();
		await expect(box.locator('.standing')).not.toContainText('Left out.');
		const after = await stats();
		expect([after.standing, after.verdict, after.events], 'the bird is as it was').toEqual([before.standing, before.verdict, before.events]);
	} finally {
		// (Whatever happened above, the demo station has its bird back as it was.)
		if ((await stats()).verdict !== before.verdict) await page.request.delete(`${path}/verdict`, { headers: { 'X-CSRF-Token': csrf } });
	}
});

test('Birds: the page opens straight onto its birds', async ({ page }) => {
	const all = await get(page, '/api/v2/species');
	test.skip(!all.items.length, 'no bird has been counted here yet');
	await page.goto('/birds');
	await settled(page);
	// The comings and goings are told in Insights → Migration: here the birds themselves come first,
	// in view without scrolling.
	await expect(page.getByRole('heading', { name: /comings and goings/i })).toHaveCount(0);
	const first = page.locator('.bird').first();
	await expect(first).toBeVisible();
	const top = (await first.boundingBox())!.y;
	expect(top, 'the first bird starts within the first screen').toBeLessThan(page.viewportSize()!.height - 150);
	// Nothing is laid over a bird's photograph: what there is to say about it is in the words under it.
	await expect(page.locator('.bird .art').locator('.chip, a, button')).toHaveCount(0);

	// The birds heard most come first, as the page opens. And each of the two choices above them
	// opens wherever its pill is pressed: the choice itself is as large as the pill (it used to be
	// only the words at its end, so a press on "Heard" or "Sort" did nothing).
	await expect(page.getByLabel('Sort birds')).toHaveValue('count');
	for (const label of ['Heard when', 'Sort birds']) {
		const off = await page.getByLabel(label).evaluate((select) => {
			const inner = select.getBoundingClientRect();
			const pill = select.closest('.choose')!.getBoundingClientRect();
			return Math.max(Math.abs(inner.left - pill.left), Math.abs(inner.right - pill.right), Math.abs(inner.top - pill.top), Math.abs(inner.bottom - pill.bottom));
		});
		expect(off, `“${label}” can be pressed anywhere on its pill`).toBeLessThanOrEqual(2);
	}

	// Who is new or back is a filter away, and it counts what it shows. The filter is in the address
	// (other pages link to it), so Back from a bird returns to the same birds.
	const chip = page.getByRole('group', { name: 'Filter birds' }).getByRole('button', { name: /^New and returning/ });
	if (await chip.count()) {
		const said = Number(((await chip.textContent()) ?? '').replace(/\D/g, ''));
		await chip.click();
		await expect(page).toHaveURL(/\/birds\?show=new$/);
		await expect(page.locator('.bird')).toHaveCount(Math.min(said, 24));
		await page.locator('.bird .name').first().click();
		await expect(page).toHaveURL(/\/birds\/\d+$/);
		await page.goBack();
		await expect(page).toHaveURL(/\/birds\?show=new$/);
		await expect(chip).toHaveAttribute('aria-pressed', 'true');
		await expect(page.locator('.bird')).toHaveCount(Math.min(said, 24));
	}

	// And to the same spot: the list is where it was scrolled to when a bird was opened from it.
	await page.goto('/birds?sort=name');
	await settled(page);
	const far = page.locator('.bird .name').last();
	await far.click({ trial: true }); // (brought into view, as a press would)
	await page.waitForTimeout(200);
	const spot = await page.evaluate(() => Math.round(scrollY));
	if (spot > 200) {
		await far.click();
		await expect(page).toHaveURL(/\/birds\/\d+$/);
		await page.goBack();
		await expect(page).toHaveURL(/\/birds\?sort=name$/);
		await expect.poll(() => page.evaluate((was) => Math.abs(scrollY - was), spot), { message: 'the list is where it was left' }).toBeLessThanOrEqual(40);
	}
});

test('Birds: every bird says whose word it rests on, and “Identified by BirdNET” takes a yes with nothing to listen to', async ({ page }) => {
	const all = await get(page, '/api/v2/species');
	test.skip(all.items.length < 10, 'the station has hardly heard a bird at all');
	// The station's own birds, as the page would be told of them: three confirmed by a person, two
	// heard on one day only, and four more birds waiting in Review for a yes.
	const said = [
		{ confirmed: true, days: 40 },
		{ confirmed: true, days: 1 },
		{ confirmed: true, days: 40 },
		{ confirmed: false, days: 1 },
		{ confirmed: false, days: 40 }
	];
	const items = all.items.map((s: object, i: number) => ({ ...s, ...(said[i] ?? { confirmed: false, days: 40 }) }));
	await page.route(/\/api\/v2\/species(\?.*)?$/, (route) => route.fulfill({ json: { ...all, items, waiting: 4 } }));
	// (A yes given here is answered by the test, so the demo station's birds stay as they are.)
	const sent: string[] = [];
	await page.route(/\/api\/v2\/species\/\d+\/verdict$/, (route) => {
		const gone = route.request().method() === 'DELETE';
		sent.push(`${route.request().method()} ${new URL(route.request().url()).pathname.split('/').at(-2)}`);
		return route.fulfill({ json: { verdict: gone ? null : 'here', changed: { established: 0, doubted: 0, restored: 0, withdrawn: 0 }, days: 40 } });
	});
	await page.goto('/birds?sort=name'); // every bird has a card to look at, whenever it was heard
	await settled(page);
	const showAll = page.getByRole('button', { name: /^Show all \d+ birds/ });
	if (await showAll.count()) await showAll.click();
	const card = (i: number) => page.locator('.bird', { has: page.getByRole('link', { name: items[i].common_name, exact: true }) });

	// One mark to a bird, in words: a person's yes, or not yet.
	await expect(card(0)).toHaveCount(1);
	for (const [i, s] of said.entries()) await expect(card(i).locator('.foot .mark'), items[i].common_name).toHaveText(s.confirmed ? 'Confirmed by you' : 'Identified by BirdNET');
	await expect(page.locator('.bird .foot .mark')).toHaveCount(items.length);
	// The key that explained the old marks, "Your list" and the possible birds have left the page.
	await expect(page.locator('.key')).toHaveCount(0);
	await expect(page.getByRole('link', { name: 'Your list' })).toHaveCount(0);
	await expect(page.getByRole('region', { name: 'Possible birds' })).toHaveCount(0);

	// The page opens on one short line: how many birds there are and since when. The birds that
	// wait in Review for a yes are not among them, and stand apart on a pill of their own. (How
	// many a person has confirmed is on the filter of that name.)
	const lede = page.locator('.page-top .lede');
	await expect(lede).toHaveText(new RegExp(`^\\s*${count(all.total)} species( since [A-Z][a-z]+ \\d{4})?\\s*4 more need your yes\\s*$`));
	await expect(lede.getByRole('link', { name: '4 more need your yes' })).toHaveAttribute('href', '/review');

	// Each filter lists the birds it is of, and is in the address.
	const filters = page.getByRole('group', { name: 'Filter birds' });
	const names = (...which: number[]) => which.map((i) => items[i].common_name).sort((a, b) => a.localeCompare(b));
	await expect(filters.getByRole('button', { name: /^(Needs a check|Not checked|Possible birds)/ })).toHaveCount(0);
	const confirmed = filters.getByRole('button', { name: /^Confirmed by you/ });
	await expect(confirmed).toContainText('3');
	await confirmed.click();
	await expect(page).toHaveURL(/[?&]show=confirmed(&|$)/);
	await expect(page.locator('.bird .name')).toHaveText(names(0, 1, 2));
	const once = filters.getByRole('button', { name: /^Heard once/ });
	await expect(once).toContainText('2');
	await once.click();
	await expect(page.locator('.bird .name')).toHaveText(names(1, 3));

	// "Identified by BirdNET" (the owner's name for it): the birds nobody has said yes to. They count already, so there is nothing to
	// listen to: each has a button that says "Yes, I have this bird".
	const not = filters.getByRole('button', { name: /^Identified by BirdNET/ });
	await expect(not).toContainText(String(items.length - 3));
	await not.click();
	await expect(page).toHaveURL(/[?&]show=unconfirmed(&|$)/);
	await expect(page.getByText('These all count already. If you know you have a bird, say so here: there’s nothing to listen to.')).toBeVisible();
	if (await showAll.count()) await showAll.click();
	await expect(page.getByRole('button', { name: /^Yes, I have this bird/ })).toHaveCount(items.length - 3);
	await fitsAndReads(page, 'on Birds, under “Identified by BirdNET”');
	const yes = card(4).getByRole('button', { name: `Yes, I have this bird: ${items[4].common_name}` });
	await yes.click();
	// The bird stays where it is, confirmed, with the way back on its card; the page's count follows.
	await expect(card(4).locator('.foot .mark')).toHaveText('Confirmed by you');
	await expect(confirmed).toContainText('4');
	expect(sent).toEqual([`POST ${items[4].species_id}`]);
	await card(4).getByRole('button', { name: /^Undo/ }).click();
	await expect(card(4).locator('.foot .mark')).toHaveText('Identified by BirdNET');
	await expect(confirmed).toContainText('3');
	expect(sent).toEqual([`POST ${items[4].species_id}`, `DELETE ${items[4].species_id}`]);
	await expect(yes).toBeVisible();
});

test('Journal: a picked visit comes to the reader in one bar under the chart, which is its player too', async ({ page, isMobile }) => {
	// (In an ordinary laptop's window, 700 px tall: a day's chart runs past its foot whatever the
	// season's count of birds, so there is a chart for the bar to stay at the foot of.)
	if (!isMobile) await page.setViewportSize({ width: page.viewportSize()!.width, height: 700 });
	const today: string = (await get(page, '/api/v2/station')).local_date;
	// A day with several birds, as above: today, or yesterday while today has hardly begun.
	let date = today;
	if ((await get(page, `/api/v2/days/${date}`)).lanes.length < HARDLY_BEGUN) date = new Date(Date.parse(`${today}T12:00:00Z`) - 86_400_000).toISOString().slice(0, 10);
	await page.goto(date === today ? '/journal' : `/journal/${date}`);
	await settled(page);
	const chart = page.locator('section.timeline');
	const bar = page.getByRole('region', { name: 'The visit you picked' });
	const player = page.locator('.playerbar');
	// Nothing is picked for the reader, and nothing sounds by itself: the bar comes with a pick, and
	// until then a line says so where it will come up.
	await expect(chart).toBeVisible();
	await expect(bar).toHaveCount(0);
	await expect(player).toBeHidden();
	await expect(chart).toContainText('Pick a visit in the chart to hear it');

	// Pick a visit: a bird's last of the day (so nothing later is drawn over it), the latest of
	// those with a recording where the day has any.
	type Lane = { common_name: string; visits: { start_utc_ms: number; clip_event_id: number | null }[] };
	const lanes: Lane[] = (await get(page, `/api/v2/days/${date}`)).lanes;
	const lastOf = (l: Lane) => l.visits[l.visits.length - 1];
	const latest = [...lanes].sort((x, y) => lastOf(y).start_utc_ms - lastOf(x).start_utc_ms);
	const lane = latest.find((l) => lastOf(l).clip_event_id !== null) ?? latest[0];
	const recorded = lastOf(lane).clip_event_id !== null;
	const row = page.getByRole('group', { name: new RegExp(`^${lane.common_name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}, `) });
	const block = row.locator('.blk').last();
	await block.click(); // (a real click: browsers only start sound on one)
	await expect(bar).toBeVisible();
	// What it is, and the way to all there is to know of it. (No picture of the recording here:
	// that is on the detection's own page.)
	await expect(bar.locator('#visit-title')).toHaveText(lane.common_name);
	await expect(bar.getByRole('link', { name: 'Open the detection' })).toHaveAttribute('href', /^\/detections\/\d+$/);
	await expect(bar.locator('canvas')).toHaveCount(0);

	// Picking the visit is asking to hear it: its recording plays at once, and the bar's own button
	// is the player's. One bar, not two: while the bar of the visit is up, the app's player at the
	// foot of the window keeps out of sight (it said the same recording over again under it; its
	// owner's word). (Only a browser with somewhere for sound to go ever starts playing.)
	const play = bar.locator('.play-button');
	const sounds = await page.evaluate(async () => {
		const audio = new AudioContext();
		await Promise.race([audio.resume(), new Promise((done) => setTimeout(done, 1500))]);
		const running = audio.state === 'running';
		await audio.close();
		return running;
	});
	if (recorded) {
		if (sounds) await expect(play).toHaveAccessibleName(/^Stop /);
	} else {
		await expect(bar).toContainText('No recording kept');
	}

	await expect(player, 'the visit’s bar is the only bar').toBeHidden();

	// A slim bar, inside the window; and the visit that was picked is not left under the bar that
	// came for it.
	const size = page.viewportSize()!;
	await page.waitForTimeout(400); // (the page makes way for it: measure once it has)
	const at = (await bar.boundingBox())!;
	expect(at.x).toBeGreaterThanOrEqual(0);
	expect(at.x + at.width).toBeLessThanOrEqual(size.width);
	expect(at.y + at.height).toBeLessThanOrEqual(size.height);
	expect(at.height, 'a slim bar, not the whole visit').toBeLessThan(isMobile ? 200 : 130);
	const picked = (await block.boundingBox())!;
	expect(picked.y + picked.height, 'the picked visit shows above its bar').toBeLessThanOrEqual(at.y + 1);

	// While the chart fills the window and runs on below it, the bar stays at the window's foot as
	// the page scrolls. (The bar belongs to the chart: a day of few birds has a chart that ends in
	// the window, and there the bar rests under its last row.)
	await chart.evaluate((el) => el.scrollIntoView({ block: 'start' }));
	await page.waitForTimeout(300);
	const below = await chart.evaluate((el) => el.getBoundingClientRect().bottom - window.innerHeight);
	if (below > 48) {
		const held = (await bar.boundingBox())!;
		await page.evaluate(() => window.scrollBy(0, 30));
		await page.waitForTimeout(300);
		expect(Math.abs((await bar.boundingBox())!.y - held.y), 'the bar stays put while the page scrolls').toBeLessThanOrEqual(1);
	}

	// The bar's button stops what it started.
	if (recorded && sounds && /^Stop /.test((await play.getAttribute('aria-label')) ?? '')) {
		await play.click();
		await expect(play).toHaveAccessibleName(/^Play /);
	}
	// Nothing runs off the side with it there, and the page reads and can be pressed: the bar, and
	// the chart behind it with a visit picked.
	await fitsAndReads(page, 'on the Journal with a picked visit’s bar under the chart');

	// Its ✕ (or Esc) puts it away, and its sound with it: no second bar comes up in its place.
	// Picking a visit brings it back.
	await bar.getByRole('button', { name: 'Put this away' }).click();
	await expect(bar).toHaveCount(0);
	await expect(player).toBeHidden();
	await block.evaluate((b: HTMLElement) => b.click());
	await expect(bar).toBeVisible();
	await page.keyboard.press('Escape');
	await expect(bar).toHaveCount(0);
});

test('Journal: drawn sideways on a narrow screen, a visit is never right against a bird’s name', async ({ page }) => {
	const today: string = (await get(page, '/api/v2/station')).local_date;
	// A day with several birds, as above: today, or yesterday while today has hardly begun.
	let date = today;
	if ((await get(page, `/api/v2/days/${date}`)).lanes.length < HARDLY_BEGUN) date = new Date(Date.parse(`${today}T12:00:00Z`) - 86_400_000).toISOString().slice(0, 10);
	await page.goto(date === today ? '/journal' : `/journal/${date}`);
	await settled(page);
	const timeline = page.locator('.tl-scroll');
	const room = await timeline.evaluate((el) => el.scrollWidth - el.clientWidth);
	// (A pixel or two of play is not being drawn sideways: the window has to be narrow for this.)
	test.skip(room < 60, 'the whole day fits across this window: nothing is drawn sideways');
	const drawTo = (left: number) => timeline.evaluate((el, x) => void (el.scrollLeft = x), left);

	// The names stay at the edge while the day moves under them, and a name keeps clear of both sides
	// of its column: the card's edge, and where the visits come out from under it. The headings
	// between the birds stay with the names, whole.
	await drawTo(room);
	// (The first birds' lanes in the middle of the window: clear of whatever is along its foot.)
	await page.locator('.lane').first().evaluate((el) => el.scrollIntoView({ block: 'center' }));
	const where = await timeline.evaluate((el) => {
		const sides = (q: string) => {
			const box = el.querySelector(q)!.getBoundingClientRect();
			return { left: box.left, right: box.right };
		};
		return { edge: el.getBoundingClientRect().left, column: sides('.lane .label-col'), name: sides('.lane .lane-label'), heading: sides('.group') };
	});
	expect(Math.abs(where.column.left - where.edge), 'the names stay at the edge').toBeLessThanOrEqual(1);
	expect(where.name.left - where.column.left, 'a name keeps clear of the edge').toBeGreaterThanOrEqual(12);
	expect(where.column.right - where.name.right, 'a name keeps clear of where the visits come out').toBeGreaterThanOrEqual(12);
	expect(Math.abs(where.heading.left - where.edge), 'the headings stay with the names').toBeLessThanOrEqual(1);
	expect(where.heading.right, 'and are as wide as their column').toBeGreaterThanOrEqual(where.column.right - 1);

	// The visit the Tab key reaches in each of the first few birds' lanes, wherever the day is drawn to
	// around its name: under the column it is hidden whole, coming out from under it or going out at
	// the edge there is room to press it, and never a name in the way.
	const visits = await timeline.evaluate((el) =>
		[...el.querySelectorAll<HTMLElement>('.lane .blk[tabindex="0"]')].slice(0, 4).map((b) => {
			const box = b.getBoundingClientRect();
			return { left: box.left + el.scrollLeft, y: box.top + box.height / 2, width: box.width };
		})
	);
	// (Each is where the page would have to be drawn to for the visit's left side to be there.)
	const within = (left: number) => left >= 0 && left <= room;
	const hidden = visits.find((v) => within(v.left - (where.column.right - v.width - 4)));
	if (hidden) {
		// (Just inside the column's far side: where, with no margin there, it would still be showing.)
		await drawTo(hidden.left - (where.column.right - hidden.width - 4));
		const onTop = await page.evaluate(([x, y]) => document.elementFromPoint(x, y)?.closest('.label-col, .blk')?.className ?? '', [
			where.column.right - 4 - hidden.width / 2,
			hidden.y
		]);
		expect(onTop, 'a visit under the names’ column is hidden by it').toContain('label-col');
		// Reached with the keyboard while it is there (inside the timeline's window, so the browser
		// sees nothing to bring into view), it is brought out from under the names.
		const under = page.locator('.lane .blk[tabindex="0"]').nth(visits.indexOf(hidden));
		await under.focus();
		expect(await under.evaluate((b) => b.getBoundingClientRect().left), 'a visit reached under the names comes out from under them').toBeGreaterThanOrEqual(
			where.column.right
		);
		await under.blur();
	}
	const places = [...new Set(visits.flatMap((v) => [v.left - (where.column.right - 3), v.left - (where.column.right + 1), v.left - (where.edge - 3)]).filter(within).map(Math.round))];
	const tooClose: string[] = [];
	for (const left of places.slice(0, 12)) {
		await drawTo(left);
		const axe = await new AxeBuilder({ page }).include('.timeline').withRules(['target-size']).analyze();
		for (const v of axe.violations) tooClose.push(`drawn to ${left}: ${v.nodes[0]?.target.join(' ')}`);
	}
	expect(tooClose, 'room to press a visit, wherever the day is drawn to').toEqual([]);

	// A visit the keys reach is brought into view clear of the names, not left under them.
	await drawTo(room);
	const reached = page.locator('.lane .blk').first();
	await reached.focus();
	const comesTo = await reached.evaluate((b) => b.getBoundingClientRect().left);
	expect(comesTo, 'a visit brought into view comes clear of the names').toBeGreaterThanOrEqual(where.column.right - 1);
});

test('Journal: as midnight nears, “Now” stays inside the day and the timeline keeps its width', async ({ page }) => {
	const station = await get(page, '/api/v2/station');
	const today: string = station.local_date;
	const tz: string = station.timezone;
	test.skip(!(await get(page, `/api/v2/days/${today}`)).lanes.length, 'nothing has been heard yet today: there is no timeline of today to draw');
	// The moment the station's own clock reads this time today. (Only the browser's clock is set to
	// it: the station is asked nothing it isn't asked at any other hour.)
	const moment = (hour: number, minute: number) => {
		const want = Date.parse(`${today}T${String(hour).padStart(2, '0')}:${String(minute).padStart(2, '0')}:00Z`);
		const read = Object.fromEntries(
			new Intl.DateTimeFormat('en-CA', { timeZone: tz, year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' })
				.formatToParts(new Date(want))
				.map((p) => [p.type, p.value])
		);
		return new Date(want + (want - Date.parse(`${read.year}-${read.month}-${read.day}T${read.hour}:${read.minute}:00Z`)));
	};
	const drawn = () =>
		page.locator('.tl-scroll').evaluate((el) => {
			const day = el.querySelector('.hours-row .track')!.getBoundingClientRect();
			const label = el.querySelector('.now span')?.getBoundingClientRect();
			return { sideways: el.scrollWidth - el.clientWidth, dayLeft: day.left, dayRight: day.right, label: label ? { left: label.left, right: label.right } : null };
		});

	await page.clock.setFixedTime(moment(12, 0));
	await page.goto('/journal');
	await settled(page);
	const noon = await drawn();
	expect(noon.label, 'today’s timeline marks the present').not.toBeNull();

	// Three minutes to midnight: the line is at the day's very end, and its label stands before it.
	await page.clock.setFixedTime(moment(23, 57));
	await page.reload();
	await settled(page);
	const late = await drawn();
	expect(late.label, 'and still does at the end of the day').not.toBeNull();
	expect(late.label!.right, '“Now” ends inside the day').toBeLessThanOrEqual(late.dayRight + 0.5);
	expect(late.label!.left, 'and begins inside it').toBeGreaterThanOrEqual(late.dayLeft);
	// ...so the timeline is no wider than at noon: on a wide screen it still isn't drawn sideways at all.
	expect(late.sideways).toBe(noon.sideways);
});

test('A bird’s page: its name stands clear of its photo, with chips over it or without', async ({ page }) => {
	// On a phone the photo runs edge to edge and a bird's chips ("3 visits today", "Night bird")
	// stand on the foot of it. A bird with no chips opens with its name, and the name used to be
	// pulled up there instead, the top of its letters behind the photo.
	const species = (await get(page, '/api/v2/species?sort=name')).items as { species_id: number }[];
	const seen = { chips: 0, none: 0 };
	let plain = 0; // a bird whose only chips are its visits today and its rank this month
	const look = async (id: number) => {
		await page.goto(`/birds/${id}`);
		const name = page.locator('.hero h1.bird-name');
		await expect(name).toBeVisible();
		const chips = await page.locator('.hero .tags').count();
		if (chips && !(await page.locator('.hero .tags > .chip').count())) plain ||= id;
		if (chips ? seen.chips : seen.none) return;
		chips ? seen.chips++ : seen.none++;
		const boxes = await page.evaluate(() => {
			const box = (q: string) => document.querySelector(q)!.getBoundingClientRect();
			const [n, p] = [box('.hero h1.bird-name'), box('.hero .hero-photo')];
			return { apart: n.top >= p.bottom - 0.5 || n.left >= p.right - 0.5 || n.bottom <= p.top + 0.5, name: Math.round(n.top), photo: Math.round(p.bottom) };
		});
		expect(boxes.apart, `the name (top ${boxes.name}) is clear of the photo (bottom ${boxes.photo}) for a bird ${chips ? 'with' : 'without'} chips`).toBe(true);
	};
	for (const s of species.slice(0, 80)) {
		if (seen.chips && seen.none) break;
		await look(s.species_id);
	}
	if (!seen.none && plain) {
		// (On some days every bird of the demo has a chip: one is then answered for without its own.)
		await page.route(new RegExp(`/api/v2/species/${plain}$`), async (route) => {
			const told = await (await route.fetch()).json();
			await route.fulfill({ json: { ...told, stats: { ...told.stats, visits_today: 0, rank_30d: null } } });
		});
		await look(plain);
	}
	expect(seen.none, 'a bird without chips was looked at').toBe(1);
});

test('A bird never heard here: found by name, said to be so, and opened on a page of its own', async ({ page, isMobile }) => {
	// Any bird the BirdNET model knows can be typed into the search box or the Birds page's find
	// box. Each says whether it is on the station's list, and one never heard opens on its own page.
	const found: { species_id: number | null; sci_name: string; common_name: string; heard_here: boolean; detected: boolean }[] = (await get(page, '/api/v2/birds/search?q=a&limit=50')).items;
	const never = found.find((b) => !b.heard_here && !b.detected);
	const mine = found.find((b) => b.heard_here);
	test.skip(!never || !mine, 'every bird the station can name has been heard here');
	const listed: { common_name: string }[] = (await get(page, '/api/v2/species')).items;

	// Search everything: the station's own birds say "On your list", the others what they are.
	await page.goto('/birds');
	await settled(page);
	if (isMobile) await page.getByRole('button', { name: 'Search' }).click();
	else await page.keyboard.press('Control+k');
	const box = page.getByRole('combobox', { name: 'Search birds, days, pages and settings' });
	const results = page.getByRole('listbox', { name: 'Results' });
	await box.fill(mine!.common_name);
	await expect(results.getByRole('option', { name: new RegExp(`${mine!.common_name}.*On your list`) })).toBeVisible();
	await box.fill(never!.common_name);
	const option = results.getByRole('option', { name: new RegExp(`${never!.common_name}.*Not heard here yet`) });
	await expect(option).toBeVisible();
	await fitsAndReads(page, 'with a bird never heard here in the search box');
	await option.click();
	await expect(page).toHaveURL(/\/birds\/\d+$/);
	await expect(page.getByRole('heading', { level: 1 })).toHaveText(never!.common_name);

	// Its page says it hasn't been heard, by the station's name, and shows nothing of the station's
	// own: no days, no recordings, only how often the bird is around and where to read more.
	await expect(page.locator('.hero .chip').first()).toHaveText(/^Not heard (at .+|here) yet$/);
	const box2 = page.getByRole('region', { name: 'At your station' });
	await expect(box2.locator('.standing')).toHaveText('Not heard here yet. Nothing on this page comes from your microphone. It fills in once the station hears the bird.');
	await expect(page.getByRole('heading', { name: 'Through the year' })).toHaveCount(0);
	await expect(page.locator('dl.strip')).toHaveCount(0);
	await expect(page.getByRole('navigation', { name: 'Parts of this page' }).getByRole('link', { name: /^(Recordings|Patterns)/ })).toHaveCount(0);
	await fitsAndReads(page, 'on the page of a bird never heard here');
	const id = Number(page.url().split('/').pop());

	// A bird BirdNET's location model never expects within reach of the station isn't listened
	// for at all: its page says so, and what would change that. (The demo has no such bird, so the station's answer is given one.)
	await page.route(new RegExp(`/api/v2/species/${id}$`), async (route) => {
		const response = await route.fetch();
		const body = await response.json();
		body.station.never_expected = true;
		await route.fulfill({ response, json: body });
	});
	await page.reload();
	await settled(page);
	await expect(box2.locator('.standing')).toHaveText('Not heard here yet. Nothing on this page comes from your microphone.');
	await expect(box2.locator('.rule')).toContainText(`The station doesn’t listen for the ${never!.common_name}: BirdNET’s location model never expects it within about 1,500 miles (2,400 km) of you. Say you have it, and it will.`);
	await fitsAndReads(page, 'on the page of a bird the station doesn’t listen for');
	await page.unroute(new RegExp(`/api/v2/species/${id}$`));

	// It is on no list: the Birds page has as many birds as before, and finds it only under
	// "Not on your list", from where it opens the same page.
	await page.goto(`/birds?q=${encodeURIComponent(never!.common_name)}`);
	await settled(page);
	expect(((await get(page, '/api/v2/species')).items as unknown[]).length).toBe(listed.length);
	const others = page.getByRole('region', { name: 'Not on your list' });
	const row = others.getByRole('button', { name: new RegExp(`${never!.common_name}.*Not heard here yet`) });
	await expect(row).toBeVisible();
	await expect(page.locator('.bird .name', { hasText: never!.common_name })).toHaveCount(0);
	await fitsAndReads(page, 'on Birds with a bird that isn’t on the list found');
	await row.click();
	await expect(page).toHaveURL(new RegExp(`/birds/${id}$`));
});

test('Insights, Seasons: every bird to listen for next opens a page, heard here yet or not', async ({ page }) => {
	const next: { species_id: number | null; common_name: string; last_heard: string | null }[] = (await get(page, '/api/v2/insights/migration')).next.items;
	test.skip(!next.length, 'nobody new is expected in the next few weeks');
	expect(next.filter((b) => b.species_id === null), 'every bird it names has a page').toEqual([]);
	await page.goto('/insights/seasons');
	const rows = page.locator('.bird-line.next');
	await expect(rows.first()).toBeVisible();
	for (const row of await rows.all()) await expect(row).toHaveAttribute('href', /^\/birds\/\d+$/);
	const fresh = next.find((b) => b.last_heard === null);
	if (fresh) {
		await rows.filter({ hasText: fresh.common_name }).first().click();
		await expect(page).toHaveURL(new RegExp(`/birds/${fresh.species_id}$`));
		await expect(page.getByRole('heading', { level: 1 })).toHaveText(fresh.common_name);
	}
});

test('Journal: a day fetched while it was still going on is fetched again once it is over', async ({ page }) => {
	// Yesterday's page left open overnight: the strip kept the day that ended as it had stood when the
	// page was opened, and so did the day itself when it was turned to.
	const station = await get(page, '/api/v2/station');
	const day = (n: number) => new Date(Date.parse(`${station.local_date}T00:00:00Z`) + n * 86_400_000).toISOString().slice(0, 10);
	const asked: string[] = [];
	page.on('request', (r) => {
		const found = /\/api\/v2\/days\/([\d-]+)$/.exec(new URL(r.url()).pathname);
		if (found) asked.push(found[1]);
	});
	let today = day(0);
	await page.route('**/api/v2/station', (route) => route.fulfill({ json: { ...station, local_date: today } }));
	await page.clock.install();
	await page.goto(`/journal/${day(-1)}`);
	await settled(page);
	expect(asked.filter((d) => d === day(0)), 'today is in the strip').toHaveLength(1);
	expect(asked.filter((d) => d === day(-2))).toHaveLength(1);
	today = day(1); // midnight has gone by, and the app asks the station how it is every five minutes
	await page.clock.fastForward(5 * 60_000 + 1000);
	await expect.poll(() => asked.filter((d) => d === day(0)).length, { message: 'the day that ended, once more' }).toBe(2);
	// Turned to, it is as it ended; a day that was over already isn't asked for again.
	await page.locator('.week').getByRole('link').filter({ hasText: String(Number(day(0).slice(8))) }).last().click();
	await expect(page).toHaveURL(new RegExp(`/journal/${day(0)}$`));
	await settled(page);
	expect(asked.filter((d) => d === day(0))).toHaveLength(2);
	expect(asked.filter((d) => d === day(-2))).toHaveLength(1);
});

test('Journal: the hour marked in today’s bars is the hour it is, however long the page has been open', async ({ page }) => {
	const station = await get(page, '/api/v2/station');
	const hour = (ms: number) => Number(new Intl.DateTimeFormat('en-US', { timeZone: station.timezone, hour: 'numeric', hourCycle: 'h23' }).format(ms));
	const start = Date.now();
	const later = start + 3 * 3_600_000;
	await page.clock.setFixedTime(start);
	await page.goto('/journal');
	await settled(page);
	// (Drawn faint: the hours still to come, with nothing in them.)
	const today = page.locator('.week [aria-current="date"]');
	await expect(today).toContainText('Today');
	await expect(today.locator('i.future')).toHaveCount(23 - hour(start));
	await page.clock.setFixedTime(later);
	await page.keyboard.press('ArrowLeft');
	await expect(page).toHaveURL(/\/journal\/[\d-]+$/);
	await page.keyboard.press('ArrowRight');
	await expect(page).toHaveURL(/\/journal$/);
	await expect(today.locator('i.future')).toHaveCount(23 - hour(later));
});

test('Journal: “It’s right” that couldn’t be saved says so', async ({ page }) => {
	const broken: string[] = [];
	page.on('pageerror', (e) => broken.push(String(e)));
	const today = (await get(page, '/api/v2/station')).local_date;
	const lanes = (await get(page, `/api/v2/days/${today}`)).lanes as { species_id: number; visits: { start_utc_ms: number; clip_event_id: number | null; best_event_id: number }[] }[];
	test.skip(!lanes.length, 'nothing heard yet today');
	const visit = lanes[0].visits[0];
	const event = await get(page, `/api/v2/events/${visit.clip_event_id ?? visit.best_event_id}`);
	await page.route(`**/api/v2/events/${event.id}`, (route) => route.fulfill({ json: { ...event, status: 'confirmed' } }));
	await page.route('**/api/v2/reviews', (route) => route.fulfill({ status: 404, json: { detail: 'That detection was deleted.' } }));
	await page.goto(`/journal?bird=${lanes[0].species_id}&visit=${visit.start_utc_ms}`);
	const dock = page.getByRole('region', { name: 'The visit you picked' });
	await dock.getByRole('button', { name: 'It’s right' }).click();
	await expect(dock.getByRole('alert')).toHaveText('That detection was deleted.');
	await expect(dock.getByRole('button', { name: 'It’s right' })).toBeEnabled();
	expect(broken).toEqual([]);
});

test('Links that lead nowhere say so, and an old day says in which year listening began', async ({ page }) => {
	await page.goto('/birds/robin');
	await expect(page.getByRole('heading', { name: 'We don’t know that bird' })).toBeVisible();
	const station = await get(page, '/api/v2/station');
	test.skip(station.first_listening_date.slice(0, 4) === station.local_date.slice(0, 4), 'this station began this year');
	await page.goto('/journal/1999-01-01');
	await expect(page.getByText(/^Listening began on /)).toContainText(`, ${station.first_listening_date.slice(0, 4)}.`);
});
