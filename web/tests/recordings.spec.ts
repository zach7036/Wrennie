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

/** Nothing runs off the side, and everyone can read and use it. */
async function fits(page: Page, where: string) {
	const wide = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
	expect(wide, `nothing runs off the side ${where}`).toBeLessThanOrEqual(1);
	await clearOfBars(page);
	const axe = await new AxeBuilder({ page }).include('main').withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']).analyze();
	expect(axe.violations.filter((v) => v.impact === 'serious' || v.impact === 'critical').map((v) => `${v.id} ${where}: ${v.nodes[0]?.target.join(' ')}`)).toEqual([]);
}

/** Every answer about a detection, taken back for good (run in the page, signed in as it is). */
const clear = async (id: number) => {
	const me = await (await fetch('/api/v2/auth/me')).json();
	const given = (await (await fetch(`/api/v2/detections/${id}`)).json()).reviews.find((r: { undone: boolean }) => !r.undone);
	if (given) await fetch(`/api/v2/reviews/${given.id}`, { method: 'DELETE', headers: { 'X-CSRF-Token': me.csrf } });
};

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
	await expect(notice).toContainText('1 detection deleted. You can restore it for 30 days');
	await expect(notice).toBeInViewport();
	await expect(rows).toHaveCount(count - 1);
	await notice.getByRole('button', { name: 'Undo' }).click();
	await expect(notice).toContainText('Restored');
	await expect(rows).toHaveCount(count);

	// Only the recording: the detection stays and still counts, and Undo brings the recording back.
	await openUp(0);
	await rows.first().getByRole('button', { name: /^Delete the/ }).click();
	await ask.getByRole('radio', { name: /Only the recording/ }).check();
	await ask.getByRole('button', { name: 'Delete the recording' }).click();
	await expect(notice).toContainText('1 recording deleted. You can restore it for 30 days');
	await expect(rows).toHaveCount(count - 1);
	await notice.getByRole('button', { name: 'Undo' }).click();
	await expect(notice).toContainText('Restored');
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
	// The recording, played: the app's player says which bird it is, and follows every answer.
	const player = page.locator('.playerbar .title');
	await page.goto(`/recordings?bird=${item.species_id}`);
	await settled(page);
	await page.locator('li.rec').first().getByRole('button', { name: /^Play the/ }).click();
	await expect(player).toHaveText(item.common_name);
	await player.click();
	await expect(page).toHaveURL(/\/detections\/\d+$/);
	await settled(page);

	// The way back to its day and its bird, and what can be done with it, at the top.
	const trail = page.getByRole('navigation', { name: 'Breadcrumb' });
	await expect(trail.getByRole('link', { name: /^Journal, / })).toHaveAttribute('href', /^\/journal\/\d{4}-\d{2}-\d{2}$/);
	await expect(trail.getByRole('link', { name: item.common_name })).toHaveAttribute('href', `/birds/${item.species_id}`);
	await expect(page.getByRole('link', { name: 'Download', exact: true })).toHaveAttribute('href', /download=true/);
	await expect(page.getByRole('button', { name: 'Share' })).toBeVisible();
	await expect(page.getByRole('button', { name: 'Add a note' })).toBeVisible();

	// An answer takes the question's place, in sight and where the keyboard is; Undo asks again.
	const card = page.locator('section.ask');
	const asked = page.locator('#ask-title');
	await expect(asked).toHaveText(new RegExp(`^Do you hear an? ${item.common_name}\\?$`));
	await card.getByRole('button', { name: 'Can’t tell' }).click();
	await expect(asked).toHaveText('You couldn’t tell');
	await expect(card).toContainText('Nothing changes.');
	await expect(asked).toBeInViewport();
	await expect(asked).toBeFocused();
	await expect(card.getByRole('button')).toHaveText(['Undo', 'Change your answer']);
	await card.getByRole('button', { name: 'Undo' }).click();
	await expect(asked).toHaveText(/^Do you hear an? .+\?$/);

	// A different bird: said in the question's place, and by the player.
	await page.getByRole('button', { name: 'No, another bird' }).click();
	await page.getByRole('button', { name: 'Choose the bird…' }).click();
	const dialog = page.getByRole('dialog');
	await dialog.getByRole('combobox').fill('carolina wren');
	await dialog.getByRole('option', { name: /Carolina Wren/ }).click();
	await expect(title).toHaveText('Carolina Wren');
	await expect(asked).toHaveText('You heard a Carolina Wren');
	await expect(card).toContainText(`This replaces BirdNET’s answer, ${item.common_name}.`);
	await expect(player).toHaveText('Carolina Wren');
	await expect(page.locator('main')).not.toContainText(`Do you hear`);
	await fits(page, 'with a bird changed');

	// It can be changed again, or left as it is. Opened later, there is nothing just done to undo.
	await page.reload();
	await settled(page);
	await expect(asked).toHaveText('You heard a Carolina Wren');
	await expect(card.getByRole('button')).toHaveText(['Change your answer']);
	await card.getByRole('button', { name: 'Change your answer' }).click();
	await expect(asked).toHaveText('Which bird do you hear?');
	await expect(card).toContainText('It’s a Carolina Wren now. BirdNET called it a');
	await fits(page, 'with an answer being changed');
	await card.getByRole('button', { name: 'Keep the answer' }).click();
	await expect(asked).toHaveText('You heard a Carolina Wren');
	await card.getByRole('button', { name: 'Change your answer' }).click();
	await card.getByRole('button', { name: 'No bird at all' }).click();
	await expect(asked).toHaveText('You heard no bird at all');
	await expect(title).toHaveText(item.common_name);
	// Undo steps back to the answer before it.
	await card.getByRole('button', { name: 'Undo' }).click();
	await expect(asked).toHaveText('You heard a Carolina Wren');
	// And back to the bird BirdNET named, whose own yes and no are then taken back too.
	await card.getByRole('button', { name: 'Change your answer' }).click();
	await card.getByRole('button', { name: new RegExp(`^It is an? ${item.common_name}$`) }).click();
	await expect(asked).toHaveText(new RegExp(`^You heard an? ${item.common_name}$`));
	await expect(title).toHaveText(item.common_name);
	await page.evaluate(clear, Number(page.url().split('/').pop()));
	await page.reload();
	await expect(asked).toHaveText(/^Do you hear an? .+\?$/);
});

test('Recordings: a bird changed there is changed in the player too, and Undo changes it back', async ({ page }) => {
	const item = items.find((i) => i.sci_name !== 'Thryothorus ludovicianus') ?? items[0];
	const player = page.locator('.playerbar .title');
	await page.goto(`/recordings?bird=${item.species_id}`);
	await settled(page);
	const row = page.locator('li.rec').first();
	await row.getByRole('button', { name: /^Play the/ }).click();
	await expect(player).toHaveText(item.common_name);
	const opener = row.locator('button.opener');
	if ((await opener.getAttribute('aria-expanded')) !== 'true') await opener.click();
	await row.getByRole('button', { name: /different bird/ }).click();
	const dialog = page.getByRole('dialog');
	await dialog.getByRole('combobox').fill('carolina wren');
	await dialog.getByRole('option', { name: /Carolina Wren/ }).click();
	await expect(player).toHaveText('Carolina Wren');
	await page.getByRole('button', { name: 'Undo' }).click();
	await expect(player).toHaveText(item.common_name);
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
	const card = page.locator('section.ask');
	await expect(card).toContainText('That bird already has a detection at the same moment, so it’s only counted once.');
	await expect(card.getByRole('link', { name: 'Open the one that counts' })).toHaveAttribute('href', `/detections/${own.id}`);
	const wide = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
	expect(wide, 'nothing runs off the side').toBeLessThanOrEqual(1);
	await clearOfBars(page);
	const axe = await new AxeBuilder({ page }).include('main').withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']).analyze();
	expect(axe.violations.filter((v) => v.impact === 'serious' || v.impact === 'critical').map((v) => `${v.id}: ${v.nodes[0]?.target.join(' ')}`)).toEqual([]);
	expect((await (await page.request.get(`/api/v2/events/${own.id}`)).json()).status, 'the bird’s own is left as it was').toBe('confirmed');
	await card.getByRole('button', { name: 'Undo' }).click();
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

test('a browser that can’t play Opus is given the recording as WAV', async ({ page }) => {
	// An older iPhone or iPad, or Safari from before 2025: it refuses what a station saves its recordings as.
	await page.addInitScript(() => {
		const real = OfflineAudioContext.prototype.decodeAudioData;
		OfflineAudioContext.prototype.decodeAudioData = function (this: OfflineAudioContext, data: ArrayBuffer) {
			const kind = String.fromCharCode(...new Uint8Array(data.slice(0, 4)));
			return kind === 'RIFF' ? real.call(this, data) : Promise.reject(new DOMException('Decoding failed', 'EncodingError'));
		};
	});
	const asked: string[] = [];
	page.on('request', (r) => r.url().includes('/api/v2/clips/') && asked.push(r.url().split('/api/v2/clips/')[1]));
	await page.goto(`/detections/${items[0].id}`);
	const player = page.getByRole('main').locator('.spec').first();
	await player.scrollIntoViewIfNeeded(); // (a phone fetches it when it comes into view)
	await expect.poll(() => asked.some((a) => a.includes('format=wav')), { timeout: 15_000 }).toBeTruthy();
	await player.getByRole('button', { name: /^Play / }).click();
	await expect(player.getByRole('button', { name: /^Pause / })).toBeVisible();
	// Once it is known, the station isn't asked for the other first.
	const before = asked.length;
	await page.getByRole('main').getByRole('link', { name: items[0].common_name }).first().click();
	await expect(page).toHaveURL(/\/birds\/\d+/);
	await settled(page);
	expect(asked.slice(before).filter((a) => !a.includes('format=wav'))).toEqual([]);
});

test('sharing and copying at an address without https', async ({ page }) => {
	// A station's own address at home is plain http, where a browser gives a page neither a share
	// sheet nor its clipboard.
	await page.addInitScript(() => {
		Object.defineProperty(window, 'isSecureContext', { value: false });
		Object.defineProperty(navigator, 'share', { value: undefined });
		Object.defineProperty(navigator, 'clipboard', { value: undefined });
		(window as any).copied = [];
		document.execCommand = (what: string) => {
			if (what === 'copy') (window as any).copied.push((document.activeElement as HTMLTextAreaElement).value);
			return true;
		};
	});
	const copied = () => page.evaluate(() => (window as any).copied as string[]);
	await page.goto(`/birds/${items[0].species_id}`);
	await page.getByRole('button', { name: `Share ${items[0].common_name}` }).click();
	await expect(page.getByText('Link copied')).toBeVisible();
	expect((await copied())[0]).toContain(`/birds/${items[0].species_id}`);

	await page.goto('/station/settings/people');
	await page.route('**/api/v2/tokens', (route) => (route.request().method() === 'POST' ? route.fulfill({ json: { id: 1, token: 'made-up-token' } }) : route.continue()));
	const tokens = page.getByRole('region', { name: 'Tokens for other programs' });
	await tokens.getByLabel('What it’s for').fill('A test’s program');
	await tokens.getByRole('button', { name: 'Make a token' }).click();
	await tokens.getByRole('button', { name: 'Copy token' }).click();
	await expect(tokens.getByRole('button', { name: 'Copied' })).toBeVisible();
	expect(await copied()).toContain('made-up-token');
	// A browser that won't copy at all says what to do.
	await page.evaluate(() => (document.execCommand = () => false));
	await expect(tokens.getByRole('button', { name: 'Copy token' })).toBeVisible();
	await tokens.getByRole('button', { name: 'Copy token' }).click();
	await expect(tokens.getByRole('status')).toHaveText('It couldn’t be copied. Select the token above and copy it.');
});
