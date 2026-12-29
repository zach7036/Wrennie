import AxeBuilder from '@axe-core/playwright';
import { expect, test, type BrowserContext, type Page, type Route } from '@playwright/test';
import { clearOfBars } from './bars';

// While an update is being installed, the app says so calmly on every page, and that the station
// restarts at the end of it, where it used to warn: "Working, with 1 thing worth a look", then "Can't
// reach the station" (someone worried by that may pull the plug). The same goes for a restart someone
// asked for, and for a microphone that is only starting. The station is only said to be updating or
// restarting here: its answers are changed on their way to this browser.

const DEMO = { name: process.env.WRENNIE_USER ?? 'demo', password: process.env.WRENNIE_PASSWORD ?? 'maple-lane' };
const NEW = '99.1.0';
const cut = (route: Route) => route.abort('connectionrefused');

test.beforeEach(async ({ page }) => {
	const answer = await page.request.post('/api/v2/auth/login', { data: DEMO });
	expect(answer.ok(), 'signing in to the demo station').toBeTruthy();
});

async function settled(page: Page) {
	await page.waitForLoadState('networkidle', { timeout: 20_000 }).catch(() => {});
	await page.waitForTimeout(300);
}

type Said = { updating: Record<string, unknown> | null; status: Record<string, unknown> | null; health?: Record<string, unknown> };
const installing = { version: NEW, stage: 'installing', pi: true };

/** What the station says of its update, until the test says otherwise: one is out, and none is being installed. */
async function station(page: Page, context: BrowserContext): Promise<Said> {
	const said: Said = { updating: null, status: null };
	const change = (path: string, how: (body: Record<string, unknown>) => Record<string, unknown>) =>
		context.route(path, async (route) => {
			// (A test that ends while the page is still asking takes the answer away.)
			const body = await route.fetch({ method: 'GET' }).then((r) => r.json()).catch(() => null);
			if (!body) return route.abort().catch(() => {});
			await route.fulfill({ json: how(body) }).catch(() => {});
		});
	await change('**/api/v2/health', (h) => ({ ...h, updating: said.updating, ...said.health }));
	await change('**/api/v2/update', (u) => ({
		...u,
		installed: true,
		check: true,
		automatic: true,
		held: true,
		latest: { version: NEW, url: null, published: null, checked_utc_ms: Date.now(), error: null, available: true },
		updating: said.updating,
		status: said.status
	}));
	// (A job held up by the update, as the check-up said it.)
	await change('**/api/v2/checkup', (c) => ({
		...c,
		items: [
			...(c.items as { key: string }[]).filter((i) => i.key !== 'background'),
			{ key: 'background', title: 'Background work', state: said.updating ? 'look' : 'ok', text: 'This keeps failing: sending alerts.', fix: null, link: null }
		]
	}));
	return said;
}

const banner = (page: Page, text: string) => page.locator('.banner').filter({ hasText: text });
const alarm = (page: Page) => page.getByText('Can’t reach the station.');

async function reads(page: Page, what: string) {
	// (Whatever is still fading in has its colors once it is there. What pulses never ends.)
	await page.evaluate(() =>
		Promise.allSettled(
			document
				.getAnimations()
				.filter((a) => Number.isFinite(a.effect?.getComputedTiming().endTime))
				.map((a) => a.finished)
		).then(() => undefined)
	);
	await clearOfBars(page);
	const axe = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']).analyze();
	expect(
		axe.violations.filter((v) => v.impact === 'serious' || v.impact === 'critical').map((v) => `${v.id}: ${v.nodes[0]?.target.join(' ')}`),
		`accessibility ${what}`
	).toEqual([]);
	expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth), `${what} is as wide as the window`).toBeLessThanOrEqual(0);
}

test('Update now: every page says that it is being installed, that Wrennie restarts, and that it is done', async ({ page, context, isMobile }) => {
	const said = await station(page, context);
	await page.goto('/station');
	await settled(page);
	const notice = page.locator('.notice').filter({ hasText: `Wrennie ${NEW} is out.` });
	await expect(notice).toContainText('will install the new one overnight');

	// Asked for: said at the top, and nothing else about it is left to worry about or to press.
	said.updating = installing;
	await notice.getByRole('button', { name: 'Update now' }).click();
	const going = banner(page, `Installing Wrennie ${NEW}.`);
	await expect(going).toBeVisible();
	await expect(going).toHaveText(`Installing Wrennie ${NEW}. This can take a few minutes. Please keep your Pi plugged in.`);
	await expect(going).toBeInViewport({ ratio: 1 });
	await expect(notice).toHaveCount(0);
	await expect(page.getByText('overnight')).toHaveCount(0);
	const updates = page.locator('button.part').filter({ hasText: 'Updates' });
	await expect(updates).toContainText(`Installing ${NEW}`);
	await expect(updates).not.toContainText('Worth a look');
	await expect(page.locator('main').getByText('Background work')).toHaveCount(0);
	await updates.click();
	await expect(page.locator('#part-detail')).toContainText(`Wrennie ${NEW} is being installed. The station will restart automatically when it’s ready.`);
	await expect(page.locator('#part-detail').getByRole('button', { name: /^(Update to|Update requested|Check for updates)/ })).toHaveCount(0);
	await reads(page, 'while an update is installed');

	// The same on the other pages.
	const menu = page.getByRole('navigation', { name: 'Main' });
	await menu.getByRole('link', { name: /^Birds/ }).click();
	await expect(page).toHaveURL(/\/birds$/);
	await expect(going).toBeVisible();

	// The station restarts: said as that, and not as something wrong.
	await context.route('**/api/**', cut);
	await menu.getByRole('link', { name: /^Journal/ }).click();
	await expect(page).toHaveURL(/\/journal/);
	const restarting = banner(page, 'Wrennie is restarting to finish the update.');
	await expect(restarting).toHaveText('Wrennie is restarting to finish the update. This page will reconnect when it’s ready.');
	await expect(going).toHaveCount(0);
	await expect(alarm(page)).toHaveCount(0);
	await expect(page.locator('main')).not.toContainText('isn’t answering');
	if (!isMobile) await expect(menu.getByRole('link', { name: /Station$/ })).toContainText('Updating…');
	await reads(page, 'while Wrennie restarts');

	// Back, as the new version: one line, with the button that loads it.
	said.updating = { ...installing, stage: 'finishing' };
	await context.route('**/_app/version.json', (route) => route.fulfill({ json: { version: 'a newer one' } }));
	await context.unroute('**/api/**', cut);
	await expect(banner(page, 'Wrennie was updated.')).toBeVisible({ timeout: 15_000 });
	await expect(page.locator('.banner')).toHaveCount(1);
	await expect(alarm(page)).toHaveCount(0);
});

test('the Station page while Wrennie restarts for an update, and just after', async ({ page, context }) => {
	const said = await station(page, context);
	said.updating = installing;
	await page.goto('/station');
	await settled(page);
	await expect(banner(page, 'Installing Wrennie')).toBeVisible();
	const answer = page.locator('.answer');
	await expect(answer.getByRole('group', { name: 'Looking after the station' })).toBeVisible();
	await context.route('**/api/**', cut);
	await expect(answer.locator('#answer-title')).toHaveText('Restarting…', { timeout: 20_000 });
	await expect(answer).toContainText('Listening will start again when the update is done.');
	await expect(answer.getByRole('button'), 'nothing to press meanwhile').toHaveCount(0);
	await expect(alarm(page)).toHaveCount(0);

	// The new version answers before it listens: on its way, and not "Listening has stopped".
	said.updating = { ...installing, stage: 'finishing' };
	said.health = { status: 'stopped', starting: true };
	await context.unroute('**/api/**', cut);
	await expect(answer.locator('#answer-title')).toHaveText('Starting…', { timeout: 20_000 });
	await expect(page.locator('button.part').filter({ hasText: 'Microphone' })).toContainText('Starting…');
	await expect(answer).toContainText('It will be listening in a moment.');
	await expect(answer).toHaveClass(/\boff\b/);
	await expect(page.getByText('Restarting Wrennie starts it again')).toHaveCount(0);
	await reads(page, 'just after the restart');
	said.updating = null;
	said.health = undefined;
	await expect(answer.locator('#answer-title')).not.toHaveText('Starting…', { timeout: 20_000 });
	await expect(page.locator('.banner').filter({ hasText: /Installing|restarting/ })).toHaveCount(0);
});

test('an update that didn’t work is said once it is over', async ({ page, context }) => {
	const said = await station(page, context);
	said.updating = { ...installing, version: null, pi: false };
	await page.goto('/station#software');
	await settled(page);
	await expect(banner(page, 'Installing an update.')).toContainText('Please keep the station plugged in.');
	said.updating = null;
	said.status = { state: 'failed', version: NEW, error: 'The release couldn’t be fetched.', at_utc_ms: Date.now() };
	await expect(page.locator('.banner')).toHaveCount(0, { timeout: 20_000 });
	await expect(page.locator('#part-detail')).toContainText('The last update didn’t happen: The release couldn’t be fetched.');
	await expect(page.locator('.notice').getByRole('button', { name: 'Update now' })).toBeEnabled();
});

test('a station that stays away for longer than an update explains is said to be out of reach', async ({ page, context }) => {
	const said = await station(page, context);
	said.updating = installing;
	await page.clock.install();
	await page.goto('/birds');
	await expect(banner(page, 'Installing Wrennie')).toBeVisible({ timeout: 20_000 });
	await context.route('**/api/**', cut);
	await page.clock.runFor(61_000);
	await expect(banner(page, 'Wrennie is restarting')).toBeVisible();
	await page.clock.runFor(8 * 60_000);
	await expect(banner(page, 'Wrennie is restarting')).toBeVisible();
	await page.clock.runFor(2 * 60_000);
	await expect(alarm(page)).toBeVisible();
	await expect(banner(page, 'Wrennie is restarting')).toHaveCount(0);

	// And once it answers again, that is over.
	await context.unroute('**/api/**', cut);
	await page.clock.runFor(6_000);
	await expect(alarm(page)).toHaveCount(0);
});

test('a page opened while Wrennie restarts for an update says so, and opens by itself', async ({ page, context }) => {
	const said = await station(page, context);
	said.updating = installing;
	await page.goto('/birds');
	await expect(banner(page, 'Installing Wrennie')).toBeVisible({ timeout: 20_000 });
	await context.route('**/api/**', cut);
	await page.reload();
	await expect(page.getByRole('heading', { name: 'Wrennie is restarting' })).toBeVisible();
	await expect(page.getByText('It’s finishing an update. This page will open when Wrennie is ready.')).toBeVisible();
	await expect(page.getByText('isn’t answering')).toHaveCount(0);
	said.updating = null;
	await context.unroute('**/api/**', cut);
	await expect(page.getByRole('heading', { level: 1, name: 'Birds' })).toBeVisible({ timeout: 20_000 });

	// With no update going on, a station that is away is said to be away.
	await context.route('**/api/**', cut);
	await page.reload();
	await expect(page.getByRole('heading', { name: 'The station isn’t answering' })).toBeVisible();
});

/** A station that can restart itself, as one set up by the installer can. Nothing restarts here. */
async function restarts(context: BrowserContext): Promise<string[]> {
	const asked: string[] = [];
	await context.route('**/api/v2/system', async (route) => {
		const body = await route.fetch().then((r) => r.json()).catch(() => null);
		if (!body) return route.abort().catch(() => {});
		await route.fulfill({ json: { ...body, helper: { available: true, last: null } } }).catch(() => {});
	});
	await context.route('**/api/v2/power', (route) => {
		asked.push(route.request().postDataJSON().action);
		return route.fulfill({ status: 202, json: { asked: asked.at(-1) } });
	});
	return asked;
}

async function askFor(page: Page, button: string, sure: string) {
	await page.getByRole('region', { name: 'Restart or shut down' }).getByRole('button', { name: button }).click();
	await page.getByRole('dialog').getByRole('button', { name: sure }).click();
	await expect(page.getByRole('dialog')).toHaveCount(0);
}

test('Restart Wrennie: every page says that it is restarting, and nothing is left of it afterwards', async ({ page, context, isMobile }) => {
	const said = await station(page, context);
	const asked = await restarts(context);
	await page.goto('/station');
	await settled(page);
	await askFor(page, 'Restart Wrennie', 'Restart Wrennie');
	expect(asked).toEqual(['restart']);
	const note = page.getByText('Wrennie is restarting. This page will come back in about half a minute.');
	await expect(note).toBeVisible();

	// Gone within seconds, and noticed within a few more, on whichever page: no alarm.
	await context.route('**/api/**', cut);
	const calm = banner(page, 'Wrennie is restarting.');
	await expect(calm).toHaveText('Wrennie is restarting. This page will reconnect when it’s ready.', { timeout: 10_000 });
	await expect(note, 'said once').toHaveCount(0);
	const answer = page.locator('.answer');
	await expect(answer.locator('#answer-title')).toHaveText('Restarting…');
	await expect(answer).toContainText('Listening will start again when Wrennie is ready.');
	await expect(page.locator('button.part').filter({ hasText: 'Microphone' })).toContainText('Restarting…');
	await expect(answer.getByRole('button')).toHaveCount(0);
	await expect(alarm(page)).toHaveCount(0);
	const menu = page.getByRole('navigation', { name: 'Main' });
	if (!isMobile) await expect(menu.getByRole('link', { name: /Station( An update is available)?$/ })).toContainText('Restarting…');
	await reads(page, 'while Wrennie restarts, as asked');
	await menu.getByRole('link', { name: /^Birds/ }).click();
	await expect(page).toHaveURL(/\/birds$/);
	await expect(calm).toBeVisible();
	await expect(alarm(page)).toHaveCount(0);
	// (Loaded again meanwhile: the browser still knows.)
	await page.goto('/station');
	await expect(page.getByRole('heading', { name: 'Wrennie is restarting' })).toBeVisible();
	await expect(page.getByText('This page will open when it’s ready.')).toBeVisible();

	// Back, and on its way: then as it always is.
	said.health = { status: 'stopped', starting: true };
	await context.unroute('**/api/**', cut);
	await expect(answer.locator('#answer-title')).toHaveText('Starting…', { timeout: 20_000 });
	said.health = undefined;
	await expect(answer.locator('#answer-title')).not.toHaveText(/ing…$/, { timeout: 10_000 });
	await expect(calm).toHaveCount(0);

	// That restart is over: a station that goes away now is said to be away.
	await context.route('**/api/**', cut);
	await expect(alarm(page)).toBeVisible({ timeout: 20_000 });
});

test('Restart the computer, over Tailscale’s address, and one that doesn’t come back', async ({ page, context }) => {
	await station(page, context);
	const asked = await restarts(context);
	await page.clock.install();
	await page.goto('/station');
	await expect(page.locator('.answer')).toBeVisible({ timeout: 20_000 });
	await askFor(page, 'Restart the computer', 'Restart it');
	expect(asked).toEqual(['reboot']);
	// (Something in front of the station answers in its place, with a page of its own.)
	const gateway = (route: Route) => route.fulfill({ status: 502, contentType: 'text/html', body: '<h1>Bad gateway</h1>' });
	await context.route('**/api/**', gateway);
	await page.clock.runFor(5_000);
	const calm = banner(page, 'The computer is restarting.');
	await expect(calm).toHaveText('The computer is restarting. This usually takes a minute or two. This page will reconnect when Wrennie is ready.');
	await page.clock.runFor(5 * 60_000);
	await expect(calm).toBeVisible();
	await expect(alarm(page)).toHaveCount(0);
	await page.clock.runFor(70_000);
	await expect(alarm(page)).toBeVisible();
	await expect(calm).toHaveCount(0);
	await context.unroute('**/api/**', gateway);
	await page.clock.runFor(6_000);
	await expect(alarm(page)).toHaveCount(0);
});

test('a microphone that is starting is no problem, and one that can’t be heard is', async ({ page, context }) => {
	const said = await station(page, context);
	const real = await (await page.request.get('/api/v2/health')).json();
	const mic = { name: 'Garden', kind: 'alsa', state: 'starting', message: '', restarts: 0, lag_seconds: 0, dropped_seconds: 0, last_audio_utc_ms: null };
	const engine = (began: number, ...sources: object[]) => ({
		status: 'ok',
		pause: null,
		engine: { model: null, inference_ms: 200, ...real.engine, running: true, paused: null, started_utc_ms: Date.now() - began, updated_utc_ms: Date.now(), sources }
	});
	said.health = { ...engine(3_000, mic), starting: true };
	await page.goto('/station');
	await settled(page);
	const answer = page.locator('.answer');
	const card = page.locator('button.part').filter({ hasText: 'Microphone' });
	await expect(answer.locator('#answer-title')).toHaveText('Starting…');
	await expect(answer).toContainText('Wrennie just started. It will be listening in a moment.');
	await expect(answer).toHaveClass(/\boff\b/);
	await expect(card).toContainText('Starting…');
	await reads(page, 'while the microphone starts');
	await page.goto('/live');
	await settled(page);
	const row = page.getByRole('region', { name: 'The microphone' });
	await expect(row).toContainText('Birds will be identified and counted in a moment.');
	await expect(row.locator('.gold')).toHaveCount(0);

	// "Restart listening", hours after Wrennie started.
	said.health = { ...engine(5 * 3600_000, mic), starting: true };
	await page.goto('/station');
	await settled(page);
	await expect(answer).toContainText('The microphone is starting. Wrennie will be listening in a moment.');

	// It listens within seconds, and the page says so within a few more.
	said.health = { ...engine(5 * 3600_000, { ...mic, state: 'running' }), starting: false };
	await expect(answer).toContainText('Listening since', { timeout: 8_000 });
	await expect(answer.locator('#answer-title')).not.toHaveText('Listening, with a problem.');
	await expect(card).toContainText('Healthy');

	// One of two, started again: the other is listening.
	said.health = { ...engine(5 * 3600_000, { ...mic, state: 'running' }, { ...mic, name: 'Pond' }), starting: false };
	await context.route('**/api/v2/checkup', (route) => route.fulfill({ json: { items: [], checked_utc_ms: Date.now(), summary: 'Everything is working' } }));
	await page.reload();
	await settled(page);
	await expect(answer.locator('#answer-title')).toHaveText('Listening.');
	await expect(answer).toContainText('Pond is still starting.');

	// Something is really wrong: said, also before the check-up has been asked again.
	said.health = { ...engine(5 * 3600_000, { ...mic, state: 'error', message: 'it still hasn’t started after two minutes' }), starting: false };
	await page.reload();
	await settled(page);
	await expect(answer.locator('#answer-title')).toHaveText('Listening, with a problem.');
	await expect(card).toContainText('Trouble');
});
