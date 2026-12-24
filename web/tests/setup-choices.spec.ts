import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';
import { clearOfBars } from './bars';

// The switches people turn on and off most, in one list: a step of setting a new station up, and
// the second half of the welcome of a station that has moved. The station's settings are stood in
// for throughout (the demo's weather is made up, so its own switch is off), and nothing a press
// saves here reaches the station.

const DEMO = { name: process.env.WRENNIE_USER ?? 'demo', password: process.env.WRENNIE_PASSWORD ?? 'maple-lane' };
const OLD = 'BirdNET-Pi Enhanced';
// Each by the name it has in Settings, in the order of the list: the five that are recommended,
// then the three that are there for whoever wants them (the owner's list).
const RECOMMENDED = [
	'Show a photo of each bird',
	'Keep a record of the weather here',
	'Set aside birds that are unlikely here',
	'Leave out recordings with voices',
	'Look for a newer version every night'
];
const OPTIONAL = ['Let people hear the microphone', 'Note other sounds', 'Install updates automatically'];
const ROWS = [...RECOMMENDED, ...OPTIONAL];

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
	await page.evaluate(() => window.scrollTo(0, 0));
	const wide = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
	expect(wide, `nothing runs off the side ${what}`).toBeLessThanOrEqual(1);
	await clearOfBars(page); // (no button judged by the sliver of it showing beside a bar's)
	const axe = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']).analyze();
	expect(
		axe.violations.filter((v) => v.impact === 'serious' || v.impact === 'critical').map((v) => `${v.id}: ${v.nodes[0]?.target.join(' ')}`),
		`accessibility ${what}`
	).toEqual([]);
}

/** The station's settings as a new station has them, and what the page saved (none of it reaches the station). */
async function asItComes(page: Page) {
	const real = await get(page, '/api/v2/settings');
	let now: Record<string, any> = {
		...real,
		photos: true,
		weather: true,
		live_audio: true,
		updates: { check: true, automatic: true },
		detection: { ...real.detection, aside_under: 0.1, privacy_threshold: 0.1, other_sounds: true }
	};
	const saved: Record<string, any>[] = [];
	await page.route('**/api/v2/settings', async (route) => {
		const request = route.request();
		if (request.method() !== 'PUT') return route.fulfill({ json: now });
		saved.push(request.postDataJSON().settings);
		now = { ...now, ...request.postDataJSON().settings, revision: now.revision + 1, applied_revision: now.revision + 1 };
		return route.fulfill({ json: { settings: now, effects: [] } });
	});
	return saved;
}

test('Setting up: the switches people change most are in one list, every one on as a station comes', async ({ page, isMobile }) => {
	const saved = await asItComes(page);
	await page.goto('/setup/choices');
	await settled(page);

	// The second of six steps, straight after the place (which the weather is asked about).
	await expect(page.getByRole('heading', { level: 1, name: 'Choose what’s switched on' })).toBeVisible();
	await expect(page.getByRole('main')).toContainText('Step 2 of 6');
	await expect(page.getByRole('main')).toContainText('The settings people turn on and off most, all in one place. Turn off anything you don’t want.');
	await expect(page.getByRole('navigation', { name: 'Setting up' }).locator('.step-label')).toHaveText(['Name and place', 'What’s on', 'Listening', 'BirdNET', 'History', 'Ready']);
	const list = page.getByRole('region', { name: 'Choose what’s switched on' });
	await expect(list.getByRole('link', { name: 'Back' })).toHaveAttribute('href', '/setup/station');

	// Eight of them, each under the name it has in Settings, and every one on: a station comes with
	// all of it, and its owner turns off what isn't wanted.
	const switches = list.getByRole('checkbox');
	await expect(switches).toHaveCount(ROWS.length);
	const the = (title: string) => list.getByRole('checkbox', { name: new RegExp(`^${title}`) });
	for (const [i, title] of ROWS.entries()) {
		await expect(switches.nth(i), `row ${i + 1}`).toHaveAccessibleName(new RegExp(`^${title}`));
		await expect(the(title)).toBeChecked();
	}
	// Beside each name, whether it is recommended or only there for whoever wants it. That is
	// advice, not how the switch stands: what is optional is on too.
	const advice = list.locator('.tag');
	await expect(advice).toHaveText([...RECOMMENDED.map(() => 'Recommended'), ...OPTIONAL.map(() => 'Optional')]);
	await expect(the('Let people hear the microphone')).toBeChecked();
	await expect(list.getByText(/^Was off in/)).toHaveCount(0); // (said only of a station that has moved)
	// Each says in a line what it does, and what leaves the station where anything does.
	await expect(list).toContainText('One per bird, from Wikipedia and Wikimedia Commons, with the photographer’s credit.');
	await expect(list).toContainText('Asks GitHub for the newest version’s number. Nothing about your station is sent.');

	// The whole list and the way on fit a short window, with nothing to scroll for.
	if (!isMobile) {
		const size = page.viewportSize()!;
		await page.setViewportSize({ width: size.width, height: 734 });
		const card = (await list.boundingBox())!;
		expect(card.y + card.height, 'the list fits a 734 px tall window').toBeLessThanOrEqual(734);
		await expect(the(ROWS[0])).toBeInViewport();
		await expect(list.getByRole('button', { name: 'Next' })).toBeInViewport();
		await page.setViewportSize(size);
	}
	await fitsAndReads(page, 'on the list of what’s switched on');

	// Left as it is, going on saves nothing.
	await list.getByRole('button', { name: 'Next' }).click();
	await expect(page).toHaveURL(/[/]setup[/]listening$/);
	expect(saved).toHaveLength(0);
	await expect(page.getByRole('main')).toContainText('Step 3 of 6');
	await expect(page.getByRole('link', { name: 'Back' })).toHaveAttribute('href', '/setup/choices');

	// What is changed is saved in the one press, and nothing else is touched.
	await page.goto('/setup/choices');
	await settled(page);
	await the('Show a photo of each bird').uncheck();
	await expect(advice.first()).toHaveText('Recommended'); // (off or on, the advice stays)
	await the('Leave out recordings with voices').uncheck();
	await the('Note other sounds').uncheck();
	await list.getByRole('button', { name: 'Next' }).click();
	await expect(page).toHaveURL(/[/]setup[/]listening$/);
	expect(saved).toHaveLength(1);
	expect(saved[0]).toMatchObject({ photos: false, weather: true, live_audio: true, updates: { check: true, automatic: true } });
	expect(saved[0].detection).toMatchObject({ privacy_threshold: 0, other_sounds: false, aside_under: 0.1 });

	// It opens as the station now has it. Voices back on are left out as strictly as a station comes.
	await page.goto('/setup/choices');
	await settled(page);
	await expect(the('Show a photo of each bird')).not.toBeChecked();
	await expect(the('Note other sounds')).not.toBeChecked();
	await the('Leave out recordings with voices').check();
	// Updates can be left to the station's owner.
	const automatic = the('Install updates automatically');
	await expect(automatic).toBeEnabled();
	await automatic.uncheck();
	await list.getByRole('button', { name: 'Next' }).click();
	await expect(page).toHaveURL(/[/]setup[/]listening$/);
	expect(saved).toHaveLength(2);
	expect(saved[1].detection.privacy_threshold).toBe(0.1);
	expect(saved[1].updates).toEqual({ check: true, automatic: false });
	// And they can be installed by themselves only while they are looked for.
	await page.goto('/setup/choices');
	await settled(page);
	await expect(automatic).not.toBeChecked();
	await automatic.check();
	await the('Look for a newer version every night').uncheck();
	await expect(automatic).toBeDisabled();
	await expect(automatic).not.toBeChecked();
	await list.getByRole('button', { name: 'Next' }).click();
	await expect(page).toHaveURL(/[/]setup[/]listening$/);
	expect(saved).toHaveLength(3);
	expect(saved[2].updates).toEqual({ check: false, automatic: false });
	await page.unroute('**/api/v2/settings');
});

test('A station that has moved: the same list says which switches were off before, and opens Wrennie', async ({ page, isMobile }) => {
	const saved = await asItComes(page);
	let finished = 0;
	await page.route('**/api/v2/auth/me', async (route) => {
		const answer = await route.fetch();
		await route.fulfill({ response: answer, json: { ...(await answer.json()), moved: true, moved_welcome: true, old_app: OLD } });
	});
	const setting = (key: string, group: string, title: string, old: string, now: string, href: string) => ({ key, group, title, old, new: now, note: '', href, here: '' });
	await page.route('**/api/v2/import/birdnetpi/moved', (route) =>
		route.fulfill({
			json: {
				beside: true,
				name: OLD,
				moved: true,
				history: null,
				bringing: false,
				recordings: { count: 0, bytes: 0 },
				listening: ['Microphone'],
				model: 'birdnet-3.0',
				model_ready: true,
				port_80: true,
				settled: {
					at_utc_ms: 1_797_000_000_000,
					brought: [setting('station_name', 'Station', 'Station name', 'Oak Hill', 'Oak Hill', '/station/settings/station#name-title')],
					yours: [],
					// Off in the old app, and on here whatever it was set to (the station's own words say why).
					left: [
						setting('weather', 'Station', 'Keep a record of the weather', 'Off', 'Wrennie keeps an hourly record of the weather at the station’s place.', '/station/settings/station#weather-title'),
						setting('photos', 'Recordings & photos', 'Photos of your birds', 'None', 'Wrennie shows a photo of each bird.', '/station/settings/recordings#photos-title'),
						setting('updates', 'Advanced', 'Install updates automatically', 'Off', 'Wrennie installs a newer version by itself, at night.', '/station/settings/advanced#updates')
					],
					failed: []
				}
			}
		})
	);
	await page.route('**/api/v2/setup/finish', (route) => {
		finished += 1;
		return route.fulfill({ json: { finished_utc_ms: 1 } });
	});

	await page.goto('/setup/choices');
	await settled(page);
	// The second half of its welcome: no steps, the list as the station has it now, and the way in.
	await expect(page.getByRole('heading', { level: 1, name: 'Choose what’s switched on' })).toBeVisible();
	await expect(page.getByRole('main')).toContainText('Welcome · 2 of 2');
	await expect(page.getByRole('main')).toContainText('The settings people turn on and off most, as they stand on your station now.');
	await expect(page.getByRole('navigation', { name: 'Setting up' })).toBeHidden();
	const list = page.getByRole('region', { name: 'Choose what’s switched on' });
	await expect(list.getByRole('checkbox')).toHaveCount(ROWS.length);
	await expect(list.getByRole('link', { name: 'Back' })).toHaveAttribute('href', '/setup/moved');
	// The three that are on here and were off there say so, by the old app's own name. No other does.
	const row = (title: string) => list.getByRole('listitem').filter({ hasText: title });
	await expect(list.getByText(`Was off in ${OLD}`)).toHaveCount(3);
	await expect(row('Show a photo of each bird')).toContainText(`Was off in ${OLD}`);
	await expect(row('Keep a record of the weather here')).toContainText(`Was off in ${OLD}`);
	// (Each still says whether it is recommended, as on a new station.)
	await expect(row('Keep a record of the weather here').locator('.tag')).toHaveText(['Recommended', `Was off in ${OLD}`]);
	await expect(row('Install updates automatically').locator('.tag')).toHaveText(['Optional', `Was off in ${OLD}`]);
	await expect(row('Note other sounds').locator('.tag')).toHaveText(['Optional']); // (the old app had no such switch)
	if (!isMobile) {
		const size = page.viewportSize()!;
		await page.setViewportSize({ width: size.width, height: 734 });
		const card = (await list.boundingBox())!;
		expect(card.y + card.height, 'the list fits a 734 px tall window').toBeLessThanOrEqual(734);
		await expect(list.getByRole('button', { name: 'Open Wrennie' })).toBeInViewport();
		await page.setViewportSize(size);
	}
	await fitsAndReads(page, 'on the list of a station that has moved');

	// Turned off again, it no longer says what it was: it is as it was. Opening Wrennie saves the
	// change and ends the welcome.
	await list.getByRole('checkbox', { name: /^Keep a record of the weather here/ }).uncheck();
	await expect(list.getByText(`Was off in ${OLD}`)).toHaveCount(2);
	await list.getByRole('button', { name: 'Open Wrennie' }).click();
	await expect(page).toHaveURL(/\/$/);
	expect(saved).toHaveLength(1);
	expect(saved[0]).toMatchObject({ weather: false, photos: true });
	expect(finished).toBe(1);
	await page.unroute('**/api/v2/settings');
});
