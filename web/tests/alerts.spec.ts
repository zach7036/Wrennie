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

const get = async (page: Page, path: string) => (await page.request.get(path)).json();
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

/** The page shows one place's choices at a time: this one's, where alerts go to several. */
async function choosePlace(page: Page, name: string) {
	const pick = page.getByRole('group', { name: 'Choices for' }).getByRole('button', { name, exact: true });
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
	await expect(editor.locator('.places')).toContainText('Why you’re hearing about it');
	await expect(first).toContainText(/It is \S/);
	await expect(editor.getByRole('button', { name: /^\{confidence_percent\}/ })).toHaveCount(0); // the rarer ones wait
	await editor.getByRole('button', { name: /^\d+ more$/ }).click();
	await expect(editor.getByRole('button', { name: /^\{confidence_percent\}/ })).toBeVisible();

	// A name that isn't one is said so, under the wording and on saving.
	await message.fill('It is {reason} {comname}');
	await expect(editor.locator('.reads')).toContainText('{comname} isn’t something a message can say');
	await editor.getByRole('button', { name: 'Save' }).click();
	await expect(editor.getByRole('alert')).toContainText('{comname} isn’t something a message can say');
	await message.fill('It is {reason}. {link}');
	await expect(editor.locator('.reads')).toContainText('Links stay empty until the station knows its web address');
	await message.fill('It is {reason}.');

	// Several birds at once, in other words: a second alert on the phone.
	await editor.getByLabel('Word it differently when several birds come at once').check();
	await editor.getByLabel('Title for several').fill('{count} birds at {station}');
	await expect(phone.locator('.bubble').nth(1).locator('strong')).toHaveText(/^3 birds at \S/);
	await fitsAndReads(page, 'with the wording open');
	await editor.getByRole('button', { name: 'Save' }).click();

	// Saved, said in a line, and the phone goes on showing it as the station reads it.
	await expect(says.locator('.more')).toContainText('Its own wording');
	await expect(first.locator('strong')).toHaveText(`Heard: ${example}`);

	// How often, and new birds that wait for a yes: each a choice of its own on the page, saved as it is made.
	const gap = page.getByLabel(/The same bird again, at most every/);
	await gap.selectOption('60');
	const possible = page.getByLabel(/A new bird waiting for your yes/);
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
	await editor.getByLabel('Word it differently when several birds come at once').uncheck();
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
	const several = editor.getByLabel('Word it differently when several birds come at once');
	await expect(several).toBeVisible();
	await editor.getByLabel('A message for each bird, even when several come at once').check();
	await expect(several).toHaveCount(0); // nothing to word for several when each bird has its own
	await expect(page.getByRole('group', { name: 'How an alert will look' }).locator('.bubble')).toHaveCount(1);
	await fitsAndReads(page, 'with a message for each bird');
	await editor.getByRole('button', { name: 'Save' }).click();
	await expect(says.locator('.more')).toContainText('A message for each bird');
	expect((await targets(page)).find((t) => t.id === made.target.id)!.config.one_per_bird).toBe(true);
});

test('Settings → Notifications: the birds anyone hears about', async ({ page }) => {
	await page.goto('/station/settings/notifications');
	await settled(page);
	const card = page.locator('#alert-birds');
	const every = card.getByRole('radio', { name: /Every bird/ });
	const some = card.getByRole('radio', { name: /Only the birds on a list/ });
	await expect(every).toBeChecked();
	const never = card.getByRole('list', { name: 'Never tell anyone about' });
	const listed = card.getByRole('list', { name: 'The birds you hear about' });

	// A bird no one is told about: here, and on its own page.
	await card.getByRole('button', { name: 'Add a bird' }).click();
	await chooseJay(page);
	await expect(never.getByRole('link', { name: 'Blue Jay' })).toBeVisible();
	await expect(card.getByRole('status')).toContainText('No one will be told about the Blue Jay.');
	const jay = (await get(page, '/api/v2/notify/birds')).never.find((b: { sci_name: string }) => b.sci_name === JAY);
	expect((await get(page, `/api/v2/species/${jay.species_id}`)).prefs.alerts).toBe('never');

	// Only the birds on a list: said at once, and the station goes by it.
	await some.check();
	await expect(card.getByRole('status')).toContainText('alerts are only about the birds on the list');
	expect((await get(page, '/api/v2/settings')).alerts.birds).toBe('listed');
	await expect(card).toContainText('No bird is on the list yet, so no alerts about birds are sent.');
	await card.getByRole('button', { name: 'Add a bird' }).first().click();
	await chooseJay(page);
	await expect(listed.getByRole('link', { name: 'Blue Jay' })).toBeVisible();
	await fitsAndReads(page, 'with a bird on each list');

	// Taken off both, and back to every bird.
	await card.getByRole('button', { name: 'Take the Blue Jay off “The birds you hear about”' }).click();
	await expect(listed).toHaveCount(0);
	await card.getByRole('button', { name: 'Take the Blue Jay off “Never tell anyone about”' }).click();
	await expect(card.getByRole('status')).toContainText('The Blue Jay is told about again');
	await every.check();
	await expect(card.getByRole('status')).toContainText('alerts are about every bird again');
	await expect(card).toContainText('No bird is left out.');
	expect((await get(page, '/api/v2/settings')).alerts.birds).toBe('all');
	expect((await get(page, `/api/v2/species/${jay.species_id}`)).prefs.alerts).toBe('unusual');
});

test('Settings → Notifications: an uptime monitor', async ({ page }) => {
	await page.goto('/station/settings/notifications');
	await settled(page);
	await page.getByRole('button', { name: /^Uptime monitor/ }).click();
	const form = page.locator('form.add-form');
	await form.getByLabel('Name', { exact: true }).fill('Test monitor');
	await form.getByLabel(/The monitor’s address/).fill(`${NOWHERE}/push`);
	await form.getByLabel(/Tell it every/).selectOption('10');
	await expect(form).not.toContainText('only what is news'); // a monitor hears that the station listens, not about birds
	await form.getByRole('button', { name: 'Add' }).click();

	const row = page.locator('li.target', { hasText: 'Test monitor' });
	await expect(row).toContainText('Uptime monitor · Nothing sent yet');
	const every = row.getByLabel(/Tell it the station is listening every/);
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
	const waits = page.getByText('It starts by itself once the station has its place, above.');

	// Setting up: the place is given on one step, and what it is used for is chosen on the next. The
	// step with the place has no switch of its own (it is asked once), only what a place is for.
	await page.goto('/setup/station');
	await settled(page);
	const weather = page.getByRole('checkbox', { name: /Keep a record of the weather here/ });
	await expect(weather).toHaveCount(0);
	const latitude = page.getByLabel('Latitude');
	const where = await latitude.inputValue();
	await latitude.fill('');
	await expect(page.getByRole('main')).toContainText('You can leave the place for later');
	await latitude.fill(where);
	await expect(page.getByRole('main')).not.toContainText('You can leave the place for later');
	await fitsAndReads(page, 'on the first step of setting up');
	await page.getByRole('button', { name: 'Next' }).click();
	await expect(page).toHaveURL(/[/]setup[/]choices$/);
	expect(saved).toHaveLength(1);
	expect(saved[0].location.latitude).toBe(Number(where));
	// The switch is there, switched on, and says what is sent and why.
	await settled(page);
	await expect(weather).toBeChecked();
	await expect(page.getByRole('main')).toContainText('Hourly, from Open-Meteo (told the place to about a kilometer, nothing else), for Insights.');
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
	await expect(page.getByRole('main')).toContainText('It starts by itself once the station has its place.');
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
	await expect(page.getByRole('main')).toContainText('The exact spot stays on the station');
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
