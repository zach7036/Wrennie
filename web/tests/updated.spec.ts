import { expect, test, type Page } from '@playwright/test';

// The station was updated while the app was open in a browser. The page then belongs to the version
// before, and what the station answers may no longer be what it expects: a page left open over two
// updates stayed on its placeholder for good. Here the station is only said to have
// another version: its own is never touched.

const DEMO = { name: process.env.WRENNIE_USER ?? 'demo', password: process.env.WRENNIE_PASSWORD ?? 'maple-lane' };

test.beforeEach(async ({ page }) => {
	const answer = await page.request.post('/api/v2/auth/login', { data: DEMO });
	expect(answer.ok(), 'signing in to the demo station').toBeTruthy();
});

async function settled(page: Page) {
	await page.waitForLoadState('networkidle', { timeout: 20_000 }).catch(() => {});
	await page.waitForTimeout(300);
}

/** From now on the station has another version of the app; the page is looked at again. */
async function update(page: Page) {
	await page.route('**/_app/version.json', (route) => route.fulfill({ json: { version: 'a newer one' } }));
	await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
}
/** Whether this is still the page that was marked, and not one loaded since. */
const mark = (page: Page) => page.evaluate(() => void ((window as unknown as { marked: boolean }).marked = true));
const marked = (page: Page) => page.evaluate(() => (window as unknown as { marked?: boolean }).marked === true);
const said = (page: Page) => page.getByRole('status').filter({ hasText: 'Wrennie was updated.' });

async function toStation(page: Page, isMobile: boolean) {
	const menu = page.getByRole('navigation', { name: 'Main' });
	if (isMobile) {
		await menu.getByRole('link', { name: /^Birds/ }).click();
		await expect(page).toHaveURL(/\/birds$/);
	} else {
		await menu.getByRole('link', { name: /Station$/ }).click();
		await expect(page).toHaveURL(/\/station$/);
	}
}

test('an open page says the station was updated, and the next page is of the new version', async ({ page, isMobile }) => {
	await page.goto('/insights');
	await settled(page);
	await mark(page);

	// The same version still: nothing is said, and pages open as ever.
	await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
	await page.waitForTimeout(400);
	await expect(said(page)).toHaveCount(0);
	await toStation(page, isMobile);
	expect(await marked(page), 'a page of the same version is opened without loading the app again').toBe(true);

	// Another one: it is said once, and the page stays until someone does something.
	await update(page);
	await expect(said(page)).toBeVisible();
	await expect(said(page)).toHaveText(/Wrennie was updated\. Reload to use the new version\.\s*Reload/);
	expect(await marked(page)).toBe(true);

	// The next page opened is loaded afresh, at its own address, and Back still goes back.
	await page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name: /^Journal/ }).click();
	await expect.poll(() => marked(page).catch(() => true)).toBe(false);
	await expect(page).toHaveURL(/\/journal/);
	await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
	await page.goBack();
	await expect(page).toHaveURL(isMobile ? /\/birds$/ : /\/station$/);
	await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
});

test('changes not saved are asked about once, not twice, when the next page is loaded afresh', async ({ page, isMobile }) => {
	test.skip(isMobile, 'the same on a phone');
	await page.goto('/station/settings/station');
	await settled(page);
	await page.getByRole('textbox', { name: 'Station name' }).fill('Somewhere else');
	await expect(page.getByText('You have changes that aren’t saved yet.')).toBeVisible();
	await update(page);
	await expect(said(page)).toBeVisible();
	await mark(page);
	const asked: string[] = [];
	page.on('dialog', async (dialog) => {
		asked.push(dialog.type());
		// Stay the first time, leave the second.
		if (asked.length === 1) await dialog.dismiss();
		else await dialog.accept();
	});
	const birds = page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name: /^Birds/ });
	await birds.click();
	await page.waitForTimeout(400);
	expect(await marked(page), 'staying keeps the page, and what was typed').toBe(true);
	await expect(page.getByRole('textbox', { name: 'Station name' })).toHaveValue('Somewhere else');
	await birds.click();
	await expect(page).toHaveURL(/\/birds$/);
	await expect.poll(() => marked(page).catch(() => true)).toBe(false);
	expect(asked).toEqual(['confirm', 'confirm']);
});

test('a page that can’t be drawn says so, and mends itself when it was of an older version', async ({ page, isMobile }) => {
	// An answer without what the page needs, as from a station two versions on.
	const wrong = /\/api\/v2\/sound-check\/results$/;
	await page.route(wrong, (route) => route.fulfill({ json: { marked: 12, birds: 9, noises: 3 } }));
	const failed = page.getByRole('alert').filter({ hasText: 'This page couldn’t be shown' });
	await page.goto('/station/sound-check');
	await expect(failed).toBeVisible();
	await expect(failed).toContainText('Something went wrong while drawing it. Reload it to try again.');
	await expect(page.locator('main .skeleton'), 'no placeholder is left up').toHaveCount(0);

	// The rest of the app goes on, and the page is drawn when it can be.
	await mark(page);
	await toStation(page, isMobile);
	await expect(failed).toHaveCount(0);
	await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
	await page.goBack();
	await expect(failed).toBeVisible();
	expect(await marked(page)).toBe(true);
	await page.unroute(wrong);
	await failed.getByRole('button', { name: 'Reload' }).click();
	await expect(page.getByRole('heading', { level: 1 })).toHaveText('Sound check');
	await expect(failed).toHaveCount(0);

	// Of an older version: it loads itself again, once (here the station goes on saying it has
	// another, and the page goes on failing: it isn't loaded over and over).
	await settled(page);
	await page.goto('/');
	await settled(page);
	let loads = 0;
	page.on('domcontentloaded', () => loads++);
	await page.route(wrong, (route) => route.fulfill({ json: { marked: 12, birds: 9, noises: 3 } }));
	await page.route('**/_app/version.json', (route) => route.fulfill({ json: { version: 'a newer one' } }));
	await page.goto('/station/sound-check');
	await expect(failed).toContainText('Wrennie was updated while it was open. Reload it to try again.');
	await page.waitForTimeout(2500);
	expect(loads, 'opened, and loaded again once').toBe(2);
});

test('a display on a wall loads the new version by itself', async ({ page, isMobile }) => {
	test.skip(isMobile, 'a display is a big screen');
	await page.goto('/display');
	await settled(page);
	await mark(page);
	await update(page);
	await expect.poll(() => marked(page).catch(() => true)).toBe(false);
	await expect(page).toHaveURL(/\/display$/);
	await page.waitForTimeout(1500);
	await mark(page);
	await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
	await page.waitForTimeout(1500);
	expect(await marked(page), 'once, not over and over').toBe(true);
});
