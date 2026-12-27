/**
 * Display formatting. Times are always shown in the station's time zone, not the viewer's, on a
 * 12- or 24-hour clock as the person reading chose (lib/prefs.svelte.ts); numbers use their
 * separators. The station writes its own sentences the same way (engine: wrennie/fmt.py).
 */

import { shiftDate } from './days';
import { prefs } from './prefs.svelte';

const cache = new Map<string, Intl.DateTimeFormat>();

function fmt(tz: string, options: Intl.DateTimeFormatOptions): Intl.DateTimeFormat {
	const key = tz + JSON.stringify(options);
	let f = cache.get(key);
	if (!f) {
		f = new Intl.DateTimeFormat(undefined, { timeZone: tz, ...options });
		cache.set(key, f);
	}
	return f;
}

/** The chosen clock, for Intl: "6:12 AM" or "06:12". */
const clock = (): Intl.DateTimeFormatOptions => (prefs.clock === '24' ? { hourCycle: 'h23', hour: '2-digit' } : { hour12: true, hour: 'numeric' });

export const time = (ms: number, tz: string) => fmt(tz, { ...clock(), minute: '2-digit' }).format(ms);

export const timeSeconds = (ms: number, tz: string) => fmt(tz, { ...clock(), minute: '2-digit', second: '2-digit' }).format(ms);

/** A time of day given as minutes after midnight: "6:12 AM" or "06:12". */
export function clockTime(minutes: number): string {
	const m = ((Math.round(minutes) % 1440) + 1440) % 1440;
	const h = Math.floor(m / 60);
	const mm = String(m % 60).padStart(2, '0');
	if (prefs.clock === '24') return `${String(h).padStart(2, '0')}:${mm}`;
	return `${h % 12 || 12}:${mm} ${h < 12 ? 'AM' : 'PM'}`;
}

export const weekdayDate = (ms: number, tz: string) => fmt(tz, { weekday: 'long', month: 'long', day: 'numeric' }).format(ms);

export const dayMonth = (ms: number, tz: string) => fmt(tz, { month: 'short', day: 'numeric' }).format(ms);

export function longDate(iso: string): string {
	const [y, m, d] = iso.split('-').map(Number);
	return new Date(Date.UTC(y, m - 1, d)).toLocaleDateString(undefined, { timeZone: 'UTC', weekday: 'long', month: 'long', day: 'numeric' });
}

export function shortDate(iso: string): string {
	const [y, m, d] = iso.split('-').map(Number);
	return new Date(Date.UTC(y, m - 1, d)).toLocaleDateString(undefined, { timeZone: 'UTC', month: 'short', day: 'numeric' });
}

export { shiftDate } from './days';

/** The station's date at a moment, as an ISO date (2026-09-28). */
export function isoDay(ms: number, tz: string): string {
	const parts = fmt(tz, { year: 'numeric', month: '2-digit', day: '2-digit' }).formatToParts(ms);
	const part = (type: string) => parts.find((p) => p.type === type)?.value ?? '';
	return `${part('year')}-${part('month')}-${part('day')}`;
}

/** A day as people say it from ``today``: "Today", "Yesterday", or its short date. */
export function dayWord(iso: string, today: string | undefined): string {
	if (today && iso === today) return 'Today';
	if (today && iso === shiftDate(today, -1)) return 'Yesterday';
	return shortDate(iso);
}

/** Minutes since local midnight, in the station's zone. */
export function localMinutes(ms: number, tz: string): number {
	const parts = fmt(tz, { hour: 'numeric', minute: 'numeric', hourCycle: 'h23' }).formatToParts(ms);
	const h = Number(parts.find((p) => p.type === 'hour')?.value ?? 0);
	const m = Number(parts.find((p) => p.type === 'minute')?.value ?? 0);
	return h * 60 + m;
}

export function ago(seconds: number): string {
	if (seconds < 45) return 'just now';
	if (seconds < 90) return 'a minute ago';
	const minutes = Math.round(seconds / 60);
	if (minutes < 60) return `${minutes} min ago`;
	const hours = Math.round(minutes / 60);
	if (hours < 24) return `${hours} hour${hours === 1 ? '' : 's'} ago`;
	const days = Math.round(hours / 24);
	return `${days} day${days === 1 ? '' : 's'} ago`;
}

// One locale for each way of writing numbers: 1,234.5 · 1.234,5 · 1 234,5.
const NUMBER_LOCALES = { point: 'en-US', comma: 'de-DE', space: 'fr-FR' } as const;
const numberFormats = new Map<string, Intl.NumberFormat>();

function numberFormat(digits: number | null): Intl.NumberFormat {
	const key = `${prefs.numbers}/${digits}`;
	let f = numberFormats.get(key);
	if (!f) {
		const fixed = digits === null ? {} : { minimumFractionDigits: digits, maximumFractionDigits: digits };
		f = new Intl.NumberFormat(NUMBER_LOCALES[prefs.numbers], fixed);
		numberFormats.set(key, f);
	}
	return f;
}

// ("+ 0": a chart's axis can work its way down to minus zero, which would be written "-0".)
export const number = (n: number) => numberFormat(null).format(n + 0);

/** A number to a fixed count of decimal places ("0.85", or "0,85" where a comma is the custom). */
export const fixed = (n: number, digits: number) => numberFormat(digits).format(n + 0);

export function plural(n: number, one: string, many = `${one}s`): string {
	return `${number(n)} ${n === 1 ? one : many}`;
}

/** 2 to 5 signal bars for a confidence score, matching the words from the API. */
export function confidenceBars(conf: number): number {
	if (conf >= 0.9) return 5;
	if (conf >= 0.75) return 4;
	if (conf >= 0.6) return 3;
	return 2;
}

/** An hour of the day for an axis or a caption: "6 AM", "Noon", "3 PM", or "06:00", "12:00", "15:00". */
export function hourLabel(hour: number): string {
	const h = ((hour % 24) + 24) % 24;
	if (prefs.clock === '24') return `${String(h).padStart(2, '0')}:00`;
	if (h === 0) return '12 AM';
	if (h === 12) return 'Noon';
	return h < 12 ? `${h} AM` : `${h - 12} PM`;
}

export function monthYear(iso: string): string {
	const [y, m] = iso.split('-').map(Number);
	return new Date(Date.UTC(y, m - 1, 1)).toLocaleDateString(undefined, { timeZone: 'UTC', month: 'long', year: 'numeric' });
}

export { fold } from './text';

/** The same words the API uses for a model score. */
export function confidenceWord(conf: number): string {
	if (conf >= 0.9) return 'Almost certain';
	if (conf >= 0.75) return 'Very likely';
	if (conf >= 0.6) return 'Likely';
	return 'Possible';
}

export function bytes(n: number): string {
	const units = ['bytes', 'KB', 'MB', 'GB', 'TB'];
	let i = 0;
	while (n >= 1000 && i < units.length - 1) {
		n /= 1000;
		i++;
	}
	return `${i === 0 ? n : n.toFixed(n >= 100 ? 0 : 1)} ${units[i]}`;
}

/** "3 hours", "23 days", "5 months": how long something has been going on. */
export function span(ms: number): string {
	const minutes = Math.round(ms / 60000);
	if (minutes < 60) return plural(Math.max(1, minutes), 'minute');
	const hours = Math.round(minutes / 60);
	if (hours < 48) return plural(hours, 'hour');
	const days = Math.round(hours / 24);
	if (days < 90) return plural(days, 'day');
	return plural(Math.round(days / 30.4), 'month');
}

/**
 * What the model that names the birds is called. BirdNET+ V3.0 comes whole or as a light build for
 * a small computer, and a station on the light one says so wherever it names its model.
 */
export function modelName(model: string | null | undefined, size?: string | null): string {
	if (model === 'fake') return 'Demo tones (no real birds)';
	return size === 'light' ? 'BirdNET+ V3.0, light version' : 'BirdNET+ V3.0';
}
