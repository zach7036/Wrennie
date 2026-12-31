import { expect, test, type Page } from '@playwright/test';
import { degrees, pair, problems, signDoubt } from '../src/lib/place';

const DEMO = { name: process.env.WRENNIE_USER ?? 'demo', password: process.env.WRENNIE_PASSWORD ?? 'maple-lane' };

// The station's location: how the two numbers are read, and what happens to one that can't be.
test.describe('reading a location', () => {
	test.skip(({ isMobile, colorScheme }) => isMobile || colorScheme === 'dark', 'the same everywhere');

	test('however it is written or copied', () => {
		for (const text of ['41.8781', ' 41.8781 ', '+41.8781', '41,8781', '41.8781°', '41.8781° N', '41.8781 n', 'N 41.8781°', '(41.8781)'])
			expect(degrees(text, 'latitude'), text).toBe(41.8781);
		for (const text of ['-87.6298', '−87.6298', '–87.6298', '- 87.6298', '87.6298 W', '87,6298° W', 'W87.6298', '-87.6298° W'])
			expect(degrees(text, 'longitude'), text).toBe(-87.6298);
		expect(degrees('41°52\'41"N', 'latitude')).toBeCloseTo(41.878056, 5);
		expect(degrees('87° 37′ 47.3″ W', 'longitude')).toBeCloseTo(-87.629806, 5);
		expect(degrees('-0° 30\'', 'latitude')).toBe(-0.5);
		expect([degrees('', 'latitude'), degrees('  ', 'longitude'), degrees('0', 'latitude')]).toEqual([null, null, 0]);
		for (const text of ['abc', '41.8781 E', '95', '-91', '41.87.81', '4 1.8781.2', '1e3', '41°70\'', 'NaN', '-'])
			expect(degrees(text, 'latitude'), text).toBeUndefined();
		expect(degrees('181', 'longitude')).toBeUndefined();
		// A sign and a letter that say opposite things: nobody can tell which was meant.
		for (const text of ['-41.8781 N', '−41.8781° N', 'N -41.8781', '+41.8781 S', '-41°52\'41"N']) expect(degrees(text, 'latitude'), text).toBeUndefined();
		for (const text of ['-87.6298 E', '+87.6298 W']) expect(degrees(text, 'longitude'), text).toBeUndefined();
		expect([degrees('+41.8781 N', 'latitude'), degrees('-41.8781 S', 'latitude')]).toEqual([41.8781, -41.8781]);
	});

	test('both numbers pasted into one box go into the two', () => {
		const chicago = { latitude: '41.8781', longitude: '-87.6298' };
		for (const text of ['41.8781, -87.6298', '41.8781,-87.6298', '41.8781 -87.6298', '(41.8781, −87.6298)', '41.8781° N, 87.6298° W', '41.8781° N 87.6298° W', '41,8781; -87,6298'])
			expect(pair(text), text).toEqual(chicago);
		for (const text of ['41.8781', '41,8781', '41, 88', '-87.6298', '41°52\'41"N', '41 52 41', '']) expect(pair(text), text).toBeNull();
	});

	test('a number that is missing or can’t be read is said', () => {
		expect(problems('41.8781', '-87.6298')).toEqual({});
		expect(problems('', '')).toEqual({});
		expect(Object.keys(problems('41.8781', ''))).toEqual(['longitude']);
		expect(Object.keys(problems('somewhere', '200'))).toEqual(['latitude', 'longitude']);
		expect(problems('-41.8781 N', '+87.6298 W')).toEqual({
			latitude: 'The minus sign and the N don’t agree. Remove the one that’s wrong.',
			longitude: 'The plus sign and the W don’t agree. Remove the one that’s wrong.'
		});
		expect(problems('-95 S', '-87.6298 W')).toEqual({ latitude: 'Enter a number from −90 to 90, like 41.8781.' });
	});

	test('a minus sign that was left out is noticed, by the time zone', () => {
		const right: [string, string, string][] = [
			['41.88', '-87.63', 'America/Chicago'], ['61.2', '-149.9', 'America/Anchorage'], ['21.3', '-157.9', 'Pacific/Honolulu'], ['44.65', '-63.57', 'America/Halifax'],
			['51.5', '-0.12', 'Europe/London'], ['52.5', '13.4', 'Europe/Berlin'], ['40.4', '-3.7', 'Europe/Madrid'], ['-33.87', '151.2', 'Australia/Sydney'], ['-31.95', '115.86', 'Australia/Perth'],
			['-36.85', '174.76', 'Pacific/Auckland'], ['-33.45', '-70.67', 'America/Santiago'], ['-23.55', '-46.63', 'America/Sao_Paulo'], ['39.9', '116.4', 'Asia/Shanghai'],
			['28.6', '77.2', 'Asia/Kolkata'], ['64.1', '-21.9', 'Atlantic/Reykjavik'], ['53.35', '-6.26', 'Europe/Dublin'], ['-18.1', '178.4', 'Pacific/Fiji'], ['1.35', '103.8', 'Asia/Singapore'],
			['34.05', '-118.24', 'America/Los_Angeles'], ['47.56', '-52.7', 'America/St_Johns'], ['35.68', '139.69', 'Asia/Tokyo'], ['33.57', '-7.59', 'Africa/Casablanca']
		];
		for (const [lat, lon, zone] of right) {
			expect(signDoubt(lat, lon, zone), zone).toBeNull();
			if (Math.abs(Number(lon)) > 40 && Math.abs(Number(lon)) < 140)
				expect(signDoubt(lat, String(-Number(lon)), zone), zone).toEqual({ which: 'longitude', meant: Number(lon) });
		}
		expect(signDoubt('33.87', '151.2', 'Australia/Sydney')).toEqual({ which: 'latitude', meant: -33.87 });
		expect(signDoubt('-41.88', '-87.63', 'America/Chicago')).toEqual({ which: 'latitude', meant: 41.88 });
		expect(signDoubt('41.88', '87.63', 'UTC')).toBeNull();
		expect(signDoubt('', '87.63', 'America/Chicago')).toBeNull();
	});
});

test.describe('setting the location', () => {
	const ADDRESS = '/api/v2/settings';
	type Place = { latitude: number | null; longitude: number | null; timezone: string };
	let csrf = '';
	let before: { revision: number; location: Place };

	const saved = async (page: Page) => (await (await page.request.get(ADDRESS)).json()) as { revision: number; location: Place };

	test.beforeEach(async ({ page }) => {
		const answer = await page.request.post('/api/v2/auth/login', { data: DEMO });
		expect(answer.ok(), 'signing in to the demo station').toBeTruthy();
		csrf = (await answer.json()).csrf;
		before = await saved(page);
		await page.goto('/station/settings/station');
	});

	test.afterEach(async ({ page }) => {
		const now = await saved(page);
		if (JSON.stringify(now.location) === JSON.stringify(before.location)) return;
		const settings = { ...now, location: before.location };
		expect((await page.request.put(ADDRESS, { data: { settings, revision: now.revision }, headers: { 'X-CSRF-Token': csrf } })).ok()).toBeTruthy();
	});

	test('a number that can’t be read never clears the location', async ({ page }) => {
		const [latitude, longitude] = [page.getByLabel('Latitude'), page.getByLabel('Longitude')];
		const save = page.getByRole('button', { name: 'Save changes' });
		await latitude.fill('my yard');
		await save.click();
		await expect(page.getByText('Enter a number from −90 to 90, like 41.8781.')).toBeVisible();
		await expect(latitude).toBeFocused();
		expect((await saved(page)).location).toEqual(before.location);

		// Copied from a map, both at once; then without its minus sign, which is asked about.
		await latitude.fill('41.8781° N, 87.6298° W');
		await expect(latitude).toHaveValue('41.8781');
		await expect(longitude).toHaveValue('-87.6298');
		await longitude.fill('87.6298');
		await save.click();
		await expect(page.getByText('A longitude of 87.6298 is on the other side of the world from your time zone.')).toBeVisible();
		expect((await saved(page)).location).toEqual(before.location);
		await page.getByRole('button', { name: 'Use −87.6298' }).click();
		await expect(longitude).toHaveValue('-87.6298');
		await save.click();
		await expect.poll(async () => (await saved(page)).location).toEqual({ ...before.location, latitude: 41.8781, longitude: -87.6298 });
	});

	test('it can be on the other side of the world, for someone who says so', async ({ page }) => {
		await page.getByLabel('Latitude').fill('41,8781');
		await page.getByLabel('Longitude').fill('87.6298° E');
		await page.getByLabel('Longitude').blur();
		await page.getByRole('button', { name: 'Keep 87.6298' }).click();
		await page.getByRole('button', { name: 'Save changes' }).click();
		await expect.poll(async () => (await saved(page)).location).toEqual({ ...before.location, latitude: 41.8781, longitude: 87.6298 });
	});
});
