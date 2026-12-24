/**
 * Weather display for the Open-Meteo (WMO) codes the station stores. Temperatures arrive in Celsius
 * and wind in metres a second; they're shown in the units the person reading chose (lib/prefs.svelte.ts).
 */

import type { IconName } from '$components/Icon.svelte';
import { prefs } from './prefs.svelte';

export function weatherIcon(code: number | null, isDay: number | null): IconName {
	if (code === null) return isDay === 0 ? 'moon' : 'sun';
	if (code <= 1) return isDay === 0 ? 'moon' : 'sun';
	if (code <= 3) return 'cloud';
	if (code === 45 || code === 48) return 'fog';
	if ((code >= 71 && code <= 77) || code === 85 || code === 86) return 'snow';
	if (code >= 95) return 'storm';
	return 'rain';
}

export function weatherWord(code: number | null): string {
	if (code === null) return '';
	if (code === 0) return 'Clear skies';
	if (code === 1) return 'Mostly clear';
	if (code === 2) return 'Partly cloudy';
	if (code === 3) return 'Overcast';
	if (code === 45 || code === 48) return 'Fog';
	if (code >= 51 && code <= 57) return 'Drizzle';
	if (code >= 61 && code <= 67) return 'Rain';
	if (code >= 71 && code <= 77) return 'Snow';
	if (code >= 80 && code <= 82) return 'Showers';
	if (code === 85 || code === 86) return 'Snow showers';
	if (code >= 95) return 'Thunderstorms';
	return '';
}

export const degrees = (celsius: number) => Math.round(prefs.temperature === 'f' ? (celsius * 9) / 5 + 32 : celsius);

export const tempUnit = () => (prefs.temperature === 'f' ? '°F' : '°C');

/** A wind speed (metres a second) in the chosen unit, as a whole number. */
export const windValue = (ms: number) => Math.round(prefs.wind === 'mph' ? ms * 2.23694 : prefs.wind === 'kmh' ? ms * 3.6 : ms);

export const windUnit = () => (prefs.wind === 'mph' ? 'mph' : prefs.wind === 'kmh' ? 'km/h' : 'm/s');

export const windSpeed = (ms: number) => `${windValue(ms)} ${windUnit()}`;

/** The most common condition over daylight hours (or all hours when none are marked). */
export function dayCondition(hours: { condition_code: number | null; is_day: number | null }[]): number | null {
	const pool = hours.some((h) => h.is_day) ? hours.filter((h) => h.is_day) : hours;
	const counts = new Map<number, number>();
	for (const h of pool) if (h.condition_code !== null) counts.set(h.condition_code, (counts.get(h.condition_code) ?? 0) + 1);
	let best: number | null = null;
	let n = 0;
	for (const [code, c] of counts) if (c > n || (c === n && best !== null && code > best)) [best, n] = [code, c];
	return best;
}
