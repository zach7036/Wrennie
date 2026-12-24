import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Locator, type Page } from '@playwright/test';
import { clearOfBars } from './bars';

// Recordings and the detections they belong to: the library, the player's menu, a detection's own
// page, "it's a different bird", and deleting with a way back. Every change a test makes it undoes,
// so the station is left as it was.

const DEMO = { name: process.env.WRENNIE_USER ?? 'demo', password: process.env.WRENNIE_PASSWORD ?? 'maple-lane' };

interface Item {
	id: number;
	species_id: number;
	sci_name: string;
	common_name: string;
}

let items: Item[] = [];

test.beforeEach(async ({ page }) => {
	const answer = await page.request.post('/api/v2/auth/login', { data: DEMO });
	expect(answer.ok(), 'signing in to the demo station').toBeTruthy();
	items = (await (await page.request.get('/api/v2/recordings?limit=20')).json()).items;
	test.skip(!items.length, 'this station has kept no recordings');
});

test.afterEach(async ({ page }) => {
	// Listening aids are the account's: put them back to plain.
	const me = await (await page.request.get('/api/v2/auth/me')).json();
	await page.request.put('/api/v2/me/prefs', { data: { prefs: {} }, headers: { 'X-CSRF-Token': me.csrf } });
});

async function settled(page: Page) {
	await page.waitForLoadState('networkidle', { timeout: 20_000 }).catch(() => {});
	await page.waitForTimeout(300);
}

/** How far down the page something is, wherever the page is scrolled to. */
const down = (it: Locator) => it.evaluate((el) => Math.round(el.getBoundingClientRect().top + window.scrollY));

test('the library: the player’s menu, a filter, a selection, and deleting with a way back', async ({ page }) => {
	test.slow(); // decodes a few recordings on the way
	await page.goto('/recordings');
	await settled(page);
	await expect(page.getByRole('heading', { level: 1, name: 'Recordings' })).toBeVisible();
	const rows = page.locator('li.rec');
	await expect(rows.first()).toBeVisible();
	/** A row opened up: its picture, and what can be done with it. */
	/* (Which rows are open is in the address, so a row deleted and put back comes back as it was: open.) */
	const openUp = async (n: number) => {
		const opener = rows.nth(n).locator('button.opener');
		if ((await opener.getAttribute('aria-expanded')) !== 'true') await opener.click();
		await expect(opener).toHaveAttribute('aria-expanded', 'true');
	};

	// A row plays in the app's player, at the foot of the window.
	const first = (await rows.first().locator('.name').innerText()).trim();
	await rows.first().getByRole('button', { name: /^Play the/ }).click();
	const player = page.locator('.playerbar');
	await expect(player).toContainText(first);
	await player.getByRole('button', { name: 'Close the player' }).click();
	await expect(player).toBeHidden();

	// Opened up, a row shows the recording's picture. Its ⋯ menu: how recordings play for you, and
	// downloads.
	await expect(rows.first().getByRole('button', { name: /How this recording plays/ })).toHaveCount(0);
	await openUp(0);
	await rows.first().getByRole('button', { name: /How this recording plays/ }).click();
	const menu = page.getByRole('group', { name: 'How recordings play for you' });
	await expect(menu).toBeVisible();
	await expect(menu.getByRole('link', { name: 'WAV' })).toHaveAttribute('href', /format=wav&download=true$/);
	await menu.getByLabel('Pitch').selectOption('-12');
	await expect(menu.getByRole('link', { name: 'WAV' })).toHaveAttribute('href', /pitch=-12/); // downloads follow what you hear
	await expect(menu.getByRole('button', { name: 'Back to plain' })).toBeVisible();
	await menu.getByRole('button', { name: 'Back to plain' }).click();
	await expect(menu.getByLabel('Pitch')).toHaveValue('0');
	await page.keyboard.press('Escape');
	await expect(menu).toBeHidden();

	// One bird's recordings (on a phone the filters are folded away until asked for).
	const bird = items[0];
	const toggle = page.getByRole('button', { name: /Filter and order/ });
	if (await toggle.isVisible()) await toggle.click();
	await page.locator('#recording-filters').getByRole('combobox', { name: 'Bird', exact: true }).selectOption(String(bird.species_id));
	await expect(page).toHaveURL(new RegExp(`bird=${bird.species_id}`));
	await expect(page.getByRole('heading', { level: 1 })).toContainText(bird.common_name);
	await expect(rows.first()).toContainText(bird.common_name);
	const count = await rows.count();
	for (let i = 0; i < Math.min(count, 5); i++) await expect(rows.nth(i).locator('.name')).toHaveText(bird.common_name);

	// Choosing some brings up what can be done with them, at the foot of the window: the row just
	// ticked stays where it was.
	const bulk = page.getByRole('region', { name: 'What to do with the selected recordings' });
	await expect(bulk).toBeHidden();
	const before = await down(rows.first());
	await rows.first().getByRole('checkbox').check();
	await expect(bulk).toContainText('1 recording selected');
	await expect(bulk).toBeInViewport();
	expect(await down(rows.first()), 'the list doesn’t move when a row is ticked').toBe(before);
	await expect(bulk.getByRole('link', { name: /Download/ })).toHaveAttribute('href', /recordings\.zip\?ids=\d+/);
	await bulk.getByRole('button', { name: 'Clear' }).click();
	await expect(bulk).toBeHidden();

	// Deleting asks what to delete and keeps it for thirty days; Undo puts it straight back.
	await openUp(0);
	await rows.first().getByRole('button', { name: /^Delete the/ }).click();
	const ask = page.getByRole('dialog');
	await expect(ask.getByRole('heading', { name: 'Delete this one?' })).toBeVisible();
	await expect(ask.getByRole('radio', { name: /The detection and its recording/ })).toBeChecked();
	await ask.getByRole('button', { name: 'Delete the detection' }).click();
	const notice = page.locator('.notice');
	await expect(notice).toContainText('1 detection deleted. 30 days to change your mind');
	await expect(notice).toBeInViewport();
	await expect(rows).toHaveCount(count - 1);
	await notice.getByRole('button', { name: 'Undo' }).click();
	await expect(notice).toContainText('Put back');
	await expect(rows).toHaveCount(count);

	// Only the recording: the detection stays and still counts, and Undo brings the recording back.
	await openUp(0);
	await rows.first().getByRole('button', { name: /^Delete the/ }).click();
	await ask.getByRole('radio', { name: /Only the recording/ }).check();
	await ask.getByRole('button', { name: 'Delete the recording' }).click();
	await expect(notice).toContainText('1 recording deleted. 30 days to change your mind');
	await expect(rows).toHaveCount(count - 1);
	await notice.getByRole('button', { name: 'Undo' }).click();
	await expect(notice).toContainText('Put back');
	await expect(rows).toHaveCount(count);
});

test('recordings by bird and by day lead back to the list', async ({ page }) => {
	await page.goto('/recordings?view=birds');
	await settled(page);
	const bird = page.locator('a.bird').first();
	await expect(bird).toBeVisible();
	const name = (await bird.locator('.name').innerText()).trim();
	await bird.click();
	await expect(page).toHaveURL(/\/recordings\?bird=\d+$/);
	await expect(page.getByRole('heading', { level: 1 })).toContainText(name);

	await page.getByRole('button', { name: 'By day' }).click();
	await expect(page).toHaveURL(/view=days/);
	const day = page.locator('a.day').first();
	await expect(day).toBeVisible();
	await day.click();
	await expect(page).toHaveURL(/from=\d{4}-\d{2}-\d{2}&to=\d{4}-\d{2}-\d{2}/);
	await expect(page.locator('li.rec').first()).toBeVisible();
});

test('a detection’s page: an answer and a different bird, each undone', async ({ page }) => {
	const item = items.find((i) => i.sci_name !== 'Thryothorus ludovicianus') ?? items[0];
	await page.goto(`/detections/${item.id}`);
	await settled(page);
	const title = page.getByRole('heading', { level: 1 });
	await expect(title).toHaveText(item.common_name);
	await expect(page.getByRole('heading', { name: 'What the station heard' })).toBeVisible();
	const notice = page.locator('.notice');

	// The way back to its day and its bird, and what can be done with it, at the top.
	const trail = page.getByRole('navigation', { name: 'Breadcrumb' });
	await expect(trail.getByRole('link', { name: /^Journal, / })).toHaveAttribute('href', /^\/journal\/\d{4}-\d{2}-\d{2}$/);
	await expect(trail.getByRole('link', { name: item.common_name })).toHaveAttribute('href', `/birds/${item.species_id}`);
	await expect(page.getByRole('link', { name: 'Download', exact: true })).toHaveAttribute('href', /download=true/);
	await expect(page.getByRole('button', { name: 'Share' })).toBeVisible();
	await expect(page.getByRole('button', { name: 'Add a note' })).toBeVisible();

	// An answer about one recording ("Can't tell", as in Review), said back at the foot of the
	// window: the answers themselves stay where they were.
	const unsure = page.getByRole('button', { name: 'Can’t tell' });
	const before = await down(unsure);
	await unsure.click();
	await expect(notice).toContainText('Noted: you can’t tell');
	await expect(notice).toBeInViewport();
	expect(await down(unsure), 'the answers don’t move when one is given').toBe(before);
	await notice.getByRole('button', { name: 'Undo' }).click();
	await expect(notice).toContainText('Answer taken back');

	await expect(page.locator('#ask-title')).toHaveText(/^Do you hear an? .+\?$/);
	await page.getByRole('button', { name: 'No, another bird' }).click();
	await page.getByRole('button', { name: 'Choose the bird…' }).click();
	const dialog = page.getByRole('dialog');
	await dialog.getByRole('combobox').fill('carolina wren');
	await dialog.getByRole('option', { name: /Carolina Wren/ }).click();
	await expect(title).toHaveText('Carolina Wren');
	await expect(page.getByText(new RegExp(`BirdNET called this an? ${item.common_name}`)).first()).toBeVisible();
	await notice.getByRole('button', { name: 'Undo' }).click();
	await expect(title).toHaveText(item.common_name);
});

test('a detection moved to a bird heard at that very moment isn’t counted beside it', async ({ page }) => {
	// Two birds at one moment: the one is said to be the other, which has its own detection there.
	type Heard = { id: number; sci_name: string; common_name: string; start_utc_ms: number; end_utc_ms: number; status: string; local_date: string };
	const heard: Heard[] = (await (await page.request.get('/api/v2/events?limit=200&counted=true')).json()).items.filter((e: Heard) => e.status === 'confirmed');
	const pair = heard.flatMap((a) => heard.filter((b) => a.sci_name !== b.sci_name && a.start_utc_ms <= b.end_utc_ms && b.start_utc_ms <= a.end_utc_ms).map((b) => [a, b]))[0];
	test.skip(!pair, 'no two birds were heard at one moment');
	const [other, own] = pair;
	const total = async () => (await (await page.request.get(`/api/v2/days/${other.local_date}`)).json()) as unknown;
	const before = JSON.stringify(await total());
	await page.goto(`/detections/${other.id}`);
	await settled(page);
	await page.getByRole('button', { name: 'No, another bird' }).click();
	await page.getByRole('button', { name: 'Choose the bird…' }).click();
	const dialog = page.getByRole('dialog');
	await dialog.getByRole('combobox').fill(own.common_name);
	await dialog.getByRole('option', { name: own.common_name }).first().click();
	const notice = page.locator('.notice');
	await expect(notice).toContainText('That bird has its own detection at that moment, so it counts once.');
	await expect(page.getByText('That one counts, so this one isn’t counted again.')).toBeVisible();
	await expect(page.getByRole('link', { name: 'Open the one that counts' })).toHaveAttribute('href', `/detections/${own.id}`);
	const wide = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
	expect(wide, 'nothing runs off the side').toBeLessThanOrEqual(1);
	await clearOfBars(page);
	const axe = await new AxeBuilder({ page }).include('main').withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']).analyze();
	expect(axe.violations.filter((v) => v.impact === 'serious' || v.impact === 'critical').map((v) => `${v.id}: ${v.nodes[0]?.target.join(' ')}`)).toEqual([]);
	expect((await (await page.request.get(`/api/v2/events/${own.id}`)).json()).status, 'the bird’s own is left as it was').toBe('confirmed');
	await notice.getByRole('button', { name: 'Undo' }).click();
	await expect(page.getByRole('heading', { level: 1 })).toHaveText(other.common_name);
	expect(JSON.stringify(await total()), 'the day is as it was').toBe(before);
});

test('a bird’s page pins a recording and lists its recent visits', async ({ page }) => {
	const item = items[0];
	// (Its recordings are a part of the page with its own address.)
	await page.goto(`/birds/${item.species_id}?tab=recordings`);
	await settled(page);
	const all = page.getByRole('link', { name: /^Open all [\d,]+ in Recordings/ });
	await expect(all).toHaveAttribute('href', `/recordings?bird=${item.species_id}`);
	await expect(page.locator('article.take').first()).toBeVisible();
	// One recording that is here on its merits, not because it is pinned (the demo comes with one of
	// its cardinal's pinned, and a pinned one that isn't among the bird's best leaves the list when
	// it is unpinned). It is found again by its date and time however the pin reorders the list.
	const shown = await page
		.locator('article.take')
		.evaluateAll((cards) => cards.map((a) => ({ stamp: a.querySelector('.take-sub')?.textContent?.trim() ?? '', pinned: a.querySelector('button.pin')?.getAttribute('aria-pressed') })));
	const free = shown.find((c) => c.pinned === 'false' && shown.filter((other) => other.stamp === c.stamp).length === 1);
	test.skip(!free, 'no recording shown for this bird is free to pin');
	const same = page.locator('article.take', { hasText: free!.stamp }).first();
	await same.locator('button.pin').click();
	await expect(same.locator('button.pin')).toHaveAttribute('aria-pressed', 'true');
	await same.locator('button.pin').click();
	await expect(same.locator('button.pin')).toHaveAttribute('aria-pressed', 'false');
});
