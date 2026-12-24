/** Days as people say them, with nothing of the app in them (so they can be tested on their own). */

import { fold } from './text';

/** The ISO date ``days`` after ``iso`` (before, when negative). */
export function shiftDate(iso: string, days: number): string {
	const [y, m, d] = iso.split('-').map(Number);
	return new Date(Date.UTC(y, m - 1, d + days)).toISOString().slice(0, 10);
}

const MONTHS = ['january', 'february', 'march', 'april', 'may', 'june', 'july', 'august', 'september', 'october', 'november', 'december'];
const WEEKDAYS = ['sunday', 'monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday'];

function real(y: number, m: number, d: number, today: string): string | null {
	const date = new Date(Date.UTC(y, m - 1, d));
	if (date.getUTCFullYear() !== y || date.getUTCMonth() !== m - 1 || date.getUTCDate() !== d) return null;
	const iso = date.toISOString().slice(0, 10);
	return iso <= today ? iso : null;
}

/**
 * The day someone means by "today", "yesterday", "monday", "2026-09-12", "sep 12" or "12 september"
 * (the most recent such day, never one to come), as an ISO date; null when it isn't a day.
 */
export function dayFor(query: string, today: string): string | null {
	const q = fold(query).replace(/[,.]/g, ' ').replace(/\s+/g, ' ').trim();
	if (!q) return null;
	if (q === 'today') return today;
	if (q === 'yesterday') return shiftDate(today, -1);
	const iso = q.match(/^(\d{4})-(\d{1,2})-(\d{1,2})$/);
	if (iso) return real(Number(iso[1]), Number(iso[2]), Number(iso[3]), today);
	const weekday = q.length >= 3 ? WEEKDAYS.findIndex((d) => d.startsWith(q)) : -1;
	if (weekday >= 0) {
		const [y, m, d] = today.split('-').map(Number);
		const now = new Date(Date.UTC(y, m - 1, d)).getUTCDay();
		return shiftDate(today, -((now - weekday + 7) % 7 || 7)); // "monday" on a Monday is last week's
	}
	const named = q.match(/^([a-z]{3,9}) (\d{1,2})(?: (\d{4}))?$/) ?? q.match(/^(\d{1,2}) ([a-z]{3,9})(?: (\d{4}))?$/);
	if (!named) return null;
	const [name, day] = /^\d/.test(named[1]) ? [named[2], named[1]] : [named[1], named[2]];
	const month = MONTHS.findIndex((m) => m.startsWith(name));
	if (month < 0) return null;
	if (named[3]) return real(Number(named[3]), month + 1, Number(day), today);
	// Without a year: the last time that day came round.
	const year = Number(today.slice(0, 4));
	return real(year, month + 1, Number(day), today) ?? real(year - 1, month + 1, Number(day), today);
}
