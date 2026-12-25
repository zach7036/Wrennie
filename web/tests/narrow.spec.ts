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

test('a page shorter than a phone’s window starts right under the bar, like any other', async ({ page, isMobile }) => {
	test.skip(!isMobile, 'a wide window has no bar over its pages');
	expect((await page.request.post('/api/v2/auth/login', { data: DEMO })).ok(), 'signing in to the demo station').toBeTruthy();
	// (The room left over was shared out between the bar and the page, which stood lower for it.)
	const under = async (path: string) => {
		await page.goto(path);
		await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
		await page.waitForTimeout(400);
		return page.evaluate(() => Math.round(document.querySelector('main')!.getBoundingClientRect().top - document.querySelector('.mobilebar')!.firstElementChild!.getBoundingClientRect().bottom));
	};
	expect(await under('/more')).toBe(await under('/recordings'));
});
