import { expect, test } from '@playwright/test';

const DEMO = { name: process.env.WRENNIE_USER ?? 'demo', password: process.env.WRENNIE_PASSWORD ?? 'maple-lane' };

// A window between a laptop's and a tablet's: three cards side by side leave each little room, and
// nothing in one may run out of it or over what is beside it. (Found taking pictures at 1120 wide.)
test('cards side by side hold what is in them, in a narrower window', async ({ page }, info) => {
	test.skip(info.project.name !== 'desktop', 'sets its own window size');
	expect((await page.request.post('/api/v2/auth/login', { data: DEMO })).ok(), 'signing in to the demo station').toBeTruthy();
	for (const width of [1010, 1120, 1190, 1280]) {
		await page.setViewportSize({ width, height: 800 });
		await page.goto('/insights/seasons');
		await expect(page.locator('.bird-line').first()).toBeVisible();
		const out = await page.locator('.three .panel').evaluateAll((panels) =>
			panels.flatMap((panel) => {
				const edge = panel.getBoundingClientRect().right - 8;
				return [...panel.querySelectorAll('.bird-line *')].filter((e) => e.getBoundingClientRect().right > edge).map((e) => e.textContent?.trim().slice(0, 40));
			})
		);
		expect(out, `Seasons, ${width} wide`).toEqual([]);
		await page.goto('/birds');
		await expect(page.locator('.bird .nums').first()).toBeVisible();
		const over = await page.locator('.bird .foot').evaluateAll((feet) =>
			feet.flatMap((foot) => {
				const bars = foot.querySelector('.year')?.getBoundingClientRect();
				return [...foot.querySelectorAll('.nums span, .mark')].filter((e) => bars && e.getBoundingClientRect().right > bars.left && e.getBoundingClientRect().bottom > bars.top && e.getBoundingClientRect().top < bars.bottom).map((e) => e.textContent?.trim());
			})
		);
		expect(over, `Birds, ${width} wide`).toEqual([]);
	}
});
