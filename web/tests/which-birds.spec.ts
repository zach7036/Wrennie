import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';
import { fadedIn } from './bars';

// Which birds the station counts, what a visit and a rarity mean, sounds that aren't birds, and a
// bird's data. Every change a test makes it undoes, so the station is left as it was.

const DEMO = { name: process.env.WRENNIE_USER ?? 'demo', password: process.env.WRENNIE_PASSWORD ?? 'maple-lane' };

interface Item {
	id: number;
	species_id: number;
	sci_name: string;
	common_name: string;
	clip: { pinned: boolean };
}

let csrf = '';
let items: Item[] = [];
let settingsBefore: Record<string, unknown> = {};

const post = async (page: Page, path: string, data: unknown) => (await page.request.post(path, { data, headers: { 'X-CSRF-Token': csrf } })).json();

test.beforeEach(async ({ page }) => {
	const answer = await page.request.post('/api/v2/auth/login', { data: DEMO });
	expect(answer.ok(), 'signing in to the demo station').toBeTruthy();
	csrf = (await answer.json()).csrf;
	items = (await (await page.request.get('/api/v2/recordings?limit=40')).json()).items;
	settingsBefore = await (await page.request.get('/api/v2/settings')).json();
});

test.afterEach(async ({ page }) => {
	// Whatever a test left behind: the rule it gave a bird, and the settings it saved.
	await post(page, '/api/v2/rules', { sci_name: 'Cyanocitta cristata', rule: 'auto', min_conf: null });
	for (const item of items.slice(0, 1)) await post(page, '/api/v2/rules', { sci_name: item.sci_name, rule: 'auto', min_conf: null });
	const now = await (await page.request.get('/api/v2/settings')).json();
	if (now.revision !== settingsBefore.revision) {
		const { revision: _revision, applied_revision: _applied, ...settings } = settingsBefore;
		await page.request.put('/api/v2/settings', { data: { revision: now.revision, settings }, headers: { 'X-CSRF-Token': csrf } });
	}
});

async function settled(page: Page) {
	await page.waitForLoadState('networkidle', { timeout: 20_000 }).catch(() => {});
	await page.waitForTimeout(300);
}

test('Settings → Detection: the slider reaches whatever score the station has, and can be put back there', async ({ page }) => {
	// A station that counts from 0.37 (a number it was given by hand, or brought from an older
	// version): made up here in what the page is told, so nothing of the demo's is changed.
	await page.route('**/api/v2/settings', async (route) => {
		if (route.request().method() !== 'GET') return route.fallback();
		const answer = await route.fetch();
		const body = await answer.json();
		await route.fulfill({ response: answer, json: { ...body, detection: { ...body.detection, min_conf: 0.37 } } });
	});
	await page.goto('/station/settings/detection');
	await settled(page);
	// The slider stands where the number says, with its end moved out to it. (It used to stop at
	// 0.50 whatever the station had: "0.37" over a slider at 0.50, and no way back once it was touched.)
	const slider = page.locator('#min-conf');
	const reads = page.locator('.score-head .reads');
	await expect(slider).toHaveValue('0.37');
	await expect(slider).toHaveAttribute('min', '0.37');
	await expect(slider).toHaveAttribute('max', '0.95');
	await expect(reads).toHaveText(/^0\.37 · /);
	await expect(page.locator('.score .ends')).toContainText('0.37 · catches the most');
	// Moved, it says what saving would change; moved back, there is nothing to save.
	await slider.fill('0.6');
	await expect(reads).toHaveText(/^0\.60 · /);
	await expect(page.locator('.score .change')).toContainText('When you save:');
	await slider.fill('0.37');
	await expect(reads).toHaveText(/^0\.37 · /);
	await expect(page.locator('.score .change')).toHaveCount(0);
	// Any hundredth can be chosen, not only every fifth.
	await slider.fill('0.72');
	await expect(reads).toHaveText(/^0\.72 · /);
});

test('Settings → Detection: a rule for a bird, which birds count previewed, and what counts', async ({ page }) => {
	const jay = (await (await page.request.get('/api/v2/birds/search?q=blue%20jay')).json()).items[0];
	await page.goto('/station/settings/detection');
	await settled(page);

	// The page opens with what the station goes by now.
	const inForce = page.getByRole('region', { name: 'Current settings' });
	// A bird the station knows counts on one call; only one it doesn't know yet needs more.
	await expect(inForce).toContainText(/it scores 0\.\d\d or more.*\. A bird that’s new to the station needs that score in .*windows?, or 0\.\d\d once\./);
	await expect(inForce).toContainText(/it scores \d\.\d\d or more/);

	// A bird on "Never listen for": chosen by name, shown in the list, and said on its own page.
	const never = page.locator('#rule-never');
	await expect(never).toContainText('No birds on this list.');
	await never.getByRole('button', { name: 'Add a bird' }).click();
	const picker = page.getByRole('dialog');
	await picker.getByRole('combobox').fill('blue jay');
	await picker.getByRole('option', { name: /Blue Jay/ }).click();
	await expect(never.getByRole('link', { name: 'Blue Jay' })).toBeVisible();
	await expect(page.getByText('The station won’t listen for the Blue Jay from now on.')).toBeVisible();
	if (jay?.species_id) {
		await page.goto(`/birds/${jay.species_id}`);
		await expect(page.locator('#rules')).toContainText('The station doesn’t listen for the Blue Jay');
		await page.goto('/station/settings/detection');
		await settled(page);
	}
	await never.getByRole('button', { name: /Remove the Blue Jay from/ }).click();
	await expect(never).toContainText('No birds on this list.');

	// "Listen only for" silences every other bird, so the first bird on it is asked about.
	const only = page.locator('#rule-only');
	const pickJay = async () => {
		await only.getByRole('button', { name: 'Add a bird' }).click();
		await picker.getByRole('combobox').fill('blue jay');
		await picker.getByRole('option', { name: /Blue Jay/ }).click();
		await expect(page.getByRole('heading', { name: 'Listen only for the Blue Jay?' })).toBeVisible();
	};
	await pickJay();
	await page.getByRole('dialog').getByRole('button', { name: 'Cancel' }).click();
	await expect(only).toContainText('The station listens for every bird');
	await pickJay();
	await page.getByRole('dialog').getByRole('button', { name: 'Listen only for it' }).click();
	await expect(page.getByRole('note')).toContainText('The station is only listening for this one bird');
	await expect(inForce).toContainText('Only listening for 1 bird. Every other bird is ignored.');
	await only.getByRole('button', { name: /Remove the Blue Jay from/ }).click();
	await expect(only).toContainText('The station listens for every bird');
	await expect(page.getByRole('note')).toBeHidden();

	// Which birds count: the scale in three parts, said in words, and what is in force.
	const count = page.locator('#which-birds-count');
	await expect(count).toContainText('Under 10: unlikely now');
	await expect(count).toContainText('10 to 49: possible');
	await expect(count).toContainText('50 and up: likely here');
	await expect(inForce).toContainText('counts automatically if it’s likely here that week (50 or more');
	await expect(page.getByRole('main')).not.toContainText(/Only birds expected here|How much should Wrennie ask you/);
	// A line drawn elsewhere is tried before anything is saved: this week's birds follow it.
	const preview = page.locator('#expected-birds');
	await expect(preview).toContainText(/This week, \d+ birds? (is|are) likely here/);
	const likely = async () => Number(/This week, (\d+) bird/.exec(await preview.innerText())?.[1]);
	const usual = await likely();
	await page.getByLabel(/New birds count automatically from/).selectOption({ label: '70' });
	await expect.poll(likely).toBeLessThan(usual);
	await expect(preview).toContainText('fewer than now'); // against what is in force
	await expect(count).toContainText('When you save: new birds will need to be at 70 or more to count automatically, instead of 50.');
	await expect(count).toContainText('70 and up: likely here');
	await preview.getByRole('button', { name: 'See which' }).click();
	await expect(preview.getByRole('group', { name: 'This week’s birds' })).toContainText('Possible');
	await page.getByLabel(/Set birds aside under/).selectOption({ label: 'Never set any aside' });
	await expect(count).not.toContainText('unlikely now');
	await expect(preview).toContainText('No birds are set aside.');
	await page.getByRole('button', { name: 'Undo changes' }).click();
	await expect.poll(likely).toBe(usual);
	await expect(count).toContainText('Under 10: unlikely now');

	// A bird of another part of the world (never expected within about 1,500 miles) isn't listened
	// for at all: on as a station comes, said among what is in force, and a switch beside the two
	// lines. It goes with setting birds aside: a station that sets none aside has no such switch.
	const unheard = page.getByLabel(/Don’t listen for birds from other parts of the world/);
	await expect(unheard).toBeChecked();
	await expect(inForce).toContainText('birds never expected within about 1,500 miles (2,400 km) of here');
	await expect(page.locator('#leave-out')).toContainText('never expects within about 1,500 miles (2,400 km) of you, in any week of the year');
	await expect(page.locator('#leave-out')).toContainText('Birds you’ve confirmed or added to “Always allow” below aren’t affected.');
	await page.getByLabel(/Set birds aside under/).selectOption({ label: 'Never set any aside' });
	await expect(unheard).toHaveCount(0);
	await page.getByRole('button', { name: 'Undo changes' }).click();
	await unheard.uncheck();
	await expect(page.locator('#leave-out')).toContainText('When you save: birds from other parts of the world will be detected, recorded and set aside again');
	await page.getByRole('button', { name: 'Save changes' }).click();
	await expect.poll(async () => (await (await page.request.get('/api/v2/settings')).json()).detection.leave_out_absent).toBe(false);
	await expect(inForce).toContainText('Birds from other parts of the world are detected, recorded and set aside.');
	await unheard.check();
	await expect(page.locator('#leave-out')).toContainText('When you save: birds from other parts of the world won’t be detected or recorded');
	await page.getByRole('button', { name: 'Save changes' }).click();
	await expect.poll(async () => (await (await page.request.get('/api/v2/settings')).json()).detection.leave_out_absent).toBe(true);
	await expect(inForce).toContainText('birds never expected within about 1,500 miles (2,400 km) of here');

	// What counts as rare: saved, and the station has it.
	const rare = page.getByLabel(/A bird is “rare here” when heard on/);
	await rare.selectOption('5');
	// A change says what saving it will do, where it is made.
	await expect(page.locator('#counting')).toContainText('When you save: visits, returns and rarities will be updated everywhere');
	await page.getByRole('button', { name: 'Save changes' }).click();
	await expect(page.locator('.bar .status')).toContainText('Saved');
	await expect(page.locator('#counting')).not.toContainText('When you save');
	expect((await (await page.request.get('/api/v2/settings')).json()).counting.rare_days).toBe(5);
	await rare.selectOption('3');
	await page.getByRole('button', { name: 'Save changes' }).click();
	// (The button reads "Saving…" from the press, so its going says nothing of the save having
	// arrived: wait for the station to have the number, then for the page to say so.)
	await expect.poll(async () => (await (await page.request.get('/api/v2/settings')).json()).counting.rare_days).toBe(3);
	await expect(page.locator('.bar .status')).toContainText('Saved');
	await expect(page.getByRole('button', { name: /^Sav/ })).toBeHidden();
});

test('Settings → Recordings: the length of a recording, a limit for each bird, and a nearly full disk', async ({ page }) => {
	await page.goto('/station/settings/recordings');
	await settled(page);
	await expect(page.getByLabel('Length of each recording')).toHaveValue('6');
	await expect(page.locator('#when-full')).toContainText(/free right now/);
	await expect(page.getByRole('radio', { name: /Stop keeping new recordings/ })).toBeChecked();
	const limit = page.getByLabel('Recordings to keep');
	await expect(limit).toHaveValue('0');
	await limit.selectOption('100');
	await expect(page.getByRole('button', { name: 'Save changes' })).toBeVisible();
	await page.getByRole('button', { name: 'Undo changes' }).click();
	await expect(limit).toHaveValue('0');
});

test('Settings → Recordings: turning photos on says they can take a few seconds, and they appear as they come', async ({ page }) => {
	// Nothing reaches the internet, and the station's own setting stays as it is: the station is
	// shown with photos off, the save is answered here, and so is what it has fetched so far.
	let asked = 0;
	const arrived: Record<string, object> = {};
	await page.route('**/api/v2/photos', (route) => {
		asked += 1;
		return route.fulfill({ json: { enabled: asked > 1, items: { ...arrived } } });
	});
	await page.route('**/api/v2/settings', async (route) => {
		if (route.request().method() === 'PUT') {
			const current = await (await page.request.get('/api/v2/settings')).json();
			const draft = route.request().postDataJSON().settings;
			return route.fulfill({ json: { revision: current.revision, effects: [], settings: { ...current, ...draft } } });
		}
		const response = await route.fetch();
		return route.fulfill({ response, json: { ...(await response.json()), photos: false } });
	});
	await page.goto('/station/settings/recordings');
	await settled(page);
	const card = page.getByRole('region', { name: 'Photos of your birds' });
	const on = card.getByRole('checkbox', { name: /Show a photo of each bird/ });
	const note = card.getByRole('status');
	await expect(on).not.toBeChecked();
	await expect(note).toHaveCount(0);
	// Turned on, it says what to expect before anything is saved; off again, it says nothing.
	await on.check();
	await expect(note).toHaveText('Photos can take a few seconds to appear the first time.');
	expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), 'nothing wider than the window').toBe(true);
	await on.uncheck();
	await expect(note).toHaveCount(0);
	// Saved: the app looks again every few seconds, and a photo that has arrived is there without a reload.
	await on.check();
	await page.getByRole('button', { name: 'Save changes' }).click();
	await expect(note).toBeVisible();
	const before = asked;
	await expect.poll(() => asked, { timeout: 10_000, message: 'the app looks for new photos again' }).toBeGreaterThan(before + 1);
});

test('a bird’s page: a rule from Settings, a score of its own, and its recordings', async ({ page }) => {
	const item = items.find((i) => !i.clip.pinned);
	test.skip(!item, 'this station has kept no recordings');
	const bird = item!;
	const recordings = async () => (await (await page.request.get(`/api/v2/species/${bird.species_id}`)).json()).stats.recordings as number;
	// How the station treats a bird is one box on its page, open as it stands: its old address lands on it.
	await page.goto(`/birds/${bird.species_id}#rules`);
	await settled(page);
	const card = page.locator('#rules');
	await expect(card.getByRole('heading', { name: 'At your station' })).toBeVisible();
	await expect(card).toBeInViewport();
	await expect(card.getByRole('button', { name: /^(Open|Close)$/ })).toHaveCount(0);

	// A rule given to it in Settings is said here, with the way to change it: the box picks none itself.
	await expect(card.getByLabel(/^Count it(?! from)/)).toHaveCount(0);
	await post(page, '/api/v2/rules', { sci_name: bird.sci_name, rule: 'never', min_conf: null });
	await page.reload();
	await settled(page);
	await expect(card).toContainText(`The station doesn’t listen for the ${bird.common_name}`);
	await expect(card.getByRole('link', { name: 'Change it in Settings' })).toHaveAttribute('href', '/station/settings/detection#which-birds');
	await post(page, '/api/v2/rules', { sci_name: bird.sci_name, rule: 'auto', min_conf: null });
	await page.reload();
	await settled(page);
	await expect(card).not.toContainText('doesn’t listen for');

	// Its own score.
	const score = card.getByLabel('Counts from a score of');
	await score.selectOption('0.5');
	await expect(card.getByRole('status')).toContainText('This bird now needs a score of 0.50 to count');
	await score.selectOption('');
	await expect(card.getByRole('status')).toContainText('station’s score');

	// Its recordings go and its detections stay; Undo brings the recordings back.
	const had = await recordings();
	await card.getByRole('button', { name: /^Delete its recordings/ }).click();
	const ask = page.getByRole('dialog');
	await expect(ask).toContainText('Its detections and counts stay the same');
	await ask.getByRole('button', { name: 'Delete recordings' }).click();
	await expect(card.getByRole('status')).toContainText('You can restore the recordings from Recently deleted for 30 days');
	expect(await recordings(), 'its recordings are gone').toBeLessThan(had);
	await card.getByRole('button', { name: 'Undo', exact: true }).click();
	await expect(card.getByRole('status')).toContainText('Restored');
	expect(await recordings(), 'and back again').toBe(had);
});

test('the Journal shows other sounds apart from the birds', async ({ page }) => {
	const station = await (await page.request.get('/api/v2/station')).json();
	// The latest day with other sounds; or better, the latest on which a sound was noted in two hours
	// running, whose bars stand side by side: the tightest the strip gets.
	let found: string | null = null;
	let latest: string | null = null;
	for (let back = 0; back < 14 && !found; back++) {
		const day = new Date(`${station.local_date}T12:00:00Z`);
		day.setUTCDate(day.getUTCDate() - back);
		const date = day.toISOString().slice(0, 10);
		const journal = await (await page.request.get(`/api/v2/days/${date}`)).json();
		if (!journal.sounds?.length) continue;
		latest ??= date;
		if (journal.sounds.some((s: { hours: number[] }) => s.hours.some((n, h) => n > 0 && s.hours[h + 1] > 0))) found = date;
	}
	found ??= latest;
	test.skip(!found, 'this station has noted no other sounds lately');
	await page.goto(`/journal/${found}`);
	await settled(page);
	const sounds = page.locator('#other-sounds');
	await expect(sounds.getByRole('heading', { name: 'Other sounds' })).toBeVisible();
	await expect(sounds.locator('li').first()).toContainText(/once|times/);
	await expect(sounds).toContainText('never counted as birds');
	// What the station took for a dog can be heard: the three clearest of each kind in each hour are
	// recorded. An hour's bar is a button that says what it is and what pressing it does.
	await expect(sounds).toContainText('Press a bar to hear what was recorded');
	const bar = sounds.getByRole('button', { name: /\d recorded\. Hear what was recorded$/ }).first();
	test.skip(!(await bar.count()), 'no recording of another sound is kept for that day');
	const said = (await bar.getAttribute('aria-label'))!; // "Engine, 5 times, 2 PM to 3 PM · 3 recorded. Hear what was recorded"
	const kind = said.split(',')[0];
	const noted = Number(/, (\d+) times,/.exec(said)?.[1] ?? 1);
	const recorded = Number(/· (\d+) recorded/.exec(said)![1]);
	expect(recorded, 'three of a kind in an hour at most').toBeLessThanOrEqual(3);
	await expect(bar).toHaveAttribute('aria-expanded', 'false');
	await bar.click();
	await expect(bar).toHaveAttribute('aria-expanded', 'true');
	// The hour opens under its row: how often it was noted, and each recording with when it was and
	// how sure BirdNET was that it was this, the clearest first.
	const hour = sounds.getByRole('region', { name: new RegExp(`^${kind}, `) });
	await expect(hour).toContainText(noted === 1 ? 'Heard once during this hour.' : `Heard ${noted} times during this hour.`);
	if (recorded < noted) await expect(hour).toContainText(recorded === 1 ? 'Here’s the clearest one:' : `Here are the ${recorded} clearest:`);
	const plays = hour.getByRole('button', { name: new RegExp(`^Play ${kind} at \\d{1,2}:\\d{2}:\\d{2} [AP]M$`) });
	await expect(plays).toHaveCount(recorded);
	const scores = (await hour.locator('.s-score').allInnerTexts()).map((t) => Number(/: (\d\.\d{2})$/.exec(t)![1]));
	expect(scores, 'the clearest first').toEqual([...scores].sort((a, b) => b - a));
	// It plays in the player along the foot, which says it isn't a bird; nothing about it is a bird's.
	await plays.first().click();
	const player = page.getByRole('region', { name: 'Player' });
	await expect(player).toContainText(kind);
	await expect(player).toContainText('not a bird');
	await expect(hour.getByRole('button', { name: new RegExp(`^(Stop|Pause) ${kind} at `) })).toHaveCount(1);
	await player.getByRole('button', { name: 'Close the player' }).click();
	// (Nothing runs off the side with the hour open, and it reads to a screen reader.)
	const wide = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
	expect(wide, 'nothing runs off the side with an hour of sounds open').toBeLessThanOrEqual(1);
	await fadedIn(page);
	const axe = await new AxeBuilder({ page }).include('#other-sounds').withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']).analyze();
	expect(axe.violations.filter((v) => v.impact === 'serious' || v.impact === 'critical').map((v) => `${v.id}: ${v.nodes[0]?.target.join(' ')}`)).toEqual([]);
	// A sound's hours stand close together, and two that follow each other are narrower than a
	// fingertip. So its strip is one stop for the Tab key, ← and → go along it (and don't turn the
	// day, as they do elsewhere on this page), and the hour that is open has full-size buttons on to
	// the hours beside it.
	const strip = sounds.locator('li.open button[data-hour]');
	const stops = await strip.evaluateAll((els) => els.map((el) => (el as HTMLElement).tabIndex));
	expect(stops.filter((n) => n === 0).length, 'one stop for the Tab key').toBe(1);
	const at = await strip.evaluateAll((els) => els.findIndex((el) => el.getAttribute('aria-expanded') === 'true'));
	expect(stops[at], 'and it is the open hour').toBe(0);
	const steps = hour.getByRole('button', { name: /^(Earlier: |Later: |No earlier hour$|No later hour$)/ });
	if (stops.length === 1) {
		await expect(steps).toHaveCount(0);
	} else {
		await expect(steps).toHaveCount(2);
		if (at === 0) await expect(hour.getByRole('button', { name: 'No earlier hour' })).toHaveAttribute('aria-disabled', 'true');
		const [word, key, to] = at + 1 < stops.length ? ['Later', 'ArrowRight', at + 1] : ['Earlier', 'ArrowLeft', at - 1];
		await strip.nth(at).focus();
		await page.keyboard.press(key);
		await expect(strip.nth(to)).toBeFocused();
		await page.keyboard.press('Home');
		await expect(strip.first()).toBeFocused();
		await page.keyboard.press('ArrowLeft');
		await page.waitForTimeout(250);
		expect(new URL(page.url()).pathname, 'the arrow keys on a strip leave the day where it is').toBe(`/journal/${found}`);
		await hour.getByRole('button', { name: new RegExp(`^${word}: `) }).click();
		await expect(strip.nth(to)).toHaveAttribute('aria-expanded', 'true');
		await expect(strip.nth(at)).toHaveAttribute('aria-expanded', 'false');
		await expect(strip.nth(to)).toHaveAttribute('tabindex', '0');
		await expect(hour).toContainText(/Heard (once|\d+ times) during this hour\./);
		await strip.nth(at).click();
		await expect(bar).toHaveAttribute('aria-expanded', 'true');
	}
	// Pressed again, or closed, the hour is put away.
	await hour.getByRole('button', { name: 'Close' }).click();
	await expect(hour).toHaveCount(0);
	await expect(bar).toHaveAttribute('aria-expanded', 'false');
});

test('a recording deleted on its own waits in Recently deleted, and comes back', async ({ page }) => {
	const item = items.find((i) => !i.clip.pinned);
	test.skip(!item, 'this station has kept no recordings');
	const done = await post(page, '/api/v2/recordings/delete', { ids: [item!.id] });
	try {
		expect(done.deleted).toBe(1);
		const still = await (await page.request.get(`/api/v2/detections/${item!.id}`)).json();
		expect(still.event.clip, 'the detection stays, without its recording').toBeNull();
		await page.goto('/recordings/deleted');
		await settled(page);
		const row = page.locator('li', { hasText: `1 recording of the ${item!.common_name}` });
		await expect(row).toBeVisible();
		await row.getByRole('button', { name: 'Restore' }).click();
		await expect(page.locator('.done')).toContainText(`1 recording of the ${item!.common_name} restored`);
	} finally {
		await post(page, '/api/v2/deleted/recordings/restore', { deleted_utc_ms: done.deleted_utc_ms });
	}
	const back = await (await page.request.get(`/api/v2/detections/${item!.id}`)).json();
	expect(back.event.clip, 'its recording is back').toBeTruthy();
});
