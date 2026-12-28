import { expect, test, type Page } from '@playwright/test';

// Open-Meteo gives its weather away for being named, with a link, beside it. A station's own weather
// station needs no such line. The weather is made up for the page: nothing on the station changes.

const DEMO = { name: process.env.WRENNIE_USER ?? 'demo', password: process.env.WRENNIE_PASSWORD ?? 'maple-lane' };

test.beforeEach(async ({ page }) => {
	const answer = await page.request.post('/api/v2/auth/login', { data: DEMO });
	expect(answer.ok(), 'signing in to the demo station').toBeTruthy();
});

const credit = (page: Page) => page.getByRole('link', { name: 'Open-Meteo.com' });

for (const theirs of [1, 0]) {
	test(`weather ${theirs ? 'from Open-Meteo names it, with a link' : 'measured at the station names nobody'}`, async ({ page }) => {
		const hour = { temp_c: 14.5, condition_code: 2, is_day: 1, wind_ms: 3, open_meteo: theirs };
		await page.route('**/api/v2/station', async (route) => {
			if (route.request().method() !== 'GET') return route.fallback();
			const real = await (await route.fetch()).json();
			return route.fulfill({ json: { ...real, weather: { ...hour, own: !theirs } } });
		});
		await page.route(/\/api\/v2\/days\/[\d-]+$/, async (route) => {
			const answer = await route.fetch();
			const real = await answer.json().catch(() => null);
			if (!real || !Array.isArray(real.weather)) return route.fulfill({ response: answer });
			return route.fulfill({ json: { ...real, weather: [8, 9, 10].map((h) => ({ ...hour, hour: h })) } });
		});
		const event = (await (await page.request.get('/api/v2/events?limit=1&counted=true')).json()).items[0];
		await page.route(`**/api/v2/detections/${event.id}`, async (route) => {
			if (route.request().method() !== 'GET') return route.fallback();
			const real = await (await route.fetch()).json();
			return route.fulfill({ json: { ...real, weather: hour } });
		});

		for (const [path, there] of [
			['/', 'main h1'],
			[`/journal/${event.local_date}`, 'main h1'],
			[`/detections/${event.id}`, 'main h1'],
			['/display', '.display .where']
		]) {
			await page.goto(path);
			await expect(page.locator(there).first(), path).toBeVisible();
			await page.waitForLoadState('networkidle', { timeout: 10_000 }).catch(() => {});
			if (theirs) {
				await expect(credit(page), `named at ${path}`).toHaveCount(1);
				await expect(credit(page)).toHaveAttribute('href', 'https://open-meteo.com/');
				await credit(page).scrollIntoViewIfNeeded();
				await expect(credit(page), `seen at ${path}`).toBeVisible();
				if (process.env.WRENNIE_SHOTS) await page.screenshot({ path: `${process.env.WRENNIE_SHOTS}/${test.info().project.name}${path.replace(/\W+/g, '-')}.png` });
			} else await expect(credit(page), `nobody named at ${path}`).toHaveCount(0);
		}
	});
}
