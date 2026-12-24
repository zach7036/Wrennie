import { expect, test, type Page } from '@playwright/test';

// A bird that has a photo is shown by its photo wherever it appears, however many times on one
// page, in a browser that has never seen it before. A bird without one is shown by a plain tile with
// Wrennie's mark (the same for every bird, never a drawing of it), which says so while a photo is
// still on its way.
// The photos here are made up in the test (one pixel each): nothing is asked of the station's own
// photos, which a demo may not have, and nothing leaves this machine.

const DEMO = { name: process.env.WRENNIE_USER ?? 'demo', password: process.env.WRENNIE_PASSWORD ?? 'maple-lane' };
const PIXEL = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==', 'base64');

test.beforeEach(async ({ page }) => {
	const answer = await page.request.post('/api/v2/auth/login', { data: DEMO });
	expect(answer.ok(), 'signing in to the demo station').toBeTruthy();
});

async function settled(page: Page) {
	await page.waitForLoadState('networkidle', { timeout: 20_000 }).catch(() => {});
	await page.waitForTimeout(300);
}

/** The bird pictures in the window now: how many show a photo, the mark in its place, or are still loading one. */
const pictures = (page: Page) =>
	page.evaluate(() => {
		const seen = { photos: 0, marks: 0, waiting: 0 };
		for (const plate of document.querySelectorAll<HTMLElement>('.plate')) {
			const box = plate.getBoundingClientRect();
			if (!plate.offsetParent || box.bottom <= 0 || box.top >= window.innerHeight) continue;
			const photo = plate.querySelector('img.photo');
			if (!photo) seen.marks++;
			else if (photo.classList.contains('ready')) seen.photos++;
			else seen.waiting++;
		}
		return seen;
	});

test('a bird with a photo is shown by its photo, wherever and however often it appears', async ({ page }) => {
	const list = await (await page.request.get('/api/v2/species')).json();
	const birds: { species_id: number; sci_name: string }[] = list.items;
	test.skip(!birds.length, 'no bird has been heard here yet');
	const credit = { v: 1, title: 'A test’s photo', source_url: 'https://example.org/photo', author: 'A test', license: 'CC0', license_url: null, width: 1, height: 1 };
	// (Birds that wait for a yes aren't on that list, and their recordings are shown all the same.)
	const recorded: typeof birds = (await (await page.request.get('/api/v2/recordings?limit=100')).json()).items;
	const items = Object.fromEntries([...birds, ...recorded].map((b) => [b.sci_name, { id: b.species_id, ...credit }]));
	await page.route('**/api/v2/photos', (route) => route.fulfill({ json: { enabled: true, items } }));
	await page.route(/\/api\/v2\/species\/\d+\/photo\?/, (route) => route.fulfill({ contentType: 'image/png', body: PIXEL }));

	// Today shows the bird last heard twice or more (large, in the day's list, in a story); the Journal
	// and the recordings show one bird many times over.
	for (const path of ['/', '/journal', '/birds', '/recordings']) {
		await page.goto(path);
		await settled(page);
		await expect.poll(async () => (await pictures(page)).waiting, { message: `pictures still waiting for their photo on ${path}` }).toBe(0);
		const seen = await pictures(page);
		expect(seen.marks, `pictures without a photo on ${path}, where every bird has one`).toBe(0);
		if (path === '/birds') expect(seen.photos, 'the birds’ pictures').toBeGreaterThan(0);
	}
});

test('a photo’s frame trims only plain background: a crest is never cut, and a busy photo is shown whole', async ({ page }) => {
	const list = await (await page.request.get('/api/v2/species')).json();
	const birds: { species_id: number; sci_name: string }[] = list.items;
	test.skip(!birds.length, 'no bird has been heard here yet');
	// Two photos made up here, taller than any picture in the app: a red bird with a pointed crest,
	// on a plain ground, and the same bird on a ground that is busy to every edge.
	await page.goto('/manifest.webmanifest'); // (a page of the app's own, to draw on)
	const drawn = (busy: boolean) =>
		page.evaluate((busy) => {
			const canvas = document.createElement('canvas');
			canvas.width = 600;
			canvas.height = 800;
			const g = canvas.getContext('2d')!;
			g.fillStyle = '#a9bccb';
			g.fillRect(0, 0, 600, 800);
			if (busy)
				for (let y = 0; y < 800; y += 40)
					for (let x = 0; x < 600; x += 40) {
						g.fillStyle = `hsl(${(x * 7 + y * 13) % 360} 45% ${30 + (((x + y) / 40) % 5) * 10}%)`;
						g.fillRect(x, y, 40, 40);
					}
			g.fillStyle = '#c3272b';
			g.beginPath();
			g.ellipse(300, 480, 110, 170, 0, 0, 7); // its body
			g.fill();
			g.beginPath();
			g.arc(300, 290, 70, 0, 7); // its head
			g.fill();
			g.beginPath();
			g.moveTo(270, 245); // its crest, to a point
			g.lineTo(330, 245);
			g.lineTo(300, 120);
			g.fill();
			return canvas.toDataURL('image/png').split(',')[1];
		}, busy);
	/** Where the bird is in the photo, as fractions of it: the tip of its crest to its foot. */
	const BIRD = { top: 120 / 800, bottom: 650 / 800, left: 190 / 600, right: 410 / 600 };

	for (const busy of [false, true]) {
		const body = Buffer.from(await drawn(busy), 'base64');
		// (A photo is studied once and remembered by its version: the second photo is another version.)
		const credit = { v: busy ? 2 : 1, title: 'A test’s photo', source_url: 'https://example.org/photo', author: 'A test', license: 'CC0', license_url: null, width: 600, height: 800 };
		const items = Object.fromEntries(birds.map((b) => [b.sci_name, { id: b.species_id, ...credit }]));
		await page.unrouteAll({ behavior: 'wait' });
		await page.route('**/api/v2/photos', (route) => route.fulfill({ json: { enabled: true, items, waiting: [] } }));
		await page.route(/\/api\/v2\/species\/\d+\/photo\?/, (route) => route.fulfill({ contentType: 'image/png', body }));
		// Today's large picture, the Display's, the Birds page's cards, and a bird's own page.
		for (const path of ['/', '/display', '/birds', `/birds/${birds[0].species_id}`]) {
			await page.goto(path);
			await settled(page);
			await expect.poll(async () => (await pictures(page)).waiting, { message: `pictures still waiting for their photo on ${path}` }).toBe(0);
			await page.waitForTimeout(400); // (a photo is studied, then framed)
			const seen = await page.evaluate((BIRD) => {
				const out = { large: 0, cut: 0, whole: 0, stretched: 0 };
				for (const plate of document.querySelectorAll<HTMLElement>('.plate')) {
					const img = plate.querySelector('img.photo.ready');
					if (!img || !plate.offsetParent) continue;
					const p = plate.getBoundingClientRect();
					const i = img.getBoundingClientRect();
					if (Math.abs(i.width / i.height - 0.75) > 0.01) out.stretched++;
					// (The smallest pictures, a list's round ones, are filled from around the bird's head.)
					if (Math.min(p.width, p.height) <= 72) continue;
					out.large++;
					const top = i.top + BIRD.top * i.height;
					const bottom = i.top + BIRD.bottom * i.height;
					const left = i.left + BIRD.left * i.width;
					const right = i.left + BIRD.right * i.width;
					if (top < p.top - 0.5 || bottom > p.bottom + 0.5 || left < p.left - 0.5 || right > p.right + 0.5) out.cut++;
					if (i.top >= p.top - 0.5 && i.bottom <= p.bottom + 0.5 && i.left >= p.left - 0.5 && i.right <= p.right + 0.5) out.whole++;
				}
				return out;
			}, BIRD);
			const what = `${busy ? 'the busy photo' : 'the photo on a plain ground'} on ${path}`;
			expect(seen.large, `large pictures showing ${what}`).toBeGreaterThan(0);
			expect(seen.cut, `pictures that cut the bird in ${what}`).toBe(0);
			expect(seen.stretched, `pictures that stretch ${what}`).toBe(0);
			// Nothing of a busy photo is plain enough to trim: all of it is in each picture.
			if (busy) expect(seen.whole, `pictures showing all of ${what}`).toBe(seen.large);
		}
	}
});

test('a bird without a photo is shown by a plain tile with Wrennie’s mark, the same for every bird', async ({ page }) => {
	// Photos on, but none found for any bird: the mark on each tile, with nothing left empty.
	await page.route('**/api/v2/photos', (route) => route.fulfill({ json: { enabled: true, items: {}, waiting: [] } }));
	await page.goto('/birds');
	await settled(page);
	const seen = await pictures(page);
	test.skip(seen.marks + seen.photos + seen.waiting === 0, 'no bird has been heard here yet');
	expect(seen).toEqual({ photos: 0, marks: seen.marks, waiting: 0 });
	expect(seen.marks).toBeGreaterThan(0);
	await expect(page.locator('.plate svg.mark').first()).toBeVisible();
	// The mark and nothing else is drawn there, and it is still: no photo is on its way.
	expect(await page.locator('.plate svg:not(.mark)').count(), 'a drawing of the bird').toBe(0);
	expect(await page.locator('.plate.coming').count(), 'tiles saying a photo is on its way').toBe(0);
	const marks = await page.locator('.plate svg.mark').evaluateAll((all) => new Set(all.map((mark) => mark.innerHTML)).size);
	expect(marks, 'one mark, the same on every tile').toBe(1);
});

test('a bird’s page: the photo is changed from the round button beside Share, and nothing is written over the photo', async ({ page }) => {
	const list = await (await page.request.get('/api/v2/species')).json();
	const bird: { species_id: number; sci_name: string; common_name: string } | undefined = list.items[0];
	test.skip(!bird, 'no bird has been heard here yet');
	const credit = { v: 1, title: 'A test’s photo', source_url: 'https://example.org/photo', author: 'A test', license: 'CC0', license_url: null, width: 1, height: 1 };
	// The station's answers are made up here: nothing of its own photos is changed.
	let has = true;
	const asked: string[] = [];
	await page.route('**/api/v2/photos', (route) =>
		route.fulfill({ json: { enabled: true, items: has ? { [bird!.sci_name]: { id: bird!.species_id, ...credit } } : {}, waiting: [] } })
	);
	await page.route(/\/api\/v2\/species\/\d+\/photo(\?.*)?$/, (route) => {
		if (route.request().method() !== 'POST') return route.fulfill({ contentType: 'image/png', body: PIXEL });
		const action: string = route.request().postDataJSON().action;
		asked.push(action);
		has = action !== 'drawing';
		return route.fulfill({
			json: has ? { status: 'ok', same: action === 'another', photo: { id: bird!.species_id, ...credit } } : { status: 'drawing', same: false, photo: null }
		});
	});
	await page.goto(`/birds/${bird!.species_id}`);
	await settled(page);

	// Nothing is written over the photo, which is as clear as the one on Today ("Wrong photo?" used
	// to sit on it, and then whose it is). Whose it is, and its licence, are a line of words under
	// what is written about the bird, where the credit for those words is.
	await expect(page.getByText('Wrong photo?')).toHaveCount(0);
	const photo = page.locator('.hero-photo');
	await expect(photo.locator('img.photo.ready')).toBeVisible();
	await expect(photo).toHaveText('');
	const whose = page.locator('.hero-text .credit-line');
	await expect(whose).toHaveText(/^Photo: A test · CC0 · Wikimedia Commons$/);
	await expect(whose.getByRole('link', { name: 'Wikimedia Commons' })).toHaveAttribute('href', 'https://example.org/photo');
	// The way to another photo, or none, is one of the round buttons beside Share.
	const change = page.getByRole('button', { name: 'Change the photo' });
	await expect(change).toBeVisible();
	const share = (await page.getByRole('button', { name: `Share ${bird!.common_name}` }).boundingBox())!;
	const at = (await change.boundingBox())!;
	expect(Math.abs(at.y - share.y), 'it stands in the row of round buttons').toBeLessThanOrEqual(1);
	expect(at.width).toBe(share.width);
	await change.click();
	const menu = page.getByRole('group', { name: 'The photo' });
	await expect(menu.getByRole('button')).toHaveText(['Show another photo', 'Show no photo']);
	// Both choices are in full view: nothing around the button cuts them off. (The dark panel
	// the button stands in hides whatever hangs past its edge.)
	await page.waitForTimeout(250); // (they rise into place)
	const cut = await menu.evaluate((el) => {
		const box = el.getBoundingClientRect();
		for (let up = el.parentElement; up; up = up.parentElement) {
			if (getComputedStyle(up).overflow === 'visible') continue;
			const edge = up.getBoundingClientRect();
			if (box.top < edge.top - 0.5 || box.bottom > edge.bottom + 0.5 || box.left < edge.left - 0.5 || box.right > edge.right + 0.5) return up.className || up.tagName;
		}
		return box.top < 0 || box.bottom > innerHeight || box.left < 0 || box.right > innerWidth ? 'the window' : '';
	});
	expect(cut, 'the photo’s choices are cut off').toBe('');
	// Another photo: where there is no other, it says so.
	await menu.getByRole('button', { name: 'Show another photo' }).click();
	await expect(menu).toHaveCount(0);
	await expect(page.getByText(`That’s the only freely licensed photo of the ${bird!.common_name} Wrennie could find.`)).toBeVisible();
	// No photo: then the same button offers to find one again.
	await change.click();
	await menu.getByRole('button', { name: 'Show no photo' }).click();
	await expect(menu).toHaveCount(0);
	await change.click();
	await expect(menu.getByRole('button')).toHaveText(['Find a photo']);
	expect(asked).toEqual(['another', 'drawing']);
});

test('a photo still to be looked for is shown as on its way, and appears by itself', async ({ page }) => {
	const list = await (await page.request.get('/api/v2/species')).json();
	const birds: { species_id: number; sci_name: string; common_name: string }[] = list.items;
	test.skip(birds.length < 2, 'fewer than two birds have been heard here');
	const [first, second] = birds;
	const credit = { v: 1, title: 'A test’s photo', source_url: 'https://example.org/photo', author: 'A test', license: 'CC0', license_url: null, width: 1, height: 1 };
	// The station hasn't looked for the first bird's photo yet; it has for the second, and found none.
	let found = false;
	await page.route('**/api/v2/photos', (route) =>
		route.fulfill({
			json: found
				? { enabled: true, items: { [first.sci_name]: { id: first.species_id, ...credit } }, waiting: [] }
				: { enabled: true, items: {}, waiting: [first.sci_name] }
		})
	);
	await page.route(/\/api\/v2\/species\/\d+\/photo\?/, (route) => route.fulfill({ contentType: 'image/png', body: PIXEL }));
	await page.clock.install();
	await page.goto('/birds');
	await settled(page);
	const card = (name: string) => page.locator('article.bird').filter({ has: page.getByText(name, { exact: true }) }).first();
	await expect(card(first.common_name).locator('.plate')).toHaveClass(/coming/);
	await expect(card(first.common_name).locator('svg.mark')).toBeVisible();
	await expect(card(second.common_name).locator('.plate')).not.toHaveClass(/coming/);
	await expect(card(second.common_name).locator('svg.mark')).toBeVisible();
	// The station finds it: the app looks again within a quarter of a minute, with no reload.
	found = true;
	await page.clock.fastForward(16_000);
	await expect(card(first.common_name).locator('img.photo.ready')).toBeVisible();
	await expect(card(first.common_name).locator('.plate')).not.toHaveClass(/coming/);
	await expect(card(first.common_name).locator('svg.mark')).toHaveCount(0);
});
