import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';
import { clearOfBars } from './bars';

// Alerts in a station's own words, the birds anyone hears about, an uptime monitor, and the
// station's web address and own sensors. Every change a test makes it undoes, so the station is
// left as it was; nothing a test adds can reach anyone (its addresses are a port nothing listens on).

const DEMO = { name: process.env.WRENNIE_USER ?? 'demo', password: process.env.WRENNIE_PASSWORD ?? 'maple-lane' };
const NOWHERE = 'http://127.0.0.1:9';
const JAY = 'Cyanocitta cristata';

interface Target {
	id: number;
	name: string;
	kind: string;
	config: Record<string, unknown>;
}

let csrf = '';
let settingsBefore: Record<string, unknown> = {};

// (The station closes a connection left idle for five seconds, sometimes just as it is used again.)
const get = async (page: Page, path: string) => (await page.request.get(path, { maxRetries: 2 })).json();
const post = async (page: Page, path: string, data: unknown) => (await page.request.post(path, { data, headers: { 'X-CSRF-Token': csrf } })).json();
const targets = async (page: Page): Promise<Target[]> => (await get(page, '/api/v2/notify/targets')).items;

test.beforeEach(async ({ page }) => {
	const answer = await page.request.post('/api/v2/auth/login', { data: DEMO });
	expect(answer.ok(), 'signing in to the demo station').toBeTruthy();
	csrf = (await answer.json()).csrf;
	settingsBefore = await get(page, '/api/v2/settings');
});

test.afterEach(async ({ page }) => {
	// Whatever a test left behind: the places it added, the bird it put on a list, the settings it saved.
	for (const t of await targets(page)) {
		if (t.name.startsWith('Test ')) await page.request.delete(`/api/v2/notify/targets/${t.id}`, { headers: { 'X-CSRF-Token': csrf } });
	}
	await post(page, '/api/v2/notify/birds', { sci_name: JAY, never: false, listed: false });
	for (const link of (await get(page, '/api/v2/share-links')).items as { id: number; label: string }[]) {
		if (link.label.startsWith('Test ')) await page.request.delete(`/api/v2/share-links/${link.id}`, { headers: { 'X-CSRF-Token': csrf } });
	}
	const now = await get(page, '/api/v2/settings');
	if (now.revision !== settingsBefore.revision) {
		const { revision: _revision, applied_revision: _applied, ...settings } = settingsBefore;
		await page.request.put('/api/v2/settings', { data: { revision: now.revision, settings }, headers: { 'X-CSRF-Token': csrf } });
	}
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

async function chooseJay(page: Page) {
	const picker = page.getByRole('dialog');
	await picker.getByRole('combobox').fill('blue jay');
	await picker.getByRole('option', { name: /Blue Jay/ }).click();
	await expect(picker).toBeHidden();
}

/** The page starts with the settings of all the places at once, where alerts go to several: this one's alone. */
async function choosePlace(page: Page, name: string) {
	const pick = page.getByRole('group', { name: 'Apply these settings to' }).getByRole('button', { name, exact: true });
	if (await pick.count()) await pick.click();
}

test('Settings → Notifications: a place alerts go, in its own words', async ({ page }) => {
	const made = await post(page, '/api/v2/notify/targets', { kind: 'webhook', name: 'Test hook', secret: { url: `${NOWHERE}/hook` } });
	const example: string = (await post(page, '/api/v2/notify/preview', {})).bird;
	await page.goto('/station/settings/notifications');
	await settled(page);
	await expect(page.locator('li.target', { hasText: 'Test hook' })).toContainText('Webhook · Nothing sent yet');
	await choosePlace(page, 'Test hook');
	const says = page.getByRole('region', { name: /^What an alert says/ });
	await expect(says.locator('.more')).toContainText('Wrennie’s own wording');
	await says.getByRole('button', { name: 'Change the wording' }).click();
	const editor = says.locator('.editor');

	// The alert is drawn as a phone shows it, once on the page, and follows the wording as it is typed.
	const phone = page.getByRole('group', { name: 'How an alert will look' });
	await expect(phone).toHaveCount(1);
	const first = phone.locator('.bubble').first();
	await expect(first.locator('strong')).toContainText(example); // Wrennie's own, until there is another
	await editor.getByLabel('Title', { exact: true }).fill('Heard: {bird}');
	await expect(first.locator('strong')).toHaveText(`Heard: ${example}`);

	// What a message can say goes in where the cursor is, and says what it is.
	const message = editor.getByLabel('Message', { exact: true });
	await message.fill('It is ');
	await editor.getByRole('button', { name: /^\{reason\}/ }).click();
	await expect(message).toHaveValue('It is {reason}');
	await expect(editor.locator('.places')).toContainText('Why you’re getting this alert');
	await expect(first).toContainText(/It is \S/);
	await expect(editor.getByRole('button', { name: /^\{confidence_percent\}/ })).toHaveCount(0); // the rarer ones wait
	await editor.getByRole('button', { name: /^\d+ more$/ }).click();
	await expect(editor.getByRole('button', { name: /^\{confidence_percent\}/ })).toBeVisible();

	// A name that isn't one is said so, under the wording and on saving.
	await message.fill('It is {reason} {comname}');
	await expect(editor.locator('.reads')).toContainText(/\{comname\}\s+isn’t a detail you can add/);
	await editor.getByRole('button', { name: 'Save' }).click();
	await expect(editor.getByRole('alert')).toContainText('{comname} isn’t one of the available placeholders');
	await message.fill('It is {reason}. {link}');
	await expect(editor.locator('.reads')).toContainText('Links stay empty until you set the station’s web address');
	await message.fill('It is {reason}.');

	// Several birds at once, in other words: a second alert on the phone.
	await editor.getByLabel('Use different wording when several birds are heard at once').check();
	await editor.getByLabel('Title for several').fill('{count} birds at {station}');
	await expect(phone.locator('.bubble').nth(1).locator('strong')).toHaveText(/^3 birds at \S/);
	await fitsAndReads(page, 'with the wording open');
	await editor.getByRole('button', { name: 'Save' }).click();

	// Saved, said in a line, and the phone goes on showing it as the station reads it.
	await expect(says.locator('.more')).toContainText('Its own wording');
	await expect(first.locator('strong')).toHaveText(`Heard: ${example}`);

	// How often, and new birds that wait for a yes: each a choice of its own on the page, saved as it is made.
	const gap = page.getByLabel(/Time between alerts about the same bird/);
	await gap.selectOption('60');
	const possible = page.getByLabel(/A new bird waiting for your approval/);
	await possible.check();
	const config = async () => (await targets(page)).find((t) => t.id === made.target.id)!.config;
	await expect.poll(config).toMatchObject({
		title: 'Heard: {bird}',
		body: 'It is {reason}.',
		many_title: '{count} birds at {station}',
		gap_minutes: 60,
		possible: true
	});
	await expect(gap).toHaveValue('60');
	await expect(possible).toBeChecked();

	// The wording is there when opened again.
	await says.getByRole('button', { name: 'Change the wording' }).click();
	await expect(editor.getByLabel('Title', { exact: true })).toHaveValue('Heard: {bird}');
	await expect(editor.getByLabel('Title for several')).toHaveValue('{count} birds at {station}');

	// Emptied, it is Wrennie's own wording again.
	await editor.getByLabel('Title', { exact: true }).fill('');
	await editor.getByLabel('Message', { exact: true }).fill('');
	await editor.getByLabel('Use different wording when several birds are heard at once').uncheck();
	await editor.getByRole('button', { name: 'Save' }).click();
	await expect(says.locator('.more')).toContainText('Wrennie’s own wording');
	const after = (await targets(page)).find((t) => t.id === made.target.id)!;
	expect(after.config.title ?? '').toBe('');
	expect(after.config.many_title ?? '').toBe('');

	// Cancel leaves everything as it was.
	await says.getByRole('button', { name: 'Change the wording' }).click();
	await editor.getByLabel('Title', { exact: true }).fill('Never saved');
	await editor.getByRole('button', { name: 'Cancel' }).click();
	await expect(editor).toHaveCount(0);
	expect((await targets(page)).find((t) => t.id === made.target.id)!.config.title ?? '').toBe('');
});

test('Settings → Notifications: only the reports, and a message for each bird', async ({ page }) => {
	// As BirdNET-Pi's owners had them: a place that hears of no birds, only its report, and one
	// whose automations read one bird a message.
	const made = await post(page, '/api/v2/notify/targets', { kind: 'webhook', name: 'Test reports', secret: { url: `${NOWHERE}/hook` } });
	await page.goto('/station/settings/notifications');
	await settled(page);
	await choosePlace(page, 'Test reports');
	// How much a place hears is one choice of four, each saying what it means; the last is no birds at all.
	const none = page.getByRole('radiogroup', { name: 'How much to tell Test reports' }).getByRole('radio', { name: /^No birds/ });
	await none.check();
	const level = async () => (await get(page, '/api/v2/notify/targets')).items.find((t: { id: number }) => t.id === made.target.id)?.level;
	await expect.poll(level).toBe('reports');
	await expect(none).toBeChecked();

	const says = page.getByRole('region', { name: /^What an alert says/ });
	await says.getByRole('button', { name: 'Change the wording' }).click();
	const editor = says.locator('.editor');
	const several = editor.getByLabel('Use different wording when several birds are heard at once');
	await expect(several).toBeVisible();
	await editor.getByLabel('Send a separate message for each bird, even when several are heard at once').check();
	await expect(several).toHaveCount(0); // nothing to word for several when each bird has its own
	await expect(page.getByRole('group', { name: 'How an alert will look' }).locator('.bubble')).toHaveCount(1);
	await fitsAndReads(page, 'with a message for each bird');
	await editor.getByRole('button', { name: 'Save' }).click();
	await expect(says.locator('.more')).toContainText('Each bird gets its own message');
	expect((await targets(page)).find((t) => t.id === made.target.id)!.config.one_per_bird).toBe(true);
});

test('Settings → Notifications: the birds anyone hears about', async ({ page }) => {
	await page.goto('/station/settings/notifications');
	await settled(page);
	const card = page.locator('#alert-birds');
	const every = card.getByRole('radio', { name: /Every bird/ });
	const some = card.getByRole('radio', { name: /Only the birds on a list/ });
	await expect(every).toBeChecked();
	const never = card.getByRole('list', { name: 'Never send alerts about' });
	const listed = card.getByRole('list', { name: 'Birds you get alerts for' });

	// A bird no one is told about: here, and on its own page.
	await card.getByRole('button', { name: 'Add a bird' }).click();
	await chooseJay(page);
	await expect(never.getByRole('link', { name: 'Blue Jay' })).toBeVisible();
	await expect(card.getByRole('status')).toContainText('No more alerts about the Blue Jay.');
	const jay = (await get(page, '/api/v2/notify/birds')).never.find((b: { sci_name: string }) => b.sci_name === JAY);
	expect((await get(page, `/api/v2/species/${jay.species_id}`)).prefs.alerts).toBe('never');

	// Only the birds on a list: said at once, and the station goes by it.
	await some.check();
	await expect(card.getByRole('status')).toContainText('You’ll only get alerts about the birds on this list.');
	expect((await get(page, '/api/v2/settings')).alerts.birds).toBe('listed');
	await expect(card).toContainText('This list is empty, so no bird alerts are being sent.');
	await card.getByRole('button', { name: 'Add a bird' }).first().click();
	await chooseJay(page);
	await expect(listed.getByRole('link', { name: 'Blue Jay' })).toBeVisible();
	await fitsAndReads(page, 'with a bird on each list');

	// Taken off both, and back to every bird.
	await card.getByRole('button', { name: 'Remove the Blue Jay from “Birds you get alerts for”' }).click();
	await expect(listed).toHaveCount(0);
	await card.getByRole('button', { name: 'Remove the Blue Jay from “Never send alerts about”' }).click();
	await expect(card.getByRole('status')).toContainText('Alerts about the Blue Jay are back on');
	await every.check();
	await expect(card.getByRole('status')).toContainText('You’ll get alerts about all birds again.');
	await expect(card).toContainText('No birds on this list.');
	expect((await get(page, '/api/v2/settings')).alerts.birds).toBe('all');
	expect((await get(page, `/api/v2/species/${jay.species_id}`)).prefs.alerts).toBe('unusual');
});

/** The four choices of where alerts go, whether or not the station has a place already. */
async function choices(page: Page) {
	await page.goto('/station/settings/notifications');
	await settled(page);
	const another = page.getByRole('button', { name: 'Add another' });
	if (await another.count()) await another.click();
	return page.getByRole('region', { name: /^(Where should alerts go|Add another|Alerts|Something else|Where alerts go|Your phone is connected)/ });
}

/**
 * A station with nowhere for alerts to go yet, played by the test: what is added is kept here, and
 * nothing is sent to anyone (an email's test would really go out).
 */
async function played(page: Page, how: { devices?: () => number; photos?: boolean } = {}) {
	const items: Record<string, any>[] = [];
	const asked: Record<string, any>[] = [];
	const changed: Record<string, any>[] = [];
	const refuse: string[] = [];
	await page.route('**/api/v2/notify/targets**', async (route) => {
		const request = route.request();
		const id = Number(request.url().match(/targets\/(\d+)/)?.[1]);
		if (request.url().endsWith('/test')) return route.fulfill({ json: { ok: true, message: 'Sent.' } });
		if (request.method() === 'GET') {
			const real = await (await route.fetch()).json();
			return route.fulfill({ json: { ...real, items, devices: how.devices?.() ?? 0, photos: how.photos ?? real.photos } });
		}
		if (request.method() === 'DELETE') {
			items.splice(items.findIndex((t) => t.id === id), 1);
			return route.fulfill({ json: { removed: true } });
		}
		const body = request.postDataJSON();
		if (request.method() === 'PATCH') {
			const { config, ...rest } = body;
			const target = items.find((t) => t.id === id)!;
			Object.assign(target, rest, { config: { ...target.config, ...config } });
			changed.push({ id, ...body });
			return route.fulfill({ json: { target } });
		}
		asked.push(body);
		if (refuse.length) return route.fulfill({ status: 422, json: { detail: refuse.pop() } });
		const target = { level: 'unusual', ...body, id: 9001 + items.length, enabled: true, failures: 0, last_error: null, paused_until_utc_ms: null, last_sent_utc_ms: Date.now(), secret: undefined };
		items.push(target);
		return route.fulfill({ json: { target } });
	});
	return { items, asked, changed, refuse };
}

const PIXEL = 'Mozilla/5.0 (Linux; Android 16; Pixel 9) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Mobile Safari/537.36';

test('Settings → Notifications: a phone, with a code to point its camera at', async ({ page, isMobile }) => {
	// (The phone these tests run on is a small touch screen, but its browser says it is a computer's.)
	if (isMobile) await page.addInitScript((agent) => Object.defineProperty(navigator, 'userAgent', { get: () => agent }), PIXEL);
	const station = await played(page);
	// The phone's side of it, played: the station says how far each code has come.
	const codes: string[] = [];
	const is: Record<string, any> = { state: 'waiting', message: null, target_id: null };
	await page.route('**/api/v2/notify/phone', (route) => {
		codes.push(`${'abcdefghijkmnpq'}${codes.length + 2}`);
		is.state = 'waiting';
		return route.fulfill({ json: { code: codes.at(-1), key: 'B'.repeat(87), home: 'http://192.168.1.20:8390' } });
	});
	await page.route('**/api/v2/notify/phone/*', (route) => {
		expect(route.request().url()).toContain(`/${codes.at(-1)}`);
		return route.fulfill({ json: is });
	});
	const connected = (name: string) => {
		station.items.push({ id: 9001 + station.items.length, kind: 'phone', name, level: 'unusual', enabled: true, config: {}, failures: 0, last_error: null, paused_until_utc_ms: null, last_sent_utc_ms: Date.now() });
		Object.assign(is, { state: 'done', message: null, target_id: station.items.at(-1)!.id });
	};

	const card = await choices(page);
	const setUp = card.getByRole('button', { name: /^Set up: (My|This) phone/ });
	const another = page.getByRole('button', { name: /^Add another: (My phone|Phones)/ });
	const title = card.getByRole('heading', { level: 2 });
	await expect(card.getByRole('heading', { level: 2 })).toHaveText('Where should alerts go?');
	await expect(card.getByRole('heading', { level: 3 })).toHaveText([...(isMobile ? ['This phone'] : ['This computer', 'My phone']), 'Email', 'Something else']);
	await fitsAndReads(page, 'with nothing set up');
	await setUp.click();
	await expect(card.getByRole('heading', { level: 2 })).toHaveText('Alerts on your phone');
	await expect(card.getByRole('heading', { level: 2 })).toBeFocused(); // read out where the page has moved on to
	if (isMobile) {
		// On the phone itself there is nothing to point a camera at: the steps are a press away. (This
		// station is at an address only its own computer has, so the phone is told the one at home.)
		await expect(card.getByRole('link', { name: /Open the steps/ })).toHaveAttribute('href', `https://zach7036.github.io/wrennie/phone.html#${codes[0]}.${'B'.repeat(87)}.http://192.168.1.20:8390`);
		await expect(card.getByRole('img', { name: /camera/ })).toHaveCount(0);
	} else {
		await expect(card.getByRole('img', { name: /camera/ })).toBeVisible();
		await expect(card.getByRole('status')).toHaveText('It shows when your phone is connected.');
	}
	await fitsAndReads(page, 'with the phone’s steps open');

	// It says how it goes, by itself: a phone that couldn't be reached, and a code that has run out.
	Object.assign(is, { state: 'failed', message: 'Google’s alert service couldn’t be reached.' });
	await expect(card.getByRole('status')).toHaveText('Google’s alert service couldn’t be reached. You can try again on your phone.');
	is.state = 'trying';
	await expect(card.getByRole('status')).toHaveText('Your phone answered. Sending it a test…');
	is.state = 'gone';
	await expect(card.getByRole('status')).toHaveText('This code can’t be used any more.');
	await card.getByRole('button', { name: 'Get a new one' }).click();
	await expect(card.getByRole('status')).toContainText('when your phone is connected');
	expect(codes).toHaveLength(2);

	// Once it is connected the card says so and stays, with another test at hand, until it is put away.
	connected('My iPhone');
	const row = card.locator('li.target');
	await expect(title).toHaveText('Your phone is connected');
	await expect(title).toBeFocused();
	await expect(card).toContainText('Alerts now come to My iPhone.');
	await expect(card.getByRole('img', { name: /camera/ })).toHaveCount(0);
	await fitsAndReads(page, 'with a phone just connected');
	await card.getByRole('button', { name: 'Send another test' }).click();
	await expect(card.getByRole('status')).toHaveText('Sent.');
	await card.getByRole('button', { name: 'Done' }).click();

	// It is a place now, with choices of its own under it; the choice says which phone there is.
	await expect(title).toHaveText('Where alerts go');
	await expect(row).toContainText('My iPhone');
	await expect(page.getByRole('radiogroup', { name: 'How much to tell My iPhone' })).toBeVisible();
	await expect(page.getByLabel(/photo along/)).toHaveCount(0); // (a phone's alert is words)
	await fitsAndReads(page, 'with a phone set up');
	await card.getByRole('button', { name: 'Add another' }).click();
	await expect(setUp).toHaveCount(0);
	await expect(card.locator('.tile', { has: another })).toContainText('My iPhone');
	await fitsAndReads(page, 'with a phone among the choices');
	await another.click();
	await expect(card.getByRole('status')).toContainText('when your phone is connected');
	expect(codes).toHaveLength(3);
	// Whoever goes back while the phone is busy finds it there all the same.
	await card.getByRole('button', { name: 'All choices' }).click();
	connected('My iPhone 2');
	await expect(card.locator('.tile', { has: another })).toContainText('2 phones', { timeout: 12_000 });
	await card.getByRole('button', { name: 'Where alerts go' }).click();
	await expect(row).toHaveCount(2);
	await expect(row.last().getByRole('status')).toContainText('A test alert should show on your phone within a few seconds.');
	// With two of them, the settings are for both until one is chosen.
	await expect(page.getByRole('group', { name: 'Apply these settings to' }).getByRole('button', { pressed: true })).toHaveText('All devices');
	await row.first().getByRole('button', { name: 'Remove' }).click();
	await row.first().getByRole('button', { name: 'Remove' }).click();
	await expect(row).toHaveCount(1);
	expect(station.asked).toHaveLength(0); // (the phone gave its own answer: this page never had it)
});

test('Settings → Notifications: settings for all devices at once, and for one of them', async ({ page, isMobile }) => {
	const station = await played(page, { photos: true });
	const place = (id: number, kind: string, name: string) => ({ id, kind, name, level: 'unusual', enabled: true, daily_summary: false, weekly_report: false, quiet_from: null, quiet_to: null, config: {}, failures: 0, last_error: null, paused_until_utc_ms: null, last_sent_utc_ms: null, set_up: true });
	station.items.push(place(9001, 'phone', 'My iPhone'), place(9002, 'phone', 'My iPad'), place(9003, 'email', 'ann@gmail.com'));
	const every = (field: string) => () => station.items.map((t) => t[field]);
	const each = (field: string) => () => station.items.map((t) => t.config[field]);
	await page.goto('/station/settings/notifications');
	await settled(page);

	// All of them, to begin with: said on a card of its own, as plain to see as the list above it.
	const card = page.getByRole('region', { name: 'Apply these settings to' });
	const device = (name: string) => card.getByRole('button', { name, exact: true });
	await expect(card.getByRole('button')).toHaveText(['All devices', 'My iPhone', 'My iPad', 'ann@gmail.com']);
	await expect(device('All devices')).toHaveAttribute('aria-pressed', 'true');
	await expect(card).toContainText('Changes below apply to all three. To give one device its own settings, choose it here.');
	await card.evaluate((el) => el.scrollIntoView({ block: 'center' }));
	const box = (await card.boundingBox())!;
	expect(box.y >= 0 && box.y + box.height <= page.viewportSize()!.height, 'the card is in sight as a whole').toBe(true);
	await fitsAndReads(page, 'with settings for all devices');

	// A setting made there is made for each.
	const tells = page.getByRole('radiogroup', { name: 'How much to tell you' });
	await expect(tells.getByRole('radio', { name: /^Only what is news/ })).toBeChecked();
	await tells.getByRole('radio', { name: /^Every visit/ }).check();
	await expect.poll(every('level')).toEqual(['everything', 'everything', 'everything']);
	const often = page.getByRole('region', { name: 'How often · All devices' });
	const gap = often.getByLabel(/Time between alerts about the same bird/);
	await gap.selectOption('60');
	await expect.poll(each('gap_minutes')).toEqual([60, 60, 60]);

	// One device's own: only that one changes.
	await device('My iPad').click();
	await expect(device('My iPad')).toHaveAttribute('aria-pressed', 'true');
	await expect(device('All devices')).toHaveAttribute('aria-pressed', 'false');
	await expect(card).toContainText('Changes below apply only to My iPad. “Which birds” is the same for every device.');
	await page.getByRole('radiogroup', { name: 'How much to tell My iPad' }).getByRole('radio', { name: /^No birds/ }).check();
	const its = page.getByRole('region', { name: 'How often · My iPad' });
	await its.getByLabel(/Time between alerts about the same bird/).selectOption('120');
	await its.getByRole('checkbox', { name: 'Quiet hours' }).check();
	await its.getByLabel('Quiet from').fill('21:00');
	await expect.poll(every('quiet_from')).toEqual([null, '21:00', null]);
	await its.getByLabel(/A weekly report/).check();
	await expect.poll(every('weekly_report')).toEqual([false, true, false]);
	await settled(page); // (the page has its answer too, before the settings of all devices are drawn)
	expect(every('level')()).toEqual(['everything', 'reports', 'everything']);
	expect(each('gap_minutes')()).toEqual([60, 120, 60]);

	// Back to all of them: what isn't the same everywhere is said so, and nothing is changed by looking.
	const before = station.changed.length;
	await device('All devices').click();
	await expect(tells.getByRole('radio', { checked: true })).toHaveCount(0);
	await expect(page.locator('#tell')).toContainText('Different on each device. Choose one to use it for all of them.');
	await expect(gap.locator('option:checked')).toHaveText('Different on each device');
	const quiet = often.getByRole('checkbox', { name: 'Quiet hours' });
	const weekly = often.getByLabel(/A weekly report/);
	for (const halfway of [quiet, weekly]) expect(await halfway.evaluate((el: HTMLInputElement) => el.indeterminate)).toBe(true);
	await expect(often).toContainText(/Different on each device\. Turn this on to use 9:00 PM to 6:30 AM for all of them\./);
	await expect(often.getByLabel(/A summary of the day/)).not.toBeChecked();
	await fitsAndReads(page, 'with devices that differ');
	expect(station.changed).toHaveLength(before);

	// Chosen there, it is the same everywhere again.
	await quiet.click();
	await expect.poll(every('quiet_from')).toEqual(['21:00', '21:00', '21:00']);
	await expect(often.getByLabel('Quiet until')).toHaveValue('06:30');
	await weekly.click();
	await expect.poll(every('weekly_report')).toEqual([true, true, true]);
	await gap.selectOption('30');
	await expect.poll(each('gap_minutes')).toEqual([30, 30, 30]);
	await tells.getByRole('radio', { name: /^Only what is news/ }).check();
	await expect.poll(every('level')).toEqual(['unusual', 'unusual', 'unusual']);
	await expect(page.getByText('Different on each device')).toHaveCount(0);

	// One that can't be changed is said, and each control shows what was kept: here, not the same everywhere.
	const refused = '**/api/v2/notify/targets/9002';
	await page.route(refused, (route) => route.fulfill({ status: 500, json: { detail: 'It couldn’t be saved.' } }));
	await weekly.click();
	await expect(page.getByText('It couldn’t be saved.')).toBeVisible();
	await expect.poll(() => weekly.evaluate((el: HTMLInputElement) => [el.checked, el.indeterminate])).toEqual([false, true]);
	await gap.selectOption('5');
	await expect(gap.locator('option:checked')).toHaveText('Different on each device');
	await page.unroute(refused);
	await gap.selectOption('30');
	await weekly.click();
	await expect.poll(every('weekly_report')).toEqual([true, true, true]);
	await expect(page.getByText('Different on each device')).toHaveCount(0);

	// The bird's photo goes only where one can; the wording goes to all.
	const says = page.getByRole('region', { name: 'What an alert says · All devices' });
	await says.getByLabel(/Include a photo of the bird/).check();
	await expect.poll(each('photo')).toEqual([undefined, undefined, true]);
	await says.getByRole('button', { name: 'Change the wording' }).click();
	await says.getByLabel('Title', { exact: true }).fill('Heard: {bird}');
	await says.getByRole('button', { name: 'Save' }).click();
	await expect(says.locator('.more')).toContainText('Your own wording');
	expect(each('title')()).toEqual(['Heard: {bird}', 'Heard: {bird}', 'Heard: {bird}']);
	station.items[0].config.title = '';
	await page.reload();
	await expect(says.locator('.more')).toContainText('Different on each device');
	await expect(says.locator('.more')).toContainText('If you change the wording here, all of them use the new one.');
	await expect(page.locator('.phone')).toBeVisible();
	await expect(page.getByText(/How an alert will look on My iPhone, with/)).toBeVisible();
	if (!isMobile) await expect(says.getByLabel('Title', { exact: true })).toHaveCount(0);

	// With one place left there is nothing to choose between.
	station.items.splice(1);
	await page.reload();
	await expect(page.getByRole('radiogroup', { name: 'How much to tell My iPhone' })).toBeVisible();
	await expect(card).toHaveCount(0);
	await expect(page.getByRole('region', { name: 'How often', exact: true })).toBeVisible();
});

test('Settings → Notifications: a switch shows what is kept, also when another device is chosen before the answer', async ({ page }) => {
	const station = await played(page);
	const place = (id: number, name: string) => ({ id, kind: 'phone', name, level: 'unusual', enabled: true, daily_summary: false, weekly_report: false, quiet_from: null, quiet_to: null, config: {}, failures: 0, last_error: null, paused_until_utc_ms: null, last_sent_utc_ms: null, set_up: true });
	station.items.push(place(9001, 'My iPhone'), place(9002, 'My iPad'));
	let answer = () => {};
	let asked = 0;
	await page.route('**/api/v2/notify/targets/9002', async (route) => {
		asked += 1;
		await new Promise<void>((go) => (answer = go));
		await route.fallback();
	});
	await page.goto('/station/settings/notifications');
	await settled(page);
	const device = (name: string) => page.getByRole('group', { name: 'Apply these settings to' }).getByRole('button', { name, exact: true });
	const weekly = page.getByRole('region', { name: /^How often/ }).getByLabel(/A weekly report/);
	const shows = () => weekly.evaluate((el: HTMLInputElement) => [el.checked, el.indeterminate]);

	// Turned on for one, and "All devices" chosen while the station is still saving it.
	await device('My iPad').click();
	await weekly.click();
	await expect.poll(() => asked).toBe(1);
	await device('All devices').click();
	await expect.poll(shows, 'nothing is kept yet').toEqual([false, false]);
	answer();
	await expect.poll(shows, 'on for one of the two').toEqual([false, true]);
	expect(station.items.map((t) => t.weekly_report)).toEqual([false, true]);

	// So the next press does what it looks like: on for both.
	await page.unroute('**/api/v2/notify/targets/9002');
	await weekly.click();
	await expect.poll(() => station.items.map((t) => t.weekly_report)).toEqual([true, true]);
	await expect.poll(shows).toEqual([true, false]);
});

test('A phone’s last step: the station’s own page takes its answer, with nobody signed in', async ({ page }) => {
	await page.context().clearCookies();
	const told = { name: 'iPhone', endpoint: 'https://web.push.apple.com/abc', p256dh: 'p'.repeat(87), auth: 'a'.repeat(22) };
	const at = (code: string, answer: string) => `/phone#${code}.${answer}`;
	const whole = Buffer.from(JSON.stringify(told)).toString('base64url');
	const title = page.getByRole('heading', { level: 1 });
	const got: unknown[] = [];
	const refuse: [number, string][] = [[422, 'Apple’s alert service couldn’t be reached.']];
	await page.route('**/api/v2/notify/phone/*', (route) => {
		got.push(route.request().postDataJSON());
		const no = refuse.pop();
		return route.fulfill(no ? { status: no[0], json: { detail: no[1] } } : { json: { station: 'Maple Lane' } });
	});

	await page.goto(at('abcdefghijkmnpq2', whole));
	await expect(title).toHaveText('Not connected yet.');
	await expect(page.getByRole('alert')).toHaveText('Apple’s alert service couldn’t be reached.');
	await fitsAndReads(page, 'with a phone that isn’t connected');
	await page.getByRole('button', { name: 'Try again' }).click();
	await expect(title).toHaveText('Alerts are on.');
	expect(got).toEqual(Array(2).fill({ name: 'iPhone', push: { endpoint: told.endpoint, p256dh: told.p256dh, auth: told.auth } }));
	await fitsAndReads(page, 'with a phone connected');

	// The station itself turns away a code it never gave out; an answer cut short on its way isn't sent.
	await page.unroute('**/api/v2/notify/phone/*');
	await page.goto('about:blank');
	await page.goto(at('abcdefghijkmnpq3', whole));
	await expect(page.getByRole('alert')).toHaveText('This code no longer works. Get a new one in Wrennie.');
	await expect(page.getByRole('button', { name: 'Try again' })).toHaveCount(0);
	await page.goto('about:blank');
	await page.goto(at('abcdefghijkmnpq3', whole.slice(0, 60)));
	await expect(title).toHaveText('Alerts on your phone');
	await expect(page.locator('main')).toContainText('Start in Wrennie, under Settings → Notifications → My phone.');
	csrf = (await (await page.request.post('/api/v2/auth/login', { data: DEMO })).json()).csrf; // (for the tidying up after it)
});

test('Settings → Notifications: email, from a Gmail account', async ({ page }) => {
	const station = await played(page);
	const card = await choices(page);
	await expect(card.locator('.tile', { hasText: 'Email' })).toContainText('You need a Gmail account for this.');
	await card.getByRole('button', { name: 'Set up: Email' }).click();
	const address = card.getByLabel('Your Gmail address');
	const password = card.getByLabel('The app password');
	const save = card.getByRole('button', { name: 'Save and send a test' });
	await expect(card.getByRole('link', { name: 'Open Google' })).toHaveAttribute('href', 'https://myaccount.google.com/apppasswords');
	await expect(save).toBeDisabled();
	await password.fill(' abcd efgh ijkl mnop ');

	// Any other address is told what to do, before anything is sent.
	await address.fill('ann@yahoo.com');
	await expect(card.getByRole('status')).toContainText('Alerts can only be sent from a Gmail address.');
	await expect(save).toBeDisabled();
	await address.fill('ann@gmail.com');
	await expect(card.getByRole('status')).toHaveCount(0);
	await fitsAndReads(page, 'with the steps for Gmail open');

	// What the mail server says is wrong is said here, with everything still filled in.
	station.refuse.push('Gmail didn’t accept the password. It takes an app password, not the one you sign in with.');
	await save.click();
	await expect(card.getByRole('alert')).toContainText('Gmail didn’t accept the password');
	await save.click();
	await expect(card.locator('li.target')).toContainText('ann@gmail.com');
	await expect(card.getByRole('status')).toContainText('look in Spam');
	expect(station.asked[1]).toMatchObject({
		kind: 'email',
		name: 'ann@gmail.com',
		test: true,
		config: { address: 'ann@gmail.com', to: 'ann@gmail.com', host: 'smtp.gmail.com', port: 465 },
		secret: { password: 'abcdefghijklmnop' }
	});

	// They can go to any address. The choice says which there is already.
	await card.getByRole('button', { name: 'Add another' }).click();
	await expect(card.locator('.tile', { hasText: 'Email' })).toContainText(station.items[0].name);
	await card.getByRole('button', { name: 'Add another: Email' }).click();
	await address.fill('ann@gmail.com');
	await password.fill('abcd-efgh-ijkl-mnop');
	await card.getByRole('button', { name: 'Send to a different address' }).click();
	await expect(save).toBeDisabled();
	await card.getByLabel('Send the alerts to').fill('bob@yahoo.com');
	await fitsAndReads(page, 'with another address to send to');
	await save.click();
	await expect(card.locator('li.target')).toHaveCount(2);
	expect(station.asked[2]).toMatchObject({ name: 'bob@yahoo.com', config: { address: 'ann@gmail.com', to: 'bob@yahoo.com' } });
});

/** The station's side of pop-ups, played. Returns what it was asked to save. */
async function popStation(page: Page) {
	let on = false;
	const station = await played(page, { devices: () => (on ? 1 : 0) });
	const saved: Record<string, any>[] = [];
	await page.route('**/api/v2/push', (route) => route.fulfill({ json: { available: true, public_key: 'B'.repeat(87) } }));
	await page.route('**/api/v2/push/here', (route) => route.fulfill({ json: { on: on && route.request().postDataJSON().endpoint === saved.at(-1)?.endpoint } }));
	await page.route('**/api/v2/push/subscriptions', (route) => {
		saved.push(route.request().postDataJSON());
		on = true;
		station.items.push({ id: 8000, kind: 'push', name: 'Pop-ups', level: 'unusual', enabled: true, config: {}, failures: 0, last_error: null, paused_until_utc_ms: null, last_sent_utc_ms: null });
		return route.fulfill({ json: { target: station.items.at(-1) } });
	});
	await page.route('**/api/v2/push/unsubscribe', (route) => {
		on = false;
		return route.fulfill({ json: { removed: true } });
	});
	return saved;
}

test('Settings → Notifications: pop-ups over https, from a browser that asks and from Edge, which hides its question', async ({ page, isMobile }) => {
	test.skip(isMobile, 'a phone is set up another way');
	// A browser's part, played: `asks.answer` is what a press on its question (or on its bell) says.
	const browser = (edge: boolean) =>
		page.addInitScript((edge) => {
			const asks = ((window as any).asks = { count: 0, permission: 'default', done: (_: string) => {}, answer: (a: string) => ((asks.permission = a === 'closed' ? 'default' : a), asks.done(asks.permission)) });
			const kind = edge ? ' Edg/157.0.0.0' : '';
			Object.defineProperty(navigator, 'userAgent', { configurable: true, value: `Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/157.0.0.0 Safari/537.36${kind}` });
			(window as any).Notification = {
				get permission() {
					return asks.permission;
				},
				// (Edge says at once that nobody answered, and leaves its bell in the address bar.)
				requestPermission: () => (asks.count++, edge ? Promise.resolve('default') : new Promise((done) => (asks.done = done)))
			};
			let sub: any = null;
			const made = { endpoint: 'https://push.example.com/here', toJSON: () => ({ endpoint: 'https://push.example.com/here', keys: { p256dh: 'p', auth: 'a' } }), unsubscribe: async () => (sub = null) };
			const registration = { pushManager: { getSubscription: async () => sub, subscribe: async () => (sub = made) } };
			Object.defineProperty(navigator, 'serviceWorker', { configurable: true, value: { ready: Promise.resolve(registration), register: async () => registration, getRegistration: async () => registration, getRegistrations: async () => [registration], addEventListener: () => {}, removeEventListener: () => {}, controller: null } });
		}, edge);
	const answer = (said: string) => page.evaluate((said) => (window as any).asks.answer(said), said);
	const asked = () => page.evaluate(() => (window as any).asks.count as number);

	await browser(false);
	const saved = await popStation(page);
	const card = await choices(page);
	const tile = card.locator('.tile', { hasText: 'This computer' });
	const turnOn = tile.getByRole('button');
	await turnOn.click();
	await expect(tile).toContainText('Your browser asks if that’s OK.');
	await answer('closed');
	await expect(tile).toContainText('Your browser needs an answer first.');
	await turnOn.click();
	await answer('denied');
	await expect(tile).toContainText('This browser blocks them.');
	expect(saved).toHaveLength(0);

	// Edge: it says where to press, asks no second time (that would take the bell away), and goes on by itself.
	await browser(true);
	await page.reload();
	await settled(page);
	await turnOn.click();
	await expect(tile).toContainText('Press the crossed-out bell at the start of Edge’s address bar, then press Allow.');
	await fitsAndReads(page, 'with Edge’s bell pointed at');
	expect(await asked()).toBe(1);
	await answer('granted');
	await expect(card.locator('li.target')).toContainText('This computer');
	expect(saved).toEqual([{ endpoint: 'https://push.example.com/here', keys: { p256dh: 'p', auth: 'a' } }]);
});

test('Settings → Notifications: pop-ups on a computer, for a station without https', async ({ page, isMobile }) => {
	test.skip(isMobile, 'a phone is set up another way');
	// The browser is made to say what it would at a station's plain http address, and the small window
	// of Wrennie's website is played by a frame that answers as it does.
	await page.addInitScript(() => {
		Object.defineProperty(window, 'isSecureContext', { value: false });
		window.open = ((address: string) => {
			const frame = document.body.appendChild(document.createElement('iframe'));
			(window as any).small = { address, frame, told: [] as unknown[] };
			frame.contentWindow!.postMessage = ((data: unknown) => (window as any).small.told.push(data)) as any;
			return frame.contentWindow;
		}) as any;
	});
	const answer = (origin: string, endpoint: string) =>
		page.evaluate(
			([from, address]) =>
				window.dispatchEvent(new MessageEvent('message', { origin: from, source: (window as any).small.frame.contentWindow, data: { wrennie: 'subscription', subscription: { endpoint: address, keys: { p256dh: 'p', auth: 'a' } } } })),
			[origin, endpoint]
		);
	const saved = await popStation(page);

	const card = await choices(page);
	const tile = card.locator('.tile', { hasText: 'This computer' });
	const turnOn = tile.getByRole('button');
	await turnOn.click();
	await expect(tile).toContainText('Answer in the window that opened.');
	const asked = await page.evaluate(() => (window as any).small.address as string);
	expect(asked).toBe(`https://zach7036.github.io/wrennie/alerts.html#station=${encodeURIComponent(new URL(page.url()).origin)}&key=${'B'.repeat(87)}`);

	// Closed without an answer, it can be asked again. Another site's word for it isn't taken.
	await answer('https://example.com', 'https://push.example.com/other');
	expect(saved).toHaveLength(0);
	await page.evaluate(() => (window as any).small.frame.remove());
	await expect(tile).toContainText('The window was closed before alerts were turned on.');
	await turnOn.click();
	await answer('https://zach7036.github.io', 'https://push.example.com/mine');

	const row = card.locator('li.target');
	await expect(row).toContainText('This computer');
	await expect(card.getByRole('status')).toContainText('Alerts will come to this computer');
	expect(saved).toEqual([{ endpoint: 'https://push.example.com/mine', keys: { p256dh: 'p', auth: 'a' } }]);
	expect(await page.evaluate(() => (window as any).small.told)).toEqual([{ wrennie: 'saved' }]); // so the window can say so, and close
	await expect(page.getByRole('radiogroup', { name: 'How much to tell this computer' })).toBeVisible();
	await page.evaluate(() => (window as any).small.frame.remove());
	await fitsAndReads(page, 'with this computer turned on');

	// It is known again when the page is opened again, and Remove takes off this computer alone.
	await page.reload();
	await settled(page);
	await expect(row).toContainText('This computer');
	await row.getByRole('button', { name: 'Remove' }).click();
	await expect(row).toContainText('Remove this computer?');
	await row.getByRole('button', { name: 'Remove' }).click();
	await expect(card.getByRole('heading', { level: 2 })).toHaveText('Where should alerts go?');
	await expect(turnOn).toHaveText('Turn on');
});

test('Settings → Notifications: an uptime monitor', async ({ page }) => {
	const card = await choices(page);
	await card.getByRole('button', { name: /^See the list/ }).click();
	await expect(card.locator('.kind')).toHaveCount(5);
	await fitsAndReads(page, 'with the other kinds listed');
	await card.getByRole('button', { name: /^Uptime monitor/ }).click();
	const form = page.locator('form.add-form');
	await form.getByLabel('Name', { exact: true }).fill('Test monitor');
	await form.getByLabel(/The monitor’s address/).fill(`${NOWHERE}/push`);
	await form.getByLabel(/Contact it every/).selectOption('10');
	await expect(form).not.toContainText('only what is news'); // a monitor hears that the station listens, not about birds
	await form.getByRole('button', { name: 'Add' }).click();

	const row = page.locator('li.target', { hasText: 'Test monitor' });
	await expect(row).toContainText('Uptime monitor · Nothing sent yet');
	const every = row.getByLabel(/Contact the monitor every/);
	await expect(every).toHaveValue('10');
	await expect(page.getByRole('radiogroup', { name: 'How much to tell Test monitor' })).toHaveCount(0); // nor is it asked how much to hear
	await expect(page.locator('body')).not.toContainText(`${NOWHERE}/push`); // its address is kept, not shown
	const mine = async () => (await targets(page)).find((t) => t.name === 'Test monitor');
	expect((await mine())!.config).toEqual({ every_minutes: 10 });

	await every.selectOption('15');
	await expect.poll(async () => (await mine())!.config.every_minutes).toBe(15);
	await fitsAndReads(page, 'with an uptime monitor');

	await row.getByRole('button', { name: 'Remove' }).click();
	await expect(row).toContainText('Remove Test monitor?');
	await row.getByRole('button', { name: 'Remove' }).click();
	await expect(row).toHaveCount(0);
	expect(await mine()).toBeUndefined();
});

test('Settings → Station: its web address, and sensors of its own', async ({ page }) => {
	await page.goto('/station/settings/station');
	await settled(page);

	// With its web address, an alert about a bird links to the bird's recording.
	const address = page.getByLabel(/Web address/);
	await expect(address).toHaveValue('');
	await address.fill('wrennie.test');
	await page.getByRole('button', { name: 'Save changes' }).click();
	await expect(page.locator('.form-error').first()).toContainText('should start with http:// or https://');
	await address.fill('http://wrennie.test:8390/');
	await page.getByRole('button', { name: 'Save changes' }).click();
	await expect(page.locator('.bar .status')).toContainText('Saved');
	expect((await get(page, '/api/v2/settings')).web_address).toBe('http://wrennie.test:8390');
	const shown = await post(page, '/api/v2/notify/preview', { body: '{link}' });
	expect(shown.link).toBe(true);
	expect(shown.one.body).toMatch(/^http:\/\/wrennie\.test:8390\/\S+$/);

	// The station's own sensors stay folded away until someone wants them.
	const sensors = page.locator('#sensors');
	await expect(sensors.getByRole('heading', { name: 'Your own sensors' })).toBeVisible();
	await expect(sensors.getByLabel(/Home Assistant’s address/)).toHaveCount(0);
	await sensors.getByRole('button', { name: 'Set them up' }).click();
	const read = sensors.getByRole('button', { name: 'Read them now' });
	await expect(read).toBeDisabled();
	await sensors.getByLabel(/Home Assistant’s address/).fill(NOWHERE);
	await sensors.getByLabel(/A thermometer/).fill('sensor.garden_temperature');

	// Reading them now says what is wrong in plain words, and keeps nothing.
	await read.click();
	await expect(sensors.getByRole('status')).toContainText('Home Assistant needs a token');
	await sensors.getByLabel(/Access token/).fill('not-a-real-token');
	await read.click();
	await expect(sensors.getByRole('status')).toContainText(/Home Assistant (refused the connection|couldn’t be reached|didn’t answer in time)/);
	await expect(sensors.getByRole('status')).not.toContainText('not-a-real-token');
	expect((await get(page, '/api/v2/settings')).home_assistant).toMatchObject({ url: '', temperature: '', token_set: false });
	await fitsAndReads(page, 'with the sensors open');

	// An entity that isn't one is refused where it was typed; undoing puts the page back.
	await sensors.getByLabel(/A thermometer/).fill('garden temperature');
	await page.getByRole('button', { name: 'Save changes' }).click();
	await expect(sensors.locator('.form-error')).toContainText('An entity looks like sensor.garden_temperature');
	await page.getByRole('button', { name: 'Undo changes' }).click();
	await expect(sensors.getByLabel(/Home Assistant’s address/)).toHaveCount(0);
	await expect(address).toHaveValue('http://wrennie.test:8390');

	// A share link starts with the station's web address too, wherever it was made from.
	await page.goto('/station/settings/people');
	await settled(page);
	const links = page.getByRole('region', { name: 'Share links' });
	await links.getByLabel('What it’s for').fill('Test link');
	await links.getByRole('button', { name: 'Make a link' }).click();
	await expect(page.locator('.made code')).toHaveText(/^http:\/\/wrennie\.test:8390\/\S+$/);
	await expect(page.locator('.made')).not.toContainText('only this device can open');
});

test('The weather record is on as a station comes: chosen on the step after its place, and waiting for one', async ({ page }) => {
	// A station as it comes keeps the record. The demo's weather is made up, so its own switch is off:
	// the station's settings are stood in for here, and nothing a press saves reaches the station
	// (which would then ask for the real weather of a made-up place).
	const real = await get(page, '/api/v2/settings');
	let now: Record<string, any> = { ...real, weather: true };
	const saved: Record<string, any>[] = [];
	await page.route('**/api/v2/settings', async (route) => {
		const request = route.request();
		if (request.method() !== 'PUT') return route.fulfill({ json: now });
		saved.push(request.postDataJSON().settings);
		now = { ...now, ...request.postDataJSON().settings, revision: now.revision + 1, applied_revision: now.revision + 1 };
		return route.fulfill({ json: { settings: now, effects: [] } });
	});
	const waits = page.getByText('This starts once you set the station’s location above.');

	// Setting up: the place is given on one step, and what it is used for is chosen on the next. The
	// step with the place has no switch of its own (it is asked once), only what a place is for.
	await page.goto('/setup/station');
	await settled(page);
	const weather = page.getByRole('checkbox', { name: /Keep a record of the weather here/ });
	await expect(weather).toHaveCount(0);
	const latitude = page.getByLabel('Latitude');
	const where = await latitude.inputValue();
	await latitude.fill('');
	await expect(page.getByRole('main')).toContainText('You can set the location later');
	await latitude.fill(where);
	await expect(page.getByRole('main')).not.toContainText('You can set the location later');
	await fitsAndReads(page, 'on the first step of setting up');
	await page.getByRole('button', { name: 'Next' }).click();
	await expect(page).toHaveURL(/[/]setup[/]choices$/);
	expect(saved).toHaveLength(1);
	expect(saved[0].location.latitude).toBe(Number(where));
	// The switch is there, switched on, and says what is sent and why.
	await settled(page);
	await expect(weather).toBeChecked();
	await expect(page.getByRole('main')).toContainText('Hourly, from Open-Meteo, for Insights. Only your approximate location is sent.');
	// Left as it is, going on saves nothing more.
	await page.getByRole('button', { name: 'Next' }).click();
	await expect(page).toHaveURL(/[/]setup[/]listening$/);
	expect(saved).toHaveLength(1);
	// Switched off there, it is saved off.
	await page.goto('/setup/choices');
	await settled(page);
	await weather.uncheck();
	await page.getByRole('button', { name: 'Next' }).click();
	await expect(page).toHaveURL(/[/]setup[/]listening$/);
	expect(saved).toHaveLength(2);
	expect(saved[1].weather).toBe(false);
	// Without a place there is nothing to ask about yet: the switch says that it waits for one.
	const placed = now.location;
	now = { ...now, weather: true, location: { ...placed, latitude: null, longitude: null } };
	await page.goto('/setup/choices');
	await settled(page);
	await expect(weather).toBeChecked();
	await expect(page.getByRole('main')).toContainText('This starts once you set the station’s location.');
	await expect(page.getByRole('main')).not.toContainText('Open-Meteo');
	now = { ...now, location: placed };
	// The step with BirdNET no longer asks about photos, or the weather, a second time.
	await page.goto('/setup/birdnet');
	await settled(page);
	await expect(page.getByRole('heading', { level: 1, name: 'BirdNET' })).toBeVisible();
	await expect(page.getByRole('checkbox', { name: /Show a photo of each bird/ })).toHaveCount(0);
	await expect(page.getByRole('checkbox', { name: /Keep a record of the weather/ })).toHaveCount(0);

	// In Settings the switch works with or without a place. On without one, it says that it waits.
	now = { ...now, weather: true };
	await page.goto('/station/settings/station');
	await settled(page);
	const record = page.getByRole('checkbox', { name: /Keep a record of the weather here/ });
	await expect(record).toBeChecked();
	await expect(waits).toHaveCount(0);
	await expect(page.getByRole('main')).toContainText('Your exact location stays on the station');
	await page.getByLabel('Latitude').fill('');
	await expect(record).toBeEnabled();
	await expect(waits).toBeVisible();
	await fitsAndReads(page, 'on Settings → Station with the weather waiting for a place');
	await record.uncheck();
	await expect(waits).toHaveCount(0);
	await page.unroute('**/api/v2/settings');
});

test('a bird’s page: alerts only the first time it is ever heard, or only when it’s news', async ({ page }) => {
	const bird = (await get(page, '/api/v2/species')).items[0];
	const mode = async () => (await get(page, `/api/v2/species/${bird.species_id}`)).prefs.alerts ?? 'unusual';
	const before = await mode();
	await page.goto(`/birds/${bird.species_id}`);
	await settled(page);
	try {
		// (Its alerts are a line of the one box that says how the station treats the bird.)
		const alerts = page.getByRole('region', { name: 'At your station' }).getByLabel('Alerts');
		await alerts.selectOption('first_ever');
		await expect.poll(mode).toBe('first_ever');
		await alerts.selectOption({ label: 'Only when it’s news' });
		await expect.poll(mode).toBe('news');
		await expect(alerts.locator('option', { hasText: 'Like other birds' })).toHaveAttribute('value', 'unusual');
	} finally {
		await post(page, `/api/v2/species/${bird.species_id}/prefs`, { alerts: before });
	}
	expect(await mode()).toBe(before);
});
