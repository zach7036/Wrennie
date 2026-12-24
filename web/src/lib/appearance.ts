/**
 * The choices for how the app looks and reads, in words: used by Settings → Appearance & units
 * (the station's choices, for everyone) and Your account (one person's own).
 */

import type { StationAppearance } from './api';

export type Formats = { clock: '12' | '24'; numbers: 'point' | 'comma' | 'space'; temperature: 'c' | 'f'; wind: 'mph' | 'kmh' | 'ms' };

export const CLOCKS = [
	{ value: '12', label: '12-hour' },
	{ value: '24', label: '24-hour' }
] as const;
export const NUMBERS = [
	{ value: 'point', label: '1,234.5' },
	{ value: 'comma', label: '1.234,5' },
	{ value: 'space', label: '1 234,5' }
] as const;
export const TEMPERATURES = [
	{ value: 'c', label: '°C' },
	{ value: 'f', label: '°F' }
] as const;
export const WINDS = [
	{ value: 'mph', label: 'mph' },
	{ value: 'kmh', label: 'km/h' },
	{ value: 'ms', label: 'm/s' }
] as const;
export const THEMES = [
	{ value: 'light', label: 'Light' },
	{ value: 'dark', label: 'Dark' }
] as const;

const WORDS: Record<string, string> = {
	'12': '12-hour',
	'24': '24-hour',
	point: '1,234.5',
	comma: '1.234,5',
	space: '1 234,5',
	c: '°C',
	f: '°F',
	mph: 'mph',
	kmh: 'km/h',
	ms: 'm/s',
	light: 'Light',
	dark: 'Dark',
	auto: 'Automatic'
};

/** A choice in words ("24-hour", "km/h"). */
export const word = (value: string) => WORDS[value] ?? value;

/** "clock=12;numbers=point;temperature=f;wind=mph" (what the station reports) as an object. */
export function parseFormats(text: string | undefined): Formats {
	const out: Formats = { clock: '12', numbers: 'point', temperature: 'c', wind: 'kmh' };
	for (const part of (text ?? '').split(';')) {
		const [key, value] = part.split('=');
		if (key in out && value) (out as Record<string, string>)[key] = value;
	}
	return out;
}

/** How a sample alert's values read with these choices: "6:12 PM · 1,234.5 · 70°F · 12 mph". */
export function sample(f: Formats): string {
	const time = f.clock === '24' ? '18:12' : '6:12 PM';
	const number = f.numbers === 'point' ? '1,234.5' : f.numbers === 'comma' ? '1.234,5' : '1 234,5';
	const temperature = f.temperature === 'f' ? '70°F' : '21°C';
	const wind = f.wind === 'mph' ? '12 mph' : f.wind === 'kmh' ? '19 km/h' : '5 m/s';
	return `${time} · ${number} · ${temperature} · ${wind}`;
}

/** The station's choices with what's automatic filled in from ``fallback``. */
export function resolved(station: StationAppearance, fallback: Formats): Formats {
	return {
		clock: station.clock ?? fallback.clock,
		numbers: station.numbers ?? fallback.numbers,
		temperature: station.temperature ?? fallback.temperature,
		wind: station.wind ?? fallback.wind
	};
}
