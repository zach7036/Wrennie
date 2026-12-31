import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Locator, type Page } from '@playwright/test';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { clearOfBars } from './bars';

// What's new: said once to each person after a new version is installed. The demo station hasn't
// been updated, so "a version was just installed" is an answer made up here; reading the notes
// again from the Station page shows the station's own.

const DEMO = { name: process.env.WRENNIE_USER ?? 'demo', password: process.env.WRENNIE_PASSWORD ?? 'maple-lane' };
const WELCOME = fileURLToPath(new URL('../../engine/src/wrennie/welcome.json', import.meta.url));
const NOTE = {
	version: '0.2.0',
	date: '2027-01-15',
	headline: 'A quicker Journal, and alerts you can quiet at night.',
	changes: [
		{ title: 'The Journal opens at once', text: 'A day’s birds are ready before you ask for them.', href: '/journal', link: 'Open the Journal' },
		{ title: 'Quiet hours for alerts', text: 'Choose when your phone stays silent. A new bird still waits for you in the morning.', href: '/station/settings/notifications' },
		{ title: 'Recordings sound cleaner', text: 'Wind and hum are turned down when you play one.' }
	]
};

test.beforeEach(async ({ page }) => {
	const answer = await page.request.post('/api/v2/auth/login', { data: DEMO });
	expect(answer.ok(), 'signing in to the demo station').toBeTruthy();
});

/** Everything in the pop-up can be read to its end, and says so for as long as there is more. */
async function moreBelow(page: Page, box: Locator) {
	const more = box.getByRole('button', { name: 'More below' });
	const list = box.locator('.notes');
	const left = () => list.evaluate((el) => el.scrollHeight - el.clientHeight - el.scrollTop);
	expect(await left(), 'there is more than fits').toBeGreaterThan(8);
	await expect(more).toBeInViewport({ ratio: 1 });
	await expect(box.getByRole('button', { name: 'Got it' })).toBeInViewport({ ratio: 1 });
	// It goes on by a little less than what was in view, so nothing is passed over, to the end.
	for (let press = 0; press < 12 && (await more.isVisible()); press++) {
		const [at, tall] = await list.evaluate((el) => [el.scrollTop, el.clientHeight]);
		await more.focus();
		await page.keyboard.press('Enter');
		await expect.poll(() => list.evaluate((el) => el.scrollTop)).toBeGreaterThan(at);
		await page.waitForTimeout(700); // (it glides there)
		expect((await list.evaluate((el) => el.scrollTop)) - at, 'nothing is passed over').toBeLessThan(tall);
	}
	await expect(more).toHaveCount(0);
	expect(await left()).toBeLessThanOrEqual(8);
	await expect(box.getByRole('button', { name: 'Got it' }), 'the keyboard goes on to it').toBeFocused();
	await expect(box.getByRole('listitem').last()).toBeInViewport({ ratio: 1 });
	// Back up: there is more below again.
	await list.evaluate((el) => (el.scrollTop = 0));
	await expect(more).toBeVisible();
}

async function settled(page: Page) {
	await page.waitForLoadState('networkidle', { timeout: 20_000 }).catch(() => {});
	await page.waitForTimeout(300);
}

async function reads(page: Page, what: string) {
	await clearOfBars(page);
	const axe = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']).analyze();
	expect(
		axe.violations.filter((v) => v.impact === 'serious' || v.impact === 'critical').map((v) => `${v.id}: ${v.nodes[0]?.target.join(' ')}`),
		`accessibility ${what}`
	).toEqual([]);
}

test('After an update, what’s new is said once, and “Got it” is all it asks', async ({ page }) => {
	let unread = [NOTE];
	let seen = 0;
	await page.route('**/api/v2/me/whatsnew', (route) => route.fulfill({ json: { version: NOTE.version, unread, notes: [NOTE] } }));
	await page.route('**/api/v2/me/whatsnew/seen', (route) => {
		seen += 1;
		unread = [];
		return route.fulfill({ json: { version: NOTE.version, unread: [], notes: [NOTE] } });
	});

	// It fits an ordinary laptop's window whole, with the way on in view.
	const size = page.viewportSize()!;
	await page.setViewportSize({ width: size.width, height: 734 });
	await page.goto('/');
	await settled(page);
	const box = page.getByRole('dialog', { name: 'What’s new in Wrennie 0.2.0' });
	await expect(box).toBeVisible();
	const at = (await box.boundingBox())!;
	expect(at.y, 'it starts in the window').toBeGreaterThanOrEqual(0);
	expect(at.y + at.height, 'it fits a 734 px tall window').toBeLessThanOrEqual(734);
	await expect(box).toContainText('Wrennie was updated');
	await expect(box).toContainText('A quicker Journal, and alerts you can quiet at night. · January 15, 2027');
	await expect(box.getByRole('listitem')).toHaveCount(3);
	await expect(box.getByRole('listitem').first()).toContainText('The Journal opens at once A day’s birds are ready before you ask for them. Open the Journal');
	await expect(box.getByRole('link')).toHaveText(['Open the Journal', 'Show me']); // (where a change has a page of its own)
	await expect(box.getByRole('button', { name: 'Got it' })).toBeFocused(); // (Enter is the way on)
	await expect(box).toContainText('You can find this again on the Station page, under Updates.');
	await expect(box.getByRole('button', { name: 'Got it' })).toBeInViewport();
	await expect(box.getByRole('button', { name: 'More below' }), 'all of it is in view').toHaveCount(0);
	await reads(page, 'on what’s new');
	expect(seen, 'nothing is marked as read by being shown').toBe(0);

	// Read: gone, and not there the next time the app is opened.
	await box.getByRole('button', { name: 'Got it' }).click();
	await expect(box).toBeHidden();
	expect(seen).toBe(1);
	await page.reload();
	await settled(page);
	await expect(page.getByRole('dialog')).toHaveCount(0);
	await page.setViewportSize(size);

	// "Show me" goes to where the change is, and counts as read too.
	unread = [NOTE];
	await page.goto('/birds');
	await settled(page);
	await page.getByRole('dialog', { name: 'What’s new in Wrennie 0.2.0' }).getByRole('link', { name: 'Open the Journal' }).click();
	await expect(page).toHaveURL(/\/journal/);
	await expect(page.getByRole('dialog')).toHaveCount(0);
	expect(seen).toBe(2);
});

test('Someone who just set up their station gets a short welcome, and is told where there is more below', async ({ page }) => {
	const { notes } = await (await page.request.get('/api/v2/me/whatsnew')).json();
	const welcome = JSON.parse(readFileSync(WELCOME, 'utf-8')); // (the station's own words for it)
	let seen = 0;
	await page.route('**/api/v2/me/whatsnew', (route) =>
		route.fulfill({ json: { version: notes[0].version, unread: seen ? [] : [{ version: notes[0].version, date: '', ...welcome }], first: !seen, notes } })
	);
	await page.route('**/api/v2/me/whatsnew/seen', (route) => {
		seen += 1;
		return route.fulfill({ json: { version: notes[0].version, unread: [], first: false, notes } });
	});
	const size = page.viewportSize()!;
	await page.setViewportSize({ width: size.width, height: 734 });
	await page.goto('/');
	await settled(page);
	const box = page.getByRole('dialog', { name: 'Welcome to Wrennie', exact: true });
	await expect(box).toContainText(welcome.headline);
	await expect(box).not.toContainText('was updated');
	await expect(box, 'no version’s notes').not.toContainText('What’s new in Wrennie');
	await expect(box.getByRole('heading', { level: 3 })).toHaveCount(0);
	await expect(box.getByRole('listitem')).toHaveCount(welcome.changes.length);
	await expect(box).toContainText('What’s new in each version is on the Station page, under Updates.');
	const at = (await box.boundingBox())!;
	expect(at.y >= 0 && at.y + at.height <= 734, 'it fits a 734 px tall window').toBe(true);
	if (size.width > 600) await expect(box.getByRole('button', { name: 'More below' }), 'all of it is in view').toHaveCount(0);
	await reads(page, 'on a first opening');
	await page.setViewportSize({ width: size.width, height: 480 }); // (a much shorter window)
	await moreBelow(page, box);
	await reads(page, 'in a short window');
	await box.getByRole('button', { name: 'Got it' }).click();
	await expect(box).toBeHidden();
	await expect.poll(() => seen).toBe(1);
	await page.reload();
	await settled(page);
	await expect(page.getByRole('dialog')).toHaveCount(0);
	await page.setViewportSize(size);
});

test('What’s new can be read again from the Station page, and several versions are told together', async ({ page }) => {
	// The station's own notes, as it gives them: nothing unread on the demo, so nothing rises by itself.
	// (The address "Show me" and search lead to opens the Updates part, opened straight there too.)
	await page.goto('/station#software');
	await settled(page);
	await expect(page.getByRole('dialog')).toHaveCount(0);
	await expect(page.getByRole('button', { name: /^Updates/ })).toHaveAttribute('aria-expanded', 'true');
	const said = await (await page.request.get('/api/v2/me/whatsnew')).json();
	expect(said.unread).toEqual([]);
	expect(said.notes.length).toBeGreaterThan(0);
	await page.getByRole('button', { name: 'What’s new in this version' }).click();
	const box = page.getByRole('dialog');
	await expect(box).toBeVisible();
	await expect(box).toContainText('Release notes');
	await expect(box).toContainText(said.notes[0].changes[0].title);
	// The newest version's notes are short enough to be read without scrolling, in a laptop's window.
	// (Those of the versions before it are under them.)
	const size = page.viewportSize()!;
	if (size.width > 600) {
		await page.setViewportSize({ width: size.width, height: 734 });
		const below = await box.locator('.notes').evaluate((el) => el.querySelector('ul')!.getBoundingClientRect().bottom - el.getBoundingClientRect().bottom);
		expect(below, 'nothing to scroll').toBeLessThanOrEqual(0);
		await page.setViewportSize(size);
	}
	await expect(box.getByText('You can find this again')).toHaveCount(0); // (this is where it is read again)
	await reads(page, 'on the release notes');
	await box.getByRole('button', { name: 'Close' }).click();
	await expect(box).toBeHidden();

	// Two updates since someone last looked: each version under its own heading, newest first.
	const older = { version: '0.1.5', date: '', headline: 'Small things put right.', changes: [{ title: 'The clock follows your phone', text: 'Times read the way your device writes them.' }] };
	let seen = 0;
	await page.route('**/api/v2/me/whatsnew', (route) => route.fulfill({ json: { version: NOTE.version, unread: [NOTE, older], notes: [NOTE, older] } }));
	await page.route('**/api/v2/me/whatsnew/seen', (route) => {
		seen += 1;
		return route.fulfill({ json: { version: NOTE.version, unread: [], notes: [NOTE, older] } });
	});
	await page.goto('/');
	await settled(page);
	const both = page.getByRole('dialog', { name: 'What’s new since you last looked' });
	await expect(both.getByRole('heading', { level: 3 })).toHaveText(['Wrennie 0.2.0 · January 15, 2027', 'Wrennie 0.1.5']);
	await expect(both.getByRole('listitem')).toHaveCount(4);
	await page.keyboard.press('Escape'); // (closing it any way is having read it)
	await expect(both).toBeHidden();
	await expect.poll(() => seen).toBe(1);
});
