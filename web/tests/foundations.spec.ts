import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';
import { clearOfBars, fadedIn } from './bars';

// What every page shares: the menu, the bar along the top (search everything, the microphone's
// live sound), each person's own clock and units, and the player that follows you from page to page.

const DEMO = { name: process.env.WRENNIE_USER ?? 'demo', password: process.env.WRENNIE_PASSWORD ?? 'maple-lane' };

test.beforeEach(async ({ page }) => {
	const answer = await page.request.post('/api/v2/auth/login', { data: DEMO });
	expect(answer.ok(), 'signing in to the demo station').toBeTruthy();
});

/** Put the demo account's own choices back to none, whatever a test did. */
async function forgetChoices(page: Page) {
	const me = await (await page.request.get('/api/v2/auth/me')).json();
	await page.request.put('/api/v2/me/prefs', { data: { prefs: {} }, headers: { 'X-CSRF-Token': me.csrf } });
}
test.afterEach(async ({ page }) => {
	await page.unrouteAll({ behavior: 'ignoreErrors' }); // (an answer still on its way as a test ends is no fault)
	await forgetChoices(page);
});

async function settled(page: Page) {
	await page.waitForLoadState('networkidle', { timeout: 20_000 }).catch(() => {});
	await page.waitForTimeout(300);
}

async function openSearch(page: Page, isMobile: boolean) {
	if (isMobile) await page.getByRole('button', { name: 'Search' }).click();
	else await page.keyboard.press('Control+k');
	const box = page.getByRole('combobox', { name: /search/i });
	await expect(box).toBeFocused();
	return box;
}

test('search everything finds a bird, a day, a setting and what BirdNET-Pi called things', async ({ page, isMobile }) => {
	await page.goto('/');
	await settled(page);
	const results = page.getByRole('listbox', { name: 'Results' }); // the page behind may have lists of its own

	// A bird, by part of its name.
	let box = await openSearch(page, isMobile);
	await expect(results.getByRole('option').first()).toBeVisible(); // before typing: the way to the main pages
	await box.fill('cardinal');
	await expect(results.getByRole('option', { name: /Northern Cardinal/ })).toBeVisible();
	await clearOfBars(page); // (no button judged by the sliver of it showing beside a bar's)
	const axe = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']).analyze();
	expect(
		axe.violations.filter((v) => v.impact === 'serious' || v.impact === 'critical').map((v) => `${v.id}: ${v.nodes[0]?.target.join(' ')}`),
		'accessibility with search open'
	).toEqual([]);
	await page.keyboard.press('Enter');
	await expect(page).toHaveURL(/\/birds\/\d+$/);
	await expect(page.getByRole('dialog')).toBeHidden();

	// A day, in words.
	box = await openSearch(page, isMobile);
	await box.fill('yesterday');
	await expect(results.getByRole('option', { name: /Open this day in the Journal/ })).toBeVisible();
	await page.keyboard.press('Enter');
	await expect(page).toHaveURL(/\/journal\/\d{4}-\d{2}-\d{2}$/);

	// A setting: lands on its part of the page, which is marked for a moment.
	box = await openSearch(page, isMobile);
	await box.fill('minimum confidence');
	await expect(results.getByRole('option', { name: /Minimum score to count a bird/ })).toBeVisible();
	await page.keyboard.press('Enter');
	await expect(page).toHaveURL(/\/station\/settings\/detection#sure-title$/);
	await expect(page.locator('section.spotlight')).toContainText('Minimum score to count a bird');

	// What BirdNET-Pi called it: where it is now, and what was left out and why.
	box = await openSearch(page, isMobile);
	await box.fill('apprise');
	await expect(results.getByRole('option').first()).toContainText('Where alerts go'); // the best answer first
	await box.fill('SF_THRESH');
	await expect(results.getByRole('option').first()).toContainText('Which birds count');
	await box.fill('exclude_species_list');
	await expect(results.getByRole('option').first()).toContainText('Never listen for');
	await box.fill('web terminal');
	await expect(results.getByRole('option').first()).toContainText('Web Terminal'); // (before its old setting, WEBTERMINAL_URL)
	await expect(results.getByRole('option', { name: /^Web Terminal Not in Wrennie/ })).toBeVisible();

	// Arrow keys move; Esc closes.
	await box.fill('settings');
	const first = await box.getAttribute('aria-activedescendant');
	await page.keyboard.press('ArrowDown');
	expect(await box.getAttribute('aria-activedescendant')).not.toBe(first);
	await page.keyboard.press('Escape');
	await expect(page.getByRole('dialog')).toBeHidden();
});

test('your own clock and numbers apply at once and stay with your account', async ({ page }) => {
	await page.goto('/station/settings/account');
	await settled(page);
	const look = page.locator('#look');
	const sample = look.locator('.sample .mono');
	await expect(sample).toHaveText(/\d{1,2}:\d{2}\s[AP]M · 1,234\.5 · 70°F · 12 mph/); // Maple Lane is in the US

	await look.getByRole('group', { name: 'Clock' }).getByRole('button', { name: '24-hour' }).click();
	await look.getByRole('group', { name: 'Numbers' }).getByRole('button', { name: '1.234,5' }).click();
	await look.getByRole('group', { name: 'Temperature' }).getByRole('button', { name: '°C' }).click();
	await look.getByRole('group', { name: 'Wind' }).getByRole('button', { name: 'km/h' }).click();
	await expect(sample).toHaveText(/^\d{2}:\d{2} · 1\.234,5 · 21°C · 19 km\/h$/);
	await expect.poll(async () => (await (await page.request.get('/api/v2/me/prefs')).json()).prefs).toEqual({
		clock: '24',
		numbers: 'comma',
		temperature: 'c',
		wind: 'kmh'
	});

	// The same on another page, and after coming back fresh. (The page is a day the demo heard
	// birds on: today, or yesterday when the day has only just turned at the station.)
	const today: string = (await (await page.request.get('/api/v2/station')).json()).local_date;
	const heard: unknown[] = (await (await page.request.get(`/api/v2/days/${today}`)).json()).lanes;
	const day = heard.length ? today : new Date(Date.parse(`${today}T12:00:00Z`) - 86_400_000).toISOString().slice(0, 10);
	await page.goto(`/journal/${day}`);
	await settled(page);
	await expect(page.locator('.hour').first()).toHaveText('00:00');
	await page.goto('/station/settings/account');
	await settled(page);
	await expect(page.locator('#look .sample .mono')).toHaveText(/^\d{2}:\d{2} · 1\.234,5 · 21°C · 19 km\/h$/);

	// "The station's" goes back to following the station.
	await page.locator('#look').getByRole('group', { name: 'Clock' }).getByRole('button', { name: 'The station’s' }).click();
	await expect(page.locator('#look .sample .mono')).toHaveText(/[AP]M/);
});

test('the menu down the side shows whole in an ordinary window: nothing squashed, and no scrollbar', async ({ page, isMobile }) => {
	test.skip(isMobile, 'a phone has the bars along its top and its foot instead');
	await page.goto('/birds');
	await settled(page);
	const menu = page.locator('.sidebar nav');
	// The places to go, then what is waiting for you; and at the foot, how the station is doing,
	// which is also the way to its page.
	await expect(menu.locator('ul a .label')).toHaveText(['Today', 'Live', 'Journal', 'Birds', 'Insights', 'Review']);
	const station = (await (await page.request.get('/api/v2/station')).json()).name as string;
	const foot = menu.getByRole('link', { name: /Station$/ });
	await expect(foot).toContainText(station);
	await expect(foot.locator('.station-state')).not.toHaveText('');
	await expect(foot).toHaveAttribute('href', '/station');
	const measured = () =>
		menu.evaluate((nav) => {
			const tall = (q: string) => nav.querySelector(q)!.getBoundingClientRect().height;
			return {
				needs: nav.scrollHeight,
				has: nav.clientHeight,
				foot: nav.lastElementChild!.getBoundingClientRect().bottom,
				window: window.innerHeight,
				row: tall('ul a'),
				station: tall('.station')
			};
		});
	// A tall monitor, then the windows ordinary laptops give a browser: about 736 px on a 1080p screen
	// at 125%, 650 on 1366 × 768, 600 on 1080p at 150%. The menu is as designed in the tall ones and
	// a little closer together in the shortest.
	for (const height of [1000, 800, 790, 768, 736, 731, 730, 700, 650, 646, 645, 620, 600, 580]) {
		await page.setViewportSize({ width: 1366, height });
		const fit = await measured();
		expect(fit.needs, `no scrollbar in a window ${height} px tall`).toBeLessThanOrEqual(fit.has);
		expect(fit.foot, `the menu ends inside a window ${height} px tall`).toBeLessThanOrEqual(fit.window);
		// Nothing is flattened to make room: each part keeps a size that can be read and pressed.
		expect(fit.row, `a line of the menu in a window ${height} px tall`).toBeGreaterThanOrEqual(35);
		expect(fit.station, `the station, at the menu’s foot, in a window ${height} px tall`).toBeGreaterThanOrEqual(44);
		if (height >= 650) expect(fit.row, `a line of the menu, as designed, in a window ${height} px tall`).toBe(42);
	}
	// Search is in the bar along the top, where it is the same on every page. Its shortcut is drawn
	// as a key: tall enough to look like one in the box, and clear of its edges.
	const search = await page.locator('.topbar .search').evaluate((box) => ({
		box: box.getBoundingClientRect().height,
		key: box.querySelector('kbd')!.getBoundingClientRect().height
	}));
	expect(search.box, 'the search box').toBeGreaterThanOrEqual(44);
	expect(search.key, 'the shortcut’s outline').toBeGreaterThanOrEqual(21);
	expect(search.box - search.key, 'room above and below the shortcut').toBeGreaterThanOrEqual(14);
	// At its closest it still reads and can be pressed.
	await page.setViewportSize({ width: 1366, height: 600 });
	await fadedIn(page);
	const axe = await new AxeBuilder({ page }).include('.sidebar').withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']).analyze();
	expect(
		axe.violations.filter((v) => v.impact === 'serious' || v.impact === 'critical').map((v) => `${v.id}: ${v.nodes[0]?.target.join(' ')}`),
		'the menu at its closest'
	).toEqual([]);
});

test('the mark: the wren with Wrennie’s name beside it, forest on a light page and cream on a dark one, alone for the tab, and cream on the forest tile for the installed app', async ({ page, isMobile }) => {
	await page.emulateMedia({ colorScheme: 'light' });
	await page.goto('/');
	await settled(page);
	const brand = page.locator(isMobile ? '.mobilebar .brand' : '.sidebar .brand');
	const mark = brand.locator('svg.logo');
	await expect(mark).toBeVisible();
	// No tile on the site: the bird itself, at a size that can be seen, and whole.
	const box = (await mark.boundingBox())!;
	expect(Math.round(box.height), 'how tall the mark is').toBe(isMobile ? 30 : 32);
	expect(box.width / box.height, 'the whole drawing').toBeCloseTo(875 / 800, 1);
	// Its name is beside it, and the two are read aloud once, as the way home.
	await expect(page.getByRole('link', { name: 'Wrennie home' }).and(brand)).toBeVisible();
	if (isMobile) {
		await expect(brand.locator('.name')).toHaveText('Wrennie');
		// Under the name, the station's dot pulses, and nothing round it cuts its ring off.
		const clipped = await page.evaluate(() => {
			const dot = document.querySelector('.mobilebar .brand .pulse')!;
			for (let el = dot.parentElement; el && el.tagName !== 'HEADER'; el = el.parentElement) {
				if (getComputedStyle(el).overflowX !== 'visible' || getComputedStyle(el).overflowY !== 'visible') return true;
			}
			return false;
		});
		expect(clipped, 'nothing round the station’s dot cuts its pulse off').toBe(false);
	} else {
		// The name in its own lettering, about two thirds as tall as the bird, on the same line.
		const letters = (await brand.locator('svg.letters').boundingBox())!;
		expect(letters.height / box.height, 'the lettering beside the bird').toBeGreaterThan(0.6);
		expect(letters.x, 'the lettering starts after the bird').toBeGreaterThan(box.x + box.width);
		expect(Math.abs(letters.y + letters.height / 2 - (box.y + box.height / 2)), 'bird and lettering share a middle line').toBeLessThanOrEqual(2);
	}
	// It is drawn in one ink, which follows the theme: forest on cream, cream on the dark page.
	const ink = () => mark.evaluate((m) => getComputedStyle(m.querySelector('path')!).fill);
	expect(await ink(), 'forest on a light page').toBe('rgb(32, 61, 43)');
	await page.emulateMedia({ colorScheme: 'dark' });
	await expect.poll(ink, { message: 'cream on a dark page' }).toBe('rgb(244, 239, 227)');
	// The browser tab's icon: the bird alone, with no tile, forest or (in a dark browser) cream.
	const tab = await page.request.get('/favicon.svg');
	expect(tab.ok(), 'the tab’s icon').toBe(true);
	const icon = await tab.text();
	expect(icon, 'nothing behind the bird in the tab').not.toContain('<rect');
	expect(icon, 'forest in a light browser').toContain('#203d2b');
	expect(icon, 'its version for a dark browser').toContain('prefers-color-scheme: dark');
	// The installed app's icons are the cream bird on the forest tile.
	const tile = await (await page.request.get('/icons/icon.svg')).text();
	expect(tile, 'the installed app’s tile').toMatch(/<rect[^>]*fill="#203d2b"/);
	expect(tile, 'the bird on it').toContain('fill="#f4efe3"');
	const manifest = await (await page.request.get('/manifest.webmanifest')).json();
	expect({ name: manifest.name, theme: manifest.theme_color }).toEqual({ name: 'Wrennie', theme: '#203d2b' });
	for (const { src } of manifest.icons) expect((await page.request.get(src)).ok(), src).toBe(true);
	expect((await page.request.get('/icons/apple-touch-icon.png')).ok(), 'Apple’s icon').toBe(true);
});

test('the bars along the top and the foot of a phone read whatever shows through them', async ({ page, isMobile }) => {
	test.skip(!isMobile, 'a wide screen has the menu down the side, which nothing shows through');
	await page.goto('/birds');
	await settled(page);
	// The two bars are a little see-through, so whatever the page has behind them tints them. Their
	// small words must still read (4.5 to 1) with the darkest thing behind and with the lightest: a
	// heatmap's deepest green under the tabs was enough, once, to take a paler grey below that.
	const least = () =>
		page.evaluate(() => {
			const canvas = document.createElement('canvas');
			canvas.width = canvas.height = 1;
			const c = canvas.getContext('2d', { willReadFrequently: true })!;
			// A colour as it shows over something: painted, and read back.
			const shown = (colour: string, behind: string) => {
				c.fillStyle = behind;
				c.fillRect(0, 0, 1, 1);
				c.fillStyle = colour;
				c.fillRect(0, 0, 1, 1);
				return [...c.getImageData(0, 0, 1, 1).data].slice(0, 3);
			};
			const light = ([r, g, b]: number[]) => {
				const part = (v: number) => ((v /= 255) <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4);
				return 0.2126 * part(r) + 0.7152 * part(g) + 0.0722 * part(b);
			};
			const contrast = (a: number[], b: number[]) => {
				const [more, less] = [light(a), light(b)].sort((x, y) => y - x);
				return (more + 0.05) / (less + 0.05);
			};
			const worst = (words: string, bar: string) => {
				const ink = getComputedStyle(document.querySelector(words)!).color;
				const ground = getComputedStyle(document.querySelector(bar)!).backgroundColor;
				return Math.min(...['#000', '#fff'].map((behind) => contrast(shown(ink, behind), shown(ground, behind))));
			};
			return { tabs: worst('.tabbar a:not(.active) span', '.tabbar nav'), top: worst('.mobilebar .state', '.mobilebar header') };
		});
	for (const scheme of ['light', 'dark'] as const) {
		await page.emulateMedia({ colorScheme: scheme });
		await page.waitForTimeout(200);
		const found = await least();
		expect(found.tabs, `the tabs' words in the ${scheme} theme, at their worst`).toBeGreaterThanOrEqual(4.5);
		expect(found.top, `the station's name in the bar along the top, in the ${scheme} theme, at its worst`).toBeGreaterThanOrEqual(4.5);
	}
});

/**
 * The station is made to say that one of its birds was heard for the first time a few minutes ago
 * (the rest of what it says is its own), and this browser is a device that has never been shown a
 * new bird (the other tests start past that: playwright.config.ts).
 */
async function aNewBird(page: Page) {
	const station = await (await page.request.get('/api/v2/station')).json();
	const bird = (await (await page.request.get('/api/v2/species')).json()).items[0];
	const event = (await (await page.request.get(`/api/v2/events?species_id=${bird.species_id}&limit=1`)).json()).items[0];
	const heard = Date.now() - 5 * 60_000;
	await page.route('**/api/v2/now', async (route) => {
		const answer = await route.fetch();
		const now = await answer.json();
		const story = {
			kind: 'first_ever',
			title: `${bird.common_name} is new here`,
			body: 'This is the first time it’s been heard here.',
			sci_name: bird.sci_name,
			common_name: bird.common_name,
			utc_ms: heard,
			event_id: event.id
		};
		const news = { kind: 'first_ever', species_id: bird.species_id, sci_name: bird.sci_name, common_name: bird.common_name, utc_ms: heard };
		const rest = (list: { kind: string }[] | undefined) => (list ?? []).filter((s) => s.kind !== 'first_ever');
		await route.fulfill({ response: answer, json: { ...now, stories: [story, ...rest(now.stories)], news: [news, ...rest(now.news)] } });
	});
	await page.addInitScript(() => {
		if (sessionStorage.getItem('test.new-device')) return;
		localStorage.removeItem('wrennie.newbird.shown');
		sessionStorage.setItem('test.new-device', 'yes');
	});
	return { station, bird };
}

test('a bird new to the station is announced once on a device: a card in a corner, which is never in the way', async ({ page, isMobile }) => {
	const { station, bird } = await aNewBird(page);
	await page.goto('/birds');
	await settled(page);

	const card = page.getByRole('region', { name: 'A new bird', exact: true });
	await expect(card).toBeVisible();
	await expect(card).toContainText(`New for ${station.name}`);
	await expect(card.locator('.bird-name')).toHaveText(bird.common_name);
	// (Heard five minutes ago: "today", except in the first minutes after the station's midnight.)
	await expect(card).toContainText(/First heard (today|[A-Z][a-z]{2} \d{1,2}) at/);
	await expect(card.getByRole('link', { name: 'Meet it' })).toHaveAttribute('href', `/birds/${bird.species_id}`);
	// It is a card, not a dialog: it takes no focus, and the page under it still scrolls and answers.
	expect(await page.evaluate(() => !!document.activeElement?.closest('.moment')), 'the card took the focus').toBe(false);
	await expect(page.getByRole('dialog')).toHaveCount(0);
	// Whole inside the window, and on a phone clear of the tabs along the foot.
	const place = await page.evaluate(() => {
		const box = document.querySelector('.moment')!.getBoundingClientRect();
		const tabs = document.querySelector('.tabbar nav')?.getBoundingClientRect();
		return {
			inside: box.left >= 0 && box.top >= 0 && box.right <= innerWidth && box.bottom <= innerHeight,
			overTabs: !!tabs && tabs.height > 0 && box.bottom > tabs.top,
			wide: document.documentElement.scrollWidth > document.documentElement.clientWidth + 1
		};
	});
	expect(place, 'where the card sits').toEqual({ inside: true, overTabs: false, wide: false });
	await fadedIn(page);
	const axe = await new AxeBuilder({ page }).include('.moment').withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']).analyze();
	expect(
		axe.violations.filter((v) => v.impact === 'serious' || v.impact === 'critical').map((v) => `${v.id}: ${v.nodes[0]?.target.join(' ')}`),
		'the card reads and can be pressed'
	).toEqual([]);

	// Search opens over it (it steps aside for a dialog) and it is back when search closes.
	if (!isMobile) {
		await page.keyboard.press('Control+k');
		await expect(page.getByRole('combobox', { name: /search/i })).toBeFocused();
		await expect(card).toHaveCount(0);
		await page.keyboard.press('Escape');
		await expect(card).toBeVisible();
	}

	// Put away with its own button; and it was shown once: not on the next page, nor on a page
	// loaded afresh, though the news itself stays under the bell.
	await card.getByRole('button', { name: 'Close' }).click();
	await expect(card).toHaveCount(0);
	await page.goto('/journal');
	await settled(page);
	await expect(card).toHaveCount(0);
	await page.getByRole('button', { name: /^What’s new/ }).click();
	await expect(page.getByRole('group', { name: 'What’s new' })).toContainText(`${bird.common_name} is new here`);
});

test('the bell’s dot goes when its list is opened, and comes back only for something new', async ({ page }) => {
	const now = await (await page.request.get('/api/v2/now')).json();
	const station = await (await page.request.get('/api/v2/station')).json();
	const dayOf = (ms: number) => new Intl.DateTimeFormat('en-CA', { timeZone: station.timezone }).format(ms);
	// The day's own finding carries the time it is asked for: a later one each time, on the same day.
	let asked = 0;
	let returned: object[] = [];
	const from = Date.now();
	const step = dayOf(from + 60_000) === dayOf(from) ? 1000 : -1000;
	await page.route('**/api/v2/now', (route) => {
		asked += 1;
		const busy = { kind: 'busy', sci_name: null, common_name: null, title: 'A busy day so far', body: `${860 + asked} detections.`, utc_ms: from + asked * step, event_id: null };
		return route.fulfill({ json: { ...now, news: [], stories: [busy, ...returned] } });
	});
	await page.goto('/journal');
	await settled(page);
	const bell = page.getByRole('button', { name: /^What’s new/ });
	const dot = bell.locator('.pip');
	const list = page.getByRole('group', { name: 'What’s new' });
	await expect(dot).toBeVisible();
	await expect(bell).toHaveAccessibleName('What’s new: 1 since you last looked');

	// Opened: the list is asked for again, and the finding in it is still the one that was just read.
	const first = asked;
	await bell.click();
	await expect(list).toContainText(`${860 + first + 1} detections.`);
	await expect(dot).toHaveCount(0);
	await expect(bell).toHaveAccessibleName('What’s new');
	await expect(list.locator('.unread'), 'it keeps its mark in the open list').toHaveCount(1);

	// Nor does it come back when the list is closed, or on a page loaded afresh.
	await bell.click();
	await expect(list).toHaveCount(0);
	await expect(dot).toHaveCount(0);
	await page.reload();
	await settled(page);
	await expect(bell).toBeVisible();
	await expect(dot).toHaveCount(0);

	// Something new that arrives in the open list is read there; one that comes later has the dot back.
	const back = (sci: string, name: string) => ({ kind: 'back_after', sci_name: sci, common_name: name, title: `${name} returns`, body: 'After 20 days away.', utc_ms: from - 60_000, event_id: null });
	returned = [back('Turdus migratorius', 'American Robin')];
	await bell.click();
	await expect(list).toContainText('American Robin returns');
	await expect(dot).toHaveCount(0);
	await expect(list.locator('.unread')).toHaveCount(1);
	await bell.click();
	returned.push(back('Cyanocitta cristata', 'Blue Jay'));
	await page.reload();
	await settled(page);
	await expect(dot).toBeVisible();
	await expect(bell).toHaveAccessibleName('What’s new: 1 since you last looked');
});

test('on Today the headline is the new bird’s announcement: no card says it again, there or afterwards', async ({ page }) => {
	const { bird } = await aNewBird(page);
	await page.goto('/');
	await settled(page);
	const card = page.getByRole('region', { name: 'A new bird', exact: true });
	await expect(page.getByRole('heading', { level: 1 })).toHaveText('A new bird today.');
	await expect(page.getByRole('list', { name: 'Today’s news' }).getByRole('listitem').first()).toHaveText(`New bird ${bird.common_name}`);
	await page.waitForTimeout(800); // (the card would have had its bird's recording by now)
	await expect(card).toHaveCount(0);
	// Told on Today, the device has been told: the card doesn't rise on the next page either.
	await page.goto('/birds');
	await settled(page);
	await page.waitForTimeout(800);
	await expect(card).toHaveCount(0);
});

test('the microphone waits to be asked for, then starts and stops from any page by the button in the bar along the top (on Live, by the page’s own)', async ({ page, isMobile }) => {
	// A microphone made up for the page, so this is checked on a station served without its listening
	// engine too: the station is said to share one, and its sound is quiet that goes on arriving, a
	// quarter of a second at a time, for as long as the page listens. Nothing is asked of the
	// station's own.
	await page.route('**/api/v2/live', (route) =>
		route.fulfill({ json: { available: true, reason: null, sources: [{ index: 0, name: 'A made-up microphone', rate: 48_000 }] } })
	);
	await page.addInitScript(() => {
		const real = window.fetch.bind(window);
		window.fetch = (input: RequestInfo | URL, init?: RequestInit) => {
			const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
			if (!url.includes('/api/v2/live/audio')) return real(input, init);
			let timer: ReturnType<typeof setInterval> | undefined;
			const body = new ReadableStream<Uint8Array>({
				start(controller) {
					timer = setInterval(() => controller.enqueue(new Uint8Array(24_000)), 250);
					init?.signal?.addEventListener('abort', () => {
						clearInterval(timer);
						controller.error(new DOMException('The page stopped listening', 'AbortError'));
					});
				},
				cancel() {
					clearInterval(timer);
				}
			});
			return Promise.resolve(new Response(body, { headers: { 'X-Sample-Rate': '48000', 'X-Start-Utc-Ms': String(Date.now()), 'X-Preroll-Samples': '0' } }));
		};
	});
	// Every player of sound the page makes is counted, so "nothing started" is seen and not supposed.
	await page.addInitScript(() => {
		const Real = window.AudioContext;
		const made = { players: 0 };
		(window as unknown as { __sound: typeof made }).__sound = made;
		window.AudioContext = class extends Real {
			constructor(options?: AudioContextOptions) {
				super(options);
				made.players++;
			}
		};
	});
	const players = () => page.evaluate(() => (window as unknown as { __sound: { players: number } }).__sound.players);
	// The ways about: the menu down the side of a computer, the tabs along the foot of a phone.
	const menu = page.locator(isMobile ? '.tabbar' : '.sidebar');
	const toLive = menu.getByRole('link', { name: 'Live' });
	// The button is in the bar along the top, on a computer and on a phone; on Live, where the page
	// has its own, it steps aside (nothing says the same thing twice).
	const bar = page.locator(isMobile ? '.mobilebar' : '.topbar');
	const play = bar.getByRole('button', { name: 'Listen live' });
	const pause = bar.getByRole('button', { name: 'Stop listening' });
	// Live's own buttons for the sound, and the player at the foot (which is for recordings only).
	const listen = page.getByRole('main').getByRole('button', { name: 'Listen', exact: true });
	const stop = page.getByRole('main').getByRole('button', { name: 'Stop listening' });
	const player = page.getByRole('region', { name: 'Player' });

	// Opening Live starts nothing by itself: the page shows the microphone and offers Listen.
	await page.goto('/');
	await settled(page);
	await toLive.click();
	await expect(page).toHaveURL(/\/live$/);
	await expect(listen).toBeEnabled({ timeout: 15_000 }); // (its sound is arriving)
	await page.waitForTimeout(1200);
	await expect(stop).toHaveCount(0);
	await expect(play).toHaveCount(0);
	await expect(pause).toHaveCount(0);
	expect(await players(), 'no sound was started by opening Live from the menu').toBe(0);

	// The button is there on a page that isn't Live, and inside the window.
	await menu.getByRole('link', { name: 'Birds' }).click();
	await expect(page).toHaveURL(/\/birds$/);
	await settled(page);
	await expect(play).toBeVisible();
	await expect(player).toHaveCount(0); // (nothing has been asked to play: no player)
	const at = (await play.boundingBox())!;
	expect(at.width).toBeGreaterThanOrEqual(40);
	expect(at.x + at.width).toBeLessThanOrEqual(page.viewportSize()!.width);
	await fadedIn(page);
	const axe = await new AxeBuilder({ page })
		.include(isMobile ? '.mobilebar' : '.topbar')
		.withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'])
		.analyze();
	expect(
		axe.violations.filter((v) => v.impact === 'serious' || v.impact === 'critical').map((v) => `${v.id}: ${v.nodes[0]?.target.join(' ')}`),
		'the bar along the top, with its button for the microphone, reads and can be pressed'
	).toEqual([]);

	// "Listen live" is a button to listen with: the press makes the sound's player, where you are.
	await play.click();
	await expect.poll(players, { message: '"Listen live" asked for the sound' }).toBe(1);
	await page.waitForTimeout(1500); // (a browser that won't start sound says so only by never starting it)
	if (!(await pause.isVisible())) {
		// Nowhere for sound to go in this browser: the button goes on offering, and claims nothing.
		const sounds = await page.evaluate(async () => {
			const audio = new AudioContext();
			await Promise.race([audio.resume(), new Promise((done) => setTimeout(done, 1500))]);
			const running = audio.state === 'running';
			await audio.close();
			return running;
		});
		expect(sounds, 'sound can start in this browser, yet the button did not play').toBe(false);
		await expect(play).toBeVisible();
		await expect(player).toHaveCount(0);
		return;
	}
	// Playing, without having left the page. The button in the bar along the top says so, and is
	// the one that stops it. Nothing is put along the foot of the page for the microphone: a bar
	// there, for a sound with nothing in it to scrub or skip, only took room from the page (its
	// owner's word). The player at the foot is for recordings.
	await expect(page).toHaveURL(/\/birds$/);
	await expect(pause).toBeVisible();
	await expect(player).toHaveCount(0);
	await expect(page.locator('.playerbar')).toHaveCount(0);

	// It carries on from page to page, and is stopped and started again wherever you are.
	await menu.getByRole('link', { name: 'Journal' }).click();
	await expect(page).toHaveURL(/\/journal/);
	await expect(pause).toBeVisible();
	await expect(player).toHaveCount(0);
	await pause.click();
	await expect(play).toBeVisible();
	await play.click();
	await expect(pause).toBeVisible();

	// On Live the page itself is the microphone's player: its own button says it in words, and the
	// bar's button steps aside.
	await toLive.click();
	await expect(page).toHaveURL(/\/live$/);
	await expect(stop).toBeVisible();
	await expect(player).toHaveCount(0);
	await expect(stop).toHaveAttribute('title', /station itself keeps listening/);
	await expect(pause).toHaveCount(0);
	await stop.click();
	await expect(listen).toBeVisible();
	await expect(play).toHaveCount(0);
	// ...and Listen, pressed, starts it again; away from Live, the bar's button has it.
	await listen.click();
	await expect(stop).toBeVisible();
	await menu.getByRole('link', { name: 'Birds' }).click();
	await expect(pause).toBeVisible();
	await pause.click();
	await expect(play).toBeVisible();
});

test('the microphone waits to be asked for, and keeps playing from page to page', async ({ page, isMobile }) => {
	const live = await (await page.request.get('/api/v2/live')).json();
	test.skip(!live.available, 'this station is served without its listening engine (no live audio)');
	const menu = page.locator(isMobile ? '.tabbar' : '.sidebar');
	const toLive = menu.getByRole('link', { name: 'Live' });
	const bar = page.locator(isMobile ? '.mobilebar' : '.topbar');
	const play = bar.getByRole('button', { name: 'Listen live' });
	const pause = bar.getByRole('button', { name: 'Stop listening' });
	// Live's own buttons for the sound (the one that stops it says in its tooltip that the station
	// itself keeps listening), and the player at the foot (which is for recordings only).
	const listen = page.getByRole('main').getByRole('button', { name: 'Listen', exact: true });
	const stop = page.getByRole('main').getByRole('button', { name: 'Stop listening' });
	const player = page.getByRole('region', { name: 'Player' });

	// Opening Live starts nothing by itself: the microphone is shown, and Listen is offered.
	await page.goto('/');
	await toLive.click();
	await expect(page).toHaveURL(/\/live$/);
	await expect(listen).toBeEnabled({ timeout: 30_000 });
	await page.waitForTimeout(1500);
	await expect(stop).toHaveCount(0);
	await expect(play).toHaveCount(0); // (on Live the page's own button is the one)

	// Listen starts it, and stops it.
	await listen.click();
	await expect(stop).toBeVisible();
	await stop.click();
	await expect(listen).toBeVisible();

	// "Listen live" in the bar along the top is a button to listen with: on Today, the sound
	// starts where you are, and the button turns into the one that stops it. No bar is put along
	// the foot of the page for it.
	await menu.getByRole('link', { name: 'Today' }).click();
	await expect(page).toHaveURL(/\/$/);
	await play.click();
	await expect(pause).toBeVisible({ timeout: 30_000 });
	await expect(player).toHaveCount(0);

	// On other pages it carries on, with the bar's button to stop it and start it again.
	await menu.getByRole('link', { name: 'Birds' }).click();
	await expect(pause).toBeVisible();
	await expect(player).toHaveCount(0);
	await menu.getByRole('link', { name: 'Journal' }).click();
	await pause.click();
	await expect(play).toBeVisible();
	await play.click();
	await expect(pause).toBeVisible();
	await expect(page).toHaveURL(/\/journal/);
	await pause.click();
	await expect(play).toBeVisible();

	// Back on Live by the menu, it is still off; and stopped there, it stays stopped.
	await toLive.click();
	await expect(page).toHaveURL(/\/live$/);
	await expect(listen).toBeEnabled({ timeout: 30_000 });
	await page.waitForTimeout(1500);
	await expect(stop).toHaveCount(0);
	await listen.click();
	await expect(stop).toBeVisible();
	await stop.click();
	await expect(listen).toBeVisible();
	await page.waitForTimeout(1500);
	await expect(stop).toHaveCount(0);
	await expect(listen).toBeVisible();
});

test('a row that slides sideways never slides up and down', async ({ page }) => {
	// The tabs of Insights, Review and a bird's page, and the rows of filters on a phone, scroll
	// sideways where the window is narrow. They used to scroll up and down by a pixel as well,
	// under a wheel, and on an iPhone a finger dragged them up and down by far more than that: the
	// tabs hung a pixel over the row's edge. Nothing that slides sideways may be moved up and down:
	// the Journal's week and timeline and the grids of Insights neither.
	const species = await (await page.request.get('/api/v2/species')).json();
	const bird = species.items[0].species_id;
	for (const path of ['/insights', '/insights/seasons', '/review', '/review/answers', `/birds/${bird}`, '/birds', '/recordings', '/journal']) {
		await page.goto(path);
		await settled(page);
		const rows = await page.evaluate(() =>
			[...document.querySelectorAll<HTMLElement>('main *')]
				.filter((el) => {
					const style = getComputedStyle(el);
					return (style.overflowX === 'auto' || style.overflowX === 'scroll') && el.clientHeight > 0;
				})
				.map((el) => {
					el.scrollTop = 5;
					const moved = el.scrollTop;
					el.scrollTop = 0;
					// (No taller inside than out, and closed to a finger that way: an iPhone lets a row with
					// a single pixel to spare be dragged a long way.)
					const open = getComputedStyle(el).overflowY !== 'hidden' && getComputedStyle(el).overflowY !== 'clip';
					return { what: `${el.tagName.toLowerCase()}.${String(el.className).split(' ')[0]}`, taller: el.scrollHeight - el.clientHeight, moved, open };
				})
		);
		if (['/insights', '/review', `/birds/${bird}`].includes(path)) expect(rows.some((r) => r.what.endsWith('.tabs')), `${path} has its tabs`).toBe(true);
		expect(
			rows.filter((r) => r.taller > 0 || r.moved > 0 || r.open),
			`rows that can be moved up and down on ${path}`
		).toEqual([]);
	}
});

test('a forgotten password: the sign-in page leads to what to do about it', async ({ page, browser }) => {
	// Someone who can't sign in is told what to do in plain steps, on a page of its own that needs
	// no signing in: most often the station is theirs, and they set the new password themselves.
	await page.goto('/');
	const stranger = await browser.newContext({ baseURL: new URL(page.url()).origin, viewport: page.viewportSize() ?? undefined });
	try {
		const out = await stranger.newPage();
		await out.goto('/login');
		await expect(out.getByText('Someone who runs the station')).toHaveCount(0);
		await out.getByRole('link', { name: 'How to set a new one' }).click();
		await expect(out).toHaveURL(/\/login\/forgot$/);
		await expect(out.getByRole('heading', { name: 'Forgot your password?' })).toBeVisible();
		// Their own station first, with the very command; then being let back in by whoever runs it.
		const headings = await out.getByRole('heading', { level: 2 }).allInnerTexts();
		expect(headings).toEqual(['If this is your station', 'If someone else runs it']);
		await expect(out.locator('.command code')).toHaveText('sudo wrennie user passwd YOUR-NAME');
		await expect(out.getByRole('button', { name: 'Copy' })).toBeVisible();
		await expect(out.getByText('New password', { exact: true })).toBeVisible();
		// (It stays put: nobody is sent back to sign in for having opened it.)
		await out.waitForTimeout(600);
		await expect(out).toHaveURL(/\/login\/forgot$/);
		const wide = await out.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
		expect(wide, 'nothing runs off the side').toBeLessThanOrEqual(1);
		await fadedIn(out);
		const axe = await new AxeBuilder({ page: out }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']).analyze();
		expect(axe.violations.filter((v) => v.impact === 'serious' || v.impact === 'critical').map((v) => `${v.id}: ${v.nodes[0]?.target.join(' ')}`)).toEqual([]);
		await out.getByRole('link', { name: 'Back to signing in' }).click();
		await expect(out).toHaveURL(/\/login(\?|$)/);
		await expect(out.getByRole('button', { name: 'Sign in' })).toBeVisible();
	} finally {
		await stranger.close();
	}
});
