import { expect, test, type Page } from '@playwright/test';

// Your account: where you're signed in. The places a test signs in from, it signs out of again.

const DEMO = { name: process.env.WRENNIE_USER ?? 'demo', password: process.env.WRENNIE_PASSWORD ?? 'maple-lane' };

async function settled(page: Page) {
	await page.waitForLoadState('networkidle', { timeout: 20_000 }).catch(() => {});
	await page.waitForTimeout(300);
}

test('Your account: where you’re signed in, the latest few at a time', async ({ page, browser }) => {
	const answer = await page.request.post('/api/v2/auth/login', { data: DEMO });
	expect(answer.ok(), 'signing in to the demo station').toBeTruthy();
	const base = new URL(answer.url()).origin;

	// Eight more places sign in as the same person: more than the page lists at once.
	const places: { leave: () => Promise<void> }[] = [];
	for (let i = 0; i < 8; i++) {
		const other = await browser.newContext({ baseURL: base });
		const signedIn = await other.request.post('/api/v2/auth/login', { data: DEMO });
		const csrf: string = (await signedIn.json()).csrf;
		places.push({
			leave: async () => {
				await other.request.post('/api/v2/auth/logout', { data: {}, headers: { 'X-CSRF-Token': csrf } });
				await other.close();
			}
		});
	}

	try {
		const total: number = (await (await page.request.get('/api/v2/auth/sessions')).json()).items.length;
		expect(total).toBeGreaterThanOrEqual(9);
		await page.goto('/station/settings/account');
		await settled(page);
		const where = page.getByRole('region', { name: 'Where you’re signed in' });
		const rows = where.getByRole('listitem');
		// The latest six, this browser first; however many there are, the page stays a page.
		await expect(rows).toHaveCount(6);
		await expect(rows.first()).toContainText('this one');
		await expect(rows.first().getByRole('button')).toHaveCount(0); // (this one is signed out with "Sign out")
		await expect(rows.nth(1).getByRole('button', { name: 'Sign it out' })).toBeVisible();
		const more = where.getByRole('button', { name: `Show all ${total} places` });
		await expect(more).toHaveAttribute('aria-expanded', 'false');
		await more.click();
		await expect(rows).toHaveCount(total);
		await where.getByRole('button', { name: 'Show fewer' }).click();
		await expect(rows).toHaveCount(6);
	} finally {
		for (const place of places) await place.leave();
	}
});
