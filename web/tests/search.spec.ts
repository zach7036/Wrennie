import { expect, test } from '@playwright/test';
import { dayFor, shiftDate } from '../src/lib/days';
import { aBird, fold, match } from '../src/lib/text';

// The plain logic behind "Search everything": which day someone means, and how well a name answers
// what they typed. Arithmetic, so it runs once, not in every browser setup.
test.describe('search, in plain logic', () => {
	test.skip(({ isMobile, colorScheme }) => isMobile || colorScheme === 'dark', 'the same everywhere');

	const today = '2026-10-01'; // a Thursday

	test('days as people say them', () => {
		expect(dayFor('today', today)).toBe('2026-10-01');
		expect(dayFor('Yesterday', today)).toBe('2026-09-30');
		expect(dayFor('2026-09-12', today)).toBe('2026-09-12');
		expect(dayFor('sep 12', today)).toBe('2026-09-12');
		expect(dayFor('September 12, 2025', today)).toBe('2025-09-12');
		expect(dayFor('12 sept', today)).toBe('2026-09-12');
		expect(dayFor('monday', today)).toBe('2026-09-28');
		expect(dayFor('thu', today)).toBe('2026-09-24'); // on a Thursday: last week's
	});

	test('a day without a year is the last time it came round, never one to come', () => {
		expect(dayFor('dec 25', today)).toBe('2025-12-25');
		expect(dayFor('oct 1', today)).toBe('2026-10-01');
		expect(dayFor('2026-10-02', today)).toBeNull();
		expect(dayFor('tomorrow', today)).toBeNull();
	});

	test('a bird takes the article its name sounds like', () => {
		for (const name of ['Blue Jay', 'House Finch', 'Yellow Warbler', 'Eurasian Wren', 'European Starling', 'Ural Owl', 'Unicolored Jay'])
			expect(aBird(name)).toBe(`a ${name}`);
		for (const name of ['Evening Grosbeak', 'American Robin', 'Indigo Bunting', 'Osprey', 'Ovenbird', 'Eastern Bluebird', 'Upland Sandpiper'])
			expect(aBird(name)).toBe(`an ${name}`);
	});

	test('what is not a day', () => {
		for (const text of ['', 'cardinal', 'feb 30', '2026-13-01', 'may', '12', 'mo', 'sun flower']) expect(dayFor(text, today), text).toBeNull();
	});

	test('dates shift across months and years', () => {
		expect(shiftDate('2026-03-01', -1)).toBe('2026-02-28');
		expect(shiftDate('2025-12-31', 1)).toBe('2026-01-01');
	});

	test('how well a name answers', () => {
		const name = fold('Northern Cardinal');
		expect(match('northern cardinal', name)).toBe(100);
		expect(match('north', name)).toBeGreaterThan(match('cardinal', name)); // the start beats the start of a later word
		expect(match('cardinal', name)).toBeGreaterThan(match('ardin', name)); // which beats the middle of one
		expect(match('cardinal northern', name)).toBeGreaterThan(0); // every word, any order
		expect(match('wren', name)).toBe(0);
		expect(match('c++', fold('c++ and (more)'))).toBeGreaterThan(0); // typed symbols are just text
		expect(fold('Señor Évêque')).toBe('senor eveque');
	});
});
